"""Agent 1 — Chunk Curator: inspects paper chunks and selects the most explainable ones for video."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from llm.core.config import settings

logger = logging.getLogger(__name__)

_VISUAL_CUES = re.compile(
    r"(architecture|pipeline|diagram|algorithm|equation|formula|matrix|attention|layer|"
    r"step|stage|workflow|graph|tree|vector|embedding|compare|trade-off|versus|vs\.?|"
    r"benchmark|accuracy|f1|latency|speedup|improve|reduce|hallucinat|limitation|fail)",
    re.IGNORECASE,
)

_SECTION_PRIORITY = {
    "abstract": 0.9,
    "introduction": 0.85,
    "method": 1.0,
    "methods": 1.0,
    "methodology": 1.0,
    "approach": 1.0,
    "architecture": 1.0,
    "results": 0.92,
    "experiments": 0.88,
    "evaluation": 0.88,
    "discussion": 0.78,
    "limitations": 0.85,
    "conclusion": 0.72,
    "claims": 0.95,
    "summary": 0.82,
}

_CURATOR_PROMPT = """You are the Chunk Curator agent for an academic paper-to-video pipeline.
Given candidate text chunks from a research run, select the {max_chunks} MOST IMPORTANT,
DISTINCT, and VISUALLY EXPLAINABLE chunks for a short animated Manim explainer video
tailored to a **{level}** audience.

Prioritize:
1. Core problem/motivation (why this matters)
2. Key mechanism, architecture, or step-by-step method
3. Concrete quantitative findings, comparisons, or trade-offs
4. Important limitations or contradictions
5. Diversity across sections (avoid picking near-duplicate chunks)

