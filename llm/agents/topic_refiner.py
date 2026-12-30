"""Topic breadth analysis, LLM subtopic suggestions, and on-demand report simplification."""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from llm.core.config import settings
from llm.providers.jev import _extract_json, get_jev_client

logger = logging.getLogger(__name__)

VALID_EXPERTISE_LEVELS = ("beginner", "intermediate", "advanced")


def normalize_expertise_level(raw: str | None) -> str:
    cleaned = (raw or "intermediate").strip().lower()
    return cleaned if cleaned in VALID_EXPERTISE_LEVELS else "intermediate"


def analyze_topic_scope(topic: str, jev_client=None) -> dict[str, Any]:
    """Determine if a topic is broad/vague (Jev decision + deterministic heuristic fallback)."""
    jev = jev_client if jev_client is not None else get_jev_client()
    return jev.assess_topic_breadth(topic)


def _fallback_subtopics(topic: str, expertise_level: str) -> list[dict[str, str]]:
    clean = topic.strip()
    if expertise_level == "beginner":
        return [
            {"title": f"{clean} explained: foundational overview", "why": "Core intuition, key ideas, and how it works from scratch."},
            {"title": f"Real-world applications of {clean}", "why": "Concrete examples showing where this technology is used."},
            {"title": f"Key terminology and survey of {clean}", "why": "Survey papers that define concepts and map the field."},
            {"title": f"Strengths and limitations of {clean}", "why": "Balanced beginner-friendly look at what it does well and poorly."},
        ]
    if expertise_level == "advanced":
        return [
            {"title": f"Efficiency and scaling bottlenecks in {clean}", "why": "Recent compute, memory, and algorithmic optimization work."},
            {"title": f"Architectural variants and ablations of {clean}", "why": "Empirical comparisons of competing modern designs."},
            {"title": f"Evaluation benchmarks and failure modes in {clean}", "why": "Rigorous metrics, robustness gaps, and open contradictions."},
            {"title": f"Recent SOTA advances in {clean}", "why": "Cutting-edge directions and unresolved theoretical questions."},
        ]
    return [
        {"title": f"Survey and taxonomy of {clean}", "why": "Structured map of major approaches and trade-offs."},
        {"title": f"Methods and architectural comparisons in {clean}", "why": "Practical differences between leading techniques."},
        {"title": f"Evaluation benchmarks and metrics for {clean}", "why": "How performance and quality are measured in practice."},
        {"title": f"Limitations and open challenges in {clean}", "why": "Key bottlenecks and active areas of improvement."},
    ]


def suggest_subtopics(
    topic: str,
    expertise_level: str = "intermediate",
    count: int = 5,
    model: str | None = None,
) -> dict[str, Any]:
    """Generate commonly searched, well-scoped subtopics tailored to topic and reading level."""
    level = normalize_expertise_level(expertise_level)
    target_count = max(3, min(int(count), 6))
    clean_topic = (topic or "").strip()
    if not clean_topic:
        return {"topic": "", "expertise_level": level, "subtopics": [], "provider": "fallback"}

    if not settings.groq_api_key:
        return {
            "topic": clean_topic,
            "expertise_level": level,
            "subtopics": _fallback_subtopics(clean_topic, level)[:target_count],
            "provider": "fallback",
        }

    level_guidance = {
        "beginner": "Focus on introductory surveys, core intuition, major applications, and foundational concepts.",
        "intermediate": "Focus on practical taxonomies, method comparisons, benchmarks, and common trade-offs.",
        "advanced": "Focus on cutting-edge SOTA, efficiency/scaling bottlenecks, ablations, failure modes, and open debates.",
    }[level]

    system_prompt = (
        "You help researchers narrow down broad topics into the most searched, well-scoped academic subtopics. "
        "Return ONLY valid JSON: {\"subtopics\": [{\"title\": \"concise 4-9 word searchable subtopic\", "
        "\"why\": \"one short sentence explaining what this covers\"}]}."
    )
    user_prompt = (
        f"Broad topic: {clean_topic}\n"
        f"Reader level: {level} ({level_guidance})\n"
        f"Generate exactly {target_count} distinct, high-interest subtopics."
    )

    try:
        llm = ChatGroq(
            model=model or settings.model,
            api_key=settings.groq_api_key,
            temperature=0.4,
            max_tokens=400,
        )
        resp = llm.invoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ])
        parsed = _extract_json(str(resp.content))
        raw_items = parsed.get("subtopics") if isinstance(parsed, dict) else []
        cleaned: list[dict[str, str]] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()[:120]
            why = str(item.get("why") or "").strip()[:200]
            if title:
                cleaned.append({"title": title, "why": why})
            if len(cleaned) >= target_count:
                break
        if cleaned:
            return {
                "topic": clean_topic,
                "expertise_level": level,
                "subtopics": cleaned,
                "provider": "groq",
            }
    except Exception as exc:
        logger.warning("Subtopic generation failed for %r; using fallback: %s", clean_topic, exc)

    return {
        "topic": clean_topic,
        "expertise_level": level,
        "subtopics": _fallback_subtopics(clean_topic, level)[:target_count],
        "provider": "fallback",
    }


