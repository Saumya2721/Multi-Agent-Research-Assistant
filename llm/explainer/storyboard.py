"""Agent 2 — Storyboard Director: turns curated chunks into a visual Manim scene plan."""

from __future__ import annotations

import json
import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from llm.core.config import settings

logger = logging.getLogger(__name__)

_STORYBOARD_PROMPT = """You are the Storyboard Director agent for an academic explainer video.
Design a crisp 3 to 6 scene animated explainer (45–90 seconds total) tailored to a **{level}** viewer,
grounded STRICTLY in the curated source chunks provided below.

Rules:
- Every scene must cite which `chunk_ids` it draws from.
- Do NOT invent metrics, citations, or claims not present in the chunks.
- Describe concrete, simple visual plans suited for 2D vector animation (boxes, arrows, bullet takeaways, comparisons, simple bars/timelines).
- Return STRICT JSON ONLY:
{{
  "title": "Concise video title",
  "total_duration_seconds": 60,
  "scenes": [
    {{
      "id": "s1",
      "title": "Short scene title (max 6 words)",
      "duration_seconds": 12,
      "narration": "Clear spoken narration (1-2 short sentences).",
      "visual_plan": "Concrete 2D visual layout and animations.",
      "source_refs": ["paper title or section"],
      "chunk_ids": ["chunk_id_1"]
    }}
  ]
}}"""


def _extract_json(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3:
            text = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
    return None


def _normalize_storyboard(raw: dict[str, Any], fallback_title: str) -> dict[str, Any] | None:
    raw_scenes = raw.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        return None
    scenes: list[dict[str, Any]] = []
    for idx, sc in enumerate(raw_scenes[:7]):
        if not isinstance(sc, dict):
            continue
        title = str(sc.get("title") or f"Scene {idx + 1}").strip()[:80]
        narration = str(sc.get("narration") or "").strip()[:500]
        visual_plan = str(sc.get("visual_plan") or "Highlight key takeaway card with smooth fade-in.").strip()[:360]
        dur = max(6, min(30, int(sc.get("duration_seconds") or 12)))
        src_refs = [str(r)[:120] for r in (sc.get("source_refs") or []) if r][:4]
        chunk_ids = [str(c)[:120] for c in (sc.get("chunk_ids") or []) if c][:4]
        scenes.append({
            "id": str(sc.get("id") or f"s{idx + 1}")[:24],
            "title": title,
            "duration_seconds": dur,
            "narration": narration or title,
            "visual_plan": visual_plan,
            "source_refs": src_refs,
            "chunk_ids": chunk_ids,
        })
    if not scenes:
        return None
    total = sum(s["duration_seconds"] for s in scenes)
    return {
        "title": str(raw.get("title") or fallback_title).strip()[:120],
        "total_duration_seconds": total,
        "scenes": scenes,
    }


def build_fallback_storyboard(
    *,
    topic: str,
    selected_chunks: list[dict[str, Any]],
    expertise_level: str = "intermediate",
) -> dict[str, Any]:
    """Deterministic storyboard built directly from the Curator's selected chunks."""
    scenes: list[dict[str, Any]] = [
        {
            "id": "s1",
            "title": "Research Question Overview",
            "duration_seconds": 10,
            "narration": f"Let's unpack the key ideas behind {topic} at a {expertise_level} level.",
            "visual_plan": "Centered editorial title card with subtitle fading into a clean paper canvas.",
            "source_refs": [topic[:80]],
            "chunk_ids": [],
        }
    ]
    for idx, ch in enumerate(selected_chunks[:5], start=2):
        sec = str(ch.get("section") or "Evidence")
        snippet = str(ch.get("content") or "").replace("\n", " ").strip()
        first_sentence = snippet.split(". ")[0][:240].strip()
        if first_sentence and not first_sentence.endswith("."):
            first_sentence += "."
        scenes.append({
            "id": f"s{idx}",
            "title": f"{sec[:32]} Highlight",
            "duration_seconds": 12,
            "narration": first_sentence or f"Key insight from {sec}.",
            "visual_plan": f"Framed card for {sec} with concise takeaway text and source attribution.",
            "source_refs": [f"{ch.get('title', 'Paper')} — {sec}"[:120]],
            "chunk_ids": [str(ch.get("chunk_id") or "")],
        })
    return {
        "title": f"Explainer: {topic[:80]}",
        "total_duration_seconds": sum(s["duration_seconds"] for s in scenes),
        "scenes": scenes,
    }


def generate_storyboard(
    *,
    topic: str,
    selected_chunks: list[dict[str, Any]],
    expertise_level: str = "intermediate",
    model: str | None = None,
) -> dict[str, Any]:
    """Generate a structured scene storyboard from curated chunks (Groq w/ fallback)."""
    level = expertise_level if expertise_level in ("beginner", "intermediate", "advanced") else "intermediate"
    if not selected_chunks or not settings.groq_api_key:
        sb = build_fallback_storyboard(topic=topic, selected_chunks=selected_chunks, expertise_level=level)
        sb["method"] = "deterministic_fallback"
        return sb

    chunk_block = "\n\n".join(
        f"[{c.get('chunk_id')}] ({c.get('title', 'Paper')} — {c.get('section', 'Body')})\n{str(c.get('content', ''))[:650]}"
        for c in selected_chunks[:8]
    )
    try:
        llm = ChatGroq(
            model=model or settings.model,
            api_key=settings.groq_api_key,
            temperature=0.25,
            max_tokens=1100,
        )
        resp = llm.invoke([
            SystemMessage(content=_STORYBOARD_PROMPT.format(level=level)),
            HumanMessage(content=f"Topic: {topic}\n\nCurated chunks:\n{chunk_block}"),
        ])
        parsed = _extract_json(str(resp.content))
        if parsed:
            norm = _normalize_storyboard(parsed, fallback_title=f"Explainer: {topic[:80]}")
            if norm:
                norm["method"] = "groq_director"
                return norm
    except Exception as exc:
        logger.warning("Storyboard Director LLM failed; using deterministic fallback: %s", exc)

    sb = build_fallback_storyboard(topic=topic, selected_chunks=selected_chunks, expertise_level=level)
    sb["method"] = "deterministic_fallback"
    return sb