Return STRICT JSON ONLY:
{{
  "selected_ids": ["chunk_id_1", "chunk_id_2", ...],
  "rationale": "One-sentence explanation of why these chunks form the best visual narrative."
}}"""


def _deterministic_score_chunk(chunk: dict[str, Any], level: str) -> float:
    text = str(chunk.get("content") or "")
    sec = str(chunk.get("section") or "").strip().lower()
    sec_score = 0.65
    for key, val in _SECTION_PRIORITY.items():
        if key in sec:
            sec_score = max(sec_score, val)

    cues = len(_VISUAL_CUES.findall(text))
    cue_score = min(1.0, cues / 4.0)

    has_numbers = 0.15 if re.search(r"\b\d+(?:\.\d+)?%|\b\d+x\b|\b\d+\.\d+\b", text) else 0.0
    length = len(text.strip())
    len_score = 1.0 if 180 <= length <= 1400 else (0.7 if length >= 80 else 0.3)

    level_boost = 0.0
    if level == "beginner" and any(k in sec for k in ("abstract", "intro", "summary", "conclusion")):
        level_boost = 0.18
    elif level == "advanced" and any(k in sec for k in ("method", "result", "experiment", "limitation", "claim")):
        level_boost = 0.18

    return round(sec_score * 0.4 + cue_score * 0.3 + len_score * 0.2 + has_numbers + level_boost, 4)


def _select_diverse_deterministic(
    candidates: list[dict[str, Any]],
    max_chunks: int,
    level: str,
) -> list[dict[str, Any]]:
    scored = sorted(
        candidates,
        key=lambda c: _deterministic_score_chunk(c, level),
        reverse=True,
    )
    selected: list[dict[str, Any]] = []
    seen_buckets: dict[tuple[str, str], int] = {}

    for ch in scored:
        if len(selected) >= max_chunks:
            break
        bucket = (str(ch.get("paper_id") or ""), str(ch.get("section") or "").lower())
        if seen_buckets.get(bucket, 0) >= 2:
            continue
        selected.append({**ch, "curator_score": _deterministic_score_chunk(ch, level)})
        seen_buckets[bucket] = seen_buckets.get(bucket, 0) + 1

    # Fill remaining slots if diversity cap left room
    if len(selected) < max_chunks:
        picked_ids = {c["chunk_id"] for c in selected}
        for ch in scored:
            if len(selected) >= max_chunks:
                break
            if ch["chunk_id"] not in picked_ids:
                selected.append({**ch, "curator_score": _deterministic_score_chunk(ch, level)})
    return selected


def build_candidate_chunks_from_papers(
    papers: list[dict[str, Any]],
    *,
    paper_id: str | None = None,
    max_candidates: int = 36,
) -> list[dict[str, Any]]:
    """Build candidate chunks from paper dicts (used when rag_chunks isn't queried or in tests)."""
    filtered = [p for p in papers if not paper_id or str(p.get("paper_id")) == str(paper_id)]
    if not filtered:
        filtered = papers

    chunks: list[dict[str, Any]] = []
    for p_idx, paper in enumerate(filtered):
        pid = str(paper.get("paper_id") or f"paper_{p_idx}")
        title = str(paper.get("title") or "Untitled")

        summary = paper.get("summary") or {}
        if isinstance(summary, dict):
            summary_parts = [
                f"{k.title()}: {v}"
                for k, v in summary.items()
                if k in ("tldr", "problem", "method", "findings", "limitations") and v
            ]
            if summary_parts:
                chunks.append({
                    "chunk_id": f"{pid}:summary:0",
                    "paper_id": pid,
                    "title": title,
                    "section": "Summary",
                    "content": "\n".join(summary_parts)[:1400],
                })

        claims = paper.get("claims") or []
        if claims:
            claim_lines = [
                f"- [{c.get('verification_status', 'needs_review')}] {c.get('claim_text', '')}"
                for c in claims[:8]
                if c.get("claim_text")
            ]
            if claim_lines:
                chunks.append({
                    "chunk_id": f"{pid}:claims:0",
                    "paper_id": pid,
                    "title": title,
                    "section": "Verified Claims",
                    "content": "\n".join(claim_lines)[:1400],
                })

        sections = paper.get("sections") or {}
        if isinstance(sections, dict) and sections:
            for sec_name, sec_text in sections.items():
                text = str(sec_text or "").strip()
                if len(text) < 80:
                    continue
                # Split large sections into ~900-char readable chunks
                for s_idx, start in enumerate(range(0, min(len(text), 2700), 900)):
                    snippet = text[start : start + 900].strip()
                    if len(snippet) < 60:
                        continue
                    chunks.append({
                        "chunk_id": f"{pid}:{sec_name.lower().replace(' ', '_')}:{s_idx}",
                        "paper_id": pid,
                        "title": title,
                        "section": sec_name,
                        "content": snippet,
                    })
                    if len(chunks) >= max_candidates:
                        return chunks
        elif paper.get("abstract"):
            chunks.append({
                "chunk_id": f"{pid}:abstract:0",
                "paper_id": pid,
                "title": title,
                "section": "Abstract",
                "content": str(paper["abstract"])[:1400],
            })

        if len(chunks) >= max_candidates:
            break

    return chunks[:max_candidates]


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


def curate_explainer_chunks(
    *,
    topic: str,
    papers: list[dict[str, Any]],
    rag_chunks: list[dict[str, Any]] | None = None,
    paper_id: str | None = None,
    expertise_level: str = "intermediate",
    max_chunks: int = 6,
    model: str | None = None,
) -> dict[str, Any]:
    """Select the most important, visually explainable chunks for the explainer video."""
    level = expertise_level if expertise_level in ("beginner", "intermediate", "advanced") else "intermediate"
    limit = max(2, min(8, int(max_chunks)))

    candidates: list[dict[str, Any]] = []
    if rag_chunks:
        for idx, ch in enumerate(rag_chunks[:40]):
            if paper_id and str(ch.get("paper_id")) != str(paper_id):
                continue
            content = str(ch.get("content") or "").strip()
            if not content:
                continue
            candidates.append({
                "chunk_id": str(ch.get("chunk_key") or ch.get("chunk_id") or f"rag_{idx}"),
                "paper_id": str(ch.get("paper_id") or ""),
                "title": str(ch.get("title") or "Untitled"),
                "section": str(ch.get("section") or "Body"),
                "content": content[:1400],
            })

    if not candidates:
        candidates = build_candidate_chunks_from_papers(papers, paper_id=paper_id)

    if not candidates:
        return {
            "selected_chunks": [],
            "total_candidates": 0,
            "selection_method": "empty",
            "selection_rationale": "No paper chunks were available for this scope.",
        }

    # If small enough, still rank deterministically; if Groq is configured, let Curator agent choose
    if settings.groq_api_key and len(candidates) > limit:
        try:
            catalog = "\n\n".join(
                f"[{c['chunk_id']}] ({c['title']} — {c['section']})\n{c['content'][:420]}"
                for c in candidates[:24]
            )
            llm = ChatGroq(
                model=model or settings.model,
                api_key=settings.groq_api_key,
                temperature=0.1,
                max_tokens=450,
            )
            resp = llm.invoke([
                SystemMessage(content=_CURATOR_PROMPT.format(max_chunks=limit, level=level)),
                HumanMessage(content=f"Topic: {topic}\n\nCandidate chunks:\n{catalog}"),
            ])
            parsed = _extract_json(str(resp.content))
            if parsed and isinstance(parsed.get("selected_ids"), list):
                by_id = {c["chunk_id"]: c for c in candidates}
                picked: list[dict[str, Any]] = []
                for cid in parsed["selected_ids"]:
                    key = str(cid)
                    if key in by_id and all(x["chunk_id"] != key for x in picked):
                        picked.append({
                            **by_id[key],
                            "curator_score": _deterministic_score_chunk(by_id[key], level),
                        })
                    if len(picked) >= limit:
                        break
                if picked:
                    return {
                        "selected_chunks": picked,
                        "total_candidates": len(candidates),
                        "selection_method": "groq_curator",
                        "selection_rationale": str(
                            parsed.get("rationale") or "Selected the most visually explainable chunks."
                        )[:300],
                    }
        except Exception as exc:
            logger.warning("Chunk Curator LLM failed; using deterministic ranking: %s", exc)

    selected = _select_diverse_deterministic(candidates, max_chunks=limit, level=level)
    return {
        "selected_chunks": selected,
        "total_candidates": len(candidates),
        "selection_method": "deterministic_curator",
        "selection_rationale": (
            f"Ranked {len(candidates)} candidate chunks by section importance, "
            f"visualizable cues, quantitative signals, and diversity for {level} viewers."
        ),
    }