def _fallback_simplified_view(topic: str, synthesis: str, papers: list[dict[str, Any]]) -> dict[str, Any]:
    start_here = [
        f"{p.get('title', 'Untitled')} ({p.get('year', 'n.d.')}) — {(p.get('summary') or {}).get('tldr', 'Core overview')}"
        for p in papers[:4]
    ]
    return {
        "plain_summary": synthesis or f"An accessible overview of {topic} based on {len(papers)} retrieved paper(s).",
        "analogies": [],
        "glossary": [],
        "start_here": start_here,
        "provider": "fallback",
    }


def simplify_report(
    topic: str,
    synthesis: str,
    papers: list[dict[str, Any]],
    model: str | None = None,
) -> dict[str, Any]:
    """Rewrite a completed report for a complete beginner WITHOUT re-searching or inventing claims."""
    if not settings.groq_api_key:
        return _fallback_simplified_view(topic, synthesis, papers)

    paper_notes: list[str] = []
    for idx, p in enumerate(papers[:10], 1):
        s = p.get("summary") or {}
        paper_notes.append(
            f"Paper {idx}: {p.get('title', 'Untitled')} ({p.get('year', 'n.d.')})\n"
            f"- TL;DR: {s.get('tldr', 'N/A')}\n"
            f"- Method: {s.get('method', 'N/A')}\n"
            f"- Findings: {s.get('findings', 'N/A')}\n"
            f"- Limitations: {s.get('limitations', 'N/A')}"
        )

    system_prompt = """You translate an academic research report for a complete beginner who has zero background in this topic.
STRICT GROUNDING RULE: Base EVERY factual statement strictly on the provided synthesis and paper summaries. Do NOT invent new findings, numbers, or citations.

Return ONLY valid JSON with EXACTLY these keys:
{
  "plain_summary": "3-5 clear, jargon-free sentences explaining what these papers found and why it matters.",
  "analogies": ["1-2 short everyday analogies that make the core idea click"],
  "glossary": [{"term": "Technical term from the report", "definition": "Simple 1-sentence plain-English meaning"}],
  "start_here": ["Short ordered reading recommendation citing ONLY paper titles from the provided list"]
}"""

    user_prompt = (
        f"Topic: {topic}\n\n"
        f"Original Synthesis:\n{synthesis[:2000]}\n\n"
        f"Retrieved Papers:\n" + "\n\n".join(paper_notes)
    )

    try:
        llm = ChatGroq(
            model=model or settings.model,
            api_key=settings.groq_api_key,
            temperature=0.3,
            max_tokens=800,
        )
        resp = llm.invoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ])
        parsed = _extract_json(str(resp.content))
        if isinstance(parsed, dict) and parsed.get("plain_summary"):
            glossary: list[dict[str, str]] = []
            for item in (parsed.get("glossary") or [])[:8]:
                if isinstance(item, dict) and item.get("term") and item.get("definition"):
                    glossary.append({
                        "term": str(item["term"]).strip()[:80],
                        "definition": str(item["definition"]).strip()[:240],
                    })
            return {
                "plain_summary": str(parsed["plain_summary"]).strip(),
                "analogies": [str(a).strip() for a in (parsed.get("analogies") or []) if str(a).strip()][:3],
                "glossary": glossary,
                "start_here": [str(s).strip() for s in (parsed.get("start_here") or []) if str(s).strip()][:5],
                "provider": "groq",
            }
    except Exception as exc:
        logger.warning("Simplify report failed for %r; using fallback: %s", topic, exc)

    return _fallback_simplified_view(topic, synthesis, papers)
