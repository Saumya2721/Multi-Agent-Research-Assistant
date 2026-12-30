"""
Summarizer Agent
Produces structured per-paper summaries and a cross-paper synthesis
using the Groq LLM.
"""

import asyncio
import json
import logging
import re
import time

from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage, HumanMessage

from llm.core.config import settings
from llm.core.state import ResearchState

logger = logging.getLogger(__name__)

_MAX_ANALYSIS_CHARS = 3500
_ALLOWED_CLAIM_TYPES = {"factual", "method", "limitation", "interpretation"}

PER_PAPER_SYSTEM = """You are an expert academic paper summarizer and claim extractor.
Given a paper's title, abstract, and full text (or abstract only if marked),
produce a JSON object with EXACTLY these top-level keys:
{
    "tldr": "One sentence summary of the paper's core contribution",
    "problem": "What problem does this paper address?",
    "method": "What methodology, approach, or architecture was used?",
    "findings": "What were the key results, findings, or performance metrics?",
    "limitations": "What limitations, weaknesses, or future work did authors note?",
    "claims": [
        {
            "claim_text": "One concise, atomic, verifiable claim grounded in the text",
            "claim_type": "factual | method | limitation | interpretation",
            "scope": "Conditions/dataset/metric scope (or 'abstract-only' if marked)",
            "section_hint": "Section name where this appears"
        }
    ]
}

Rules:
- Base your summary and claims ONLY on the provided text. Do not add outside knowledge.
- Be concise but informative (2-3 sentences per summary field; 2-4 atomic claims).
- If the paper is marked as '[ABSTRACT ONLY]' or '[PARTIAL FULL TEXT]', explicitly reflect that limitation and scope claims accordingly.
- Return ONLY the JSON object, no markdown or explanation.
"""

SYNTHESIS_SYSTEM = """You are an expert research synthesizer focused on evidence rigor.
Given summaries and coverage labels of multiple academic papers on a topic,
return ONLY a JSON object with EXACTLY these keys:
{
    "summary_paragraph": "Cohesive 2-4 sentence synthesis noting common direction, agreements, and disagreements.",
    "evidence_summary": "What the cited papers directly support (distinguishing abstract-only vs full-text evidence).",
    "key_findings": [
        {"finding": "Short finding statement", "paper_indices": [1, 2], "basis": "full_text | partial_full_text | abstract_only | mixed"}
    ],
    "interpretation": "Explicitly labeled synthesis hypotheses or takeaways beyond single-paper results.",
    "disagreements": ["Specific disagreements, divergent methods, datasets, metrics, or contradictions across studies."],
    "limitations": ["Shared limitations and evidence coverage gaps (e.g., abstract-only sources)."],
    "research_gaps": ["Open questions phrased strictly as 'Not found within this search scope: ...'"],
    "search_scope_note": "Brief statement noting this synthesis reflects only the retrieved papers and available text coverage."
}

Rules:
- NEVER claim consensus solely from similar abstracts.
- NEVER claim a gap is globally unexplored; scope it strictly to the retrieved set.
- Retain contradictions instead of smoothing them over.
- Return ONLY valid JSON, no markdown or preamble.
"""


def _get_llm(model: str | None = None) -> ChatGroq:
    return ChatGroq(
        model=model or settings.model,
        api_key=settings.groq_api_key,
        temperature=0.3,
    )


def _parse_json_object(raw: str) -> dict:
    """Extract and parse a JSON object from an LLM response."""
    cleaned = str(raw).strip()
    cleaned = re.sub(r"<[Tt]hink>.*?</[Tt]hink>", "", cleaned, flags=re.DOTALL).strip()
    if "```" in cleaned:
        match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
        if match:
            cleaned = match.group(1).strip()
        else:
            cleaned = re.sub(r"```[a-zA-Z]*", "", cleaned).replace("```", "").strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _normalize_extracted_claims(raw_claims: object, default_scope: str) -> list[dict]:
    """Validate optional claims extracted alongside summary; return [] if malformed."""
    if not isinstance(raw_claims, list):
        return []
    normalized: list[dict] = []
    for item in raw_claims[:6]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("claim_text") or "").strip()
        if len(text) < 8:
            continue
        ctype = str(item.get("claim_type") or "factual").strip().lower()
        if ctype not in _ALLOWED_CLAIM_TYPES:
            ctype = "factual"
        normalized.append({
            "claim_text": text,
            "claim_type": ctype,
            "scope": str(item.get("scope") or default_scope).strip()[:200],
            "section_hint": str(item.get("section_hint") or "").strip()[:100],
        })
    return normalized


def _update_coverage_chars_analyzed(paper: dict, analyzed_len: int, full_text_len: int) -> str:
    """Update honest source_coverage metadata based on chars actually sent to the LLM."""
    coverage = dict(paper.get("source_coverage") or {})
    abstract_only = bool(paper.get("abstract_only", True))
    status = coverage.get("status") or ("abstract_only" if abstract_only else "full_text")
    coverage["chars_extracted"] = coverage.get("chars_extracted") or full_text_len
    coverage["chars_analyzed"] = analyzed_len
    if not abstract_only and full_text_len > analyzed_len:
        status = "partial_full_text"
        coverage["truncated"] = True
    coverage["status"] = status
    paper["source_coverage"] = coverage
    return status


def _level_style_instruction(expertise_level: str) -> str:
    level = (expertise_level or "intermediate").strip().lower()
    if level == "beginner":
        return (
            "Reader level: BEGINNER. Use plain, accessible language, explain jargon in-line, "
            "highlight core intuition, and avoid dense mathematical notation while staying strictly factual."
        )
    if level == "advanced":
        return (
            "Reader level: ADVANCED. Use concise academic prose, emphasize quantitative metrics, "
            "architectural trade-offs, experimental assumptions, methodological limits, and contradictions."
        )
    return "Reader level: INTERMEDIATE. Balance clear explanations with concrete methods, findings, and practical takeaways."


def _summarize_single_paper(
    paper: dict,
    model: str | None = None,
    expertise_level: str = "intermediate",
) -> tuple[dict, list[dict], bool]:
    """Summarize a single paper and extract atomic claims in one Groq call.
    Falls back cleanly to summary-only (claims=[]) if claim JSON is absent or malformed.
    Returns (summary, raw_claims, succeeded).
    """
    title = paper.get("title", "Unknown")
    abstract = paper.get("abstract", "")
    full_text = paper.get("full_text", abstract) or ""
    abstract_only = paper.get("abstract_only", True)

    # Truncate to _MAX_ANALYSIS_CHARS to respect payload & TPM rate limits
    text_for_llm = full_text[:_MAX_ANALYSIS_CHARS] if full_text else abstract
    cov_status = _update_coverage_chars_analyzed(paper, len(text_for_llm), len(full_text))

    note_map = {
        "abstract_only": "[ABSTRACT ONLY]",
        "partial_full_text": f"[PARTIAL FULL TEXT — {len(text_for_llm)}/{len(full_text)} chars analyzed]",
        "full_text": "[FULL TEXT AVAILABLE]",
    }
    source_note = note_map.get(cov_status, "[ABSTRACT ONLY]")

    human_msg = f"""Paper: {title}
Source: {source_note}
{_level_style_instruction(expertise_level)}

Text:
{text_for_llm}
"""

    llm = _get_llm(model)

    try:
        max_retries = 2
        response = None
        for attempt in range(max_retries):
            try:
                # Throttling to prevent 429 Too Many Requests on free tier
                time.sleep(2.0)

                response = llm.invoke([
                    SystemMessage(content=PER_PAPER_SYSTEM),
                    HumanMessage(content=human_msg),
                ])
                break
            except Exception as e:
                if "429" in str(e) and attempt < max_retries - 1:
                    logger.warning(f"Rate limited (429). Retrying in {2 ** attempt + 2}s...")
                    time.sleep(2 ** attempt + 2)
                else:
                    raise e

        parsed = _parse_json_object(response.content)
        summary = {
            "tldr": parsed.get("tldr", "N/A"),
            "problem": parsed.get("problem", "N/A"),
            "method": parsed.get("method", "N/A"),
            "findings": parsed.get("findings", "N/A"),
            "limitations": parsed.get("limitations", "N/A"),
        }
        default_scope = "abstract-only" if cov_status == "abstract_only" else cov_status
        extracted_claims = _normalize_extracted_claims(parsed.get("claims"), default_scope=default_scope)
        logger.info(f"Summarized: {title[:60]} ({len(extracted_claims)} claims)")
        return summary, extracted_claims, True

    except Exception as e:
        logger.error(f"Summary failed for '{title}': {e}")
        return {
            "tldr": "Summary generation failed.",
            "problem": "Error during summarization.",
            "method": "N/A",
            "findings": "N/A",
            "limitations": "N/A",
        }, [], False


def _default_structured_synthesis(
    summary_text: str,
    papers: list[dict],
    expertise_level: str = "intermediate",
) -> dict:
    cov_counts = {"full_text": 0, "partial_full_text": 0, "abstract_only": 0}
    for p in papers:
        st = (p.get("source_coverage") or {}).get("status") or (
            "abstract_only" if p.get("abstract_only", True) else "full_text"
        )
        cov_counts[st] = cov_counts.get(st, 0) + 1
    scope_note = (
        f"Based on {len(papers)} retrieved paper(s): "
        f"{cov_counts['full_text']} full text, "
        f"{cov_counts['partial_full_text']} partial full text, "
        f"{cov_counts['abstract_only']} abstract-only."
    )
    return {
        "summary_paragraph": summary_text,
        "evidence_summary": summary_text,
        "key_findings": [],
        "interpretation": "",
        "disagreements": [],
        "limitations": [scope_note] if cov_counts["abstract_only"] or cov_counts["partial_full_text"] else [],
        "research_gaps": [],
        "search_scope_note": scope_note,
        "expertise_level": expertise_level,
        "glossary": [],
        "learning_roadmap": [],
    }


def _generate_synthesis(
    papers: list[dict],
    topic: str,
    model: str | None = None,
    expertise_level: str = "intermediate",
    direction: str = "",
) -> tuple[str, dict, bool]:
    """Generate structured cross-paper synthesis separating evidence from interpretation.
    Returns (summary_paragraph, structured_synthesis, succeeded).
    """
    summaries_text = ""
    for i, p in enumerate(papers, 1):
        s = p.get("summary", {})
        cov = (p.get("source_coverage") or {}).get("status") or (
            "abstract_only" if p.get("abstract_only", True) else "full_text"
        )
        summaries_text += f"""
Paper {i}: {p.get('title', 'Unknown')} [{cov.upper()}]
- TL;DR: {s.get('tldr', 'N/A')}
- Method: {s.get('method', 'N/A')}
- Findings: {s.get('findings', 'N/A')}
- Limitations: {s.get('limitations', 'N/A')}
"""

    beginner_extra = (
        '\nAlso include optional keys "glossary": [{"term": "...", "definition": "simple 1-sentence meaning"}] '
        'and "learning_roadmap": ["1. Start with Paper X because ..."].'
        if expertise_level == "beginner"
        else ""
    )
    focus_line = f"\nUser focus / direction: {direction}" if direction else ""
    human_msg = f"""Topic: {topic}{focus_line}
{_level_style_instruction(expertise_level)}{beginner_extra}

Paper summaries:
{summaries_text}
"""

    llm = _get_llm(model)

    try:
        response = llm.invoke([
            SystemMessage(content=SYNTHESIS_SYSTEM),
            HumanMessage(content=human_msg),
        ])
        raw = str(response.content).strip()
        try:
            parsed = _parse_json_object(raw)
            summary_paragraph = str(parsed.get("summary_paragraph") or "").strip()
            fallback = _default_structured_synthesis(summary_paragraph or raw, papers)
            structured = {
                "summary_paragraph": summary_paragraph or fallback["summary_paragraph"],
                "evidence_summary": str(parsed.get("evidence_summary") or summary_paragraph).strip(),
                "key_findings": parsed.get("key_findings") if isinstance(parsed.get("key_findings"), list) else [],
                "interpretation": str(parsed.get("interpretation") or "").strip(),
                "disagreements": [str(x) for x in (parsed.get("disagreements") or []) if str(x).strip()] if isinstance(parsed.get("disagreements"), list) else [],
                "limitations": [str(x) for x in (parsed.get("limitations") or []) if str(x).strip()] if isinstance(parsed.get("limitations"), list) else fallback["limitations"],
                "research_gaps": [str(x) for x in (parsed.get("research_gaps") or []) if str(x).strip()] if isinstance(parsed.get("research_gaps"), list) else [],
                "search_scope_note": str(parsed.get("search_scope_note") or fallback["search_scope_note"]).strip(),
                "expertise_level": expertise_level,
                "glossary": [
                    {"term": str(g["term"]).strip(), "definition": str(g["definition"]).strip()}
                    for g in (parsed.get("glossary") or [])
                    if isinstance(g, dict) and g.get("term") and g.get("definition")
                ][:8],
                "learning_roadmap": [
                    str(step).strip()
                    for step in (parsed.get("learning_roadmap") or [])
                    if str(step).strip()
                ][:5],
            }
            logger.info(f"Generated structured synthesis ({len(structured['summary_paragraph'])} chars)")
            return structured["summary_paragraph"], structured, True
        except Exception:
            # Backward-compatible plain-paragraph fallback
            logger.warning("Synthesis JSON parse failed; falling back to plain paragraph")
            structured = _default_structured_synthesis(raw, papers)
            return raw, structured, True
    except Exception as e:
        logger.error(f"Synthesis generation failed: {e}")
        msg = "Cross-paper synthesis could not be generated due to an error."
        return msg, _default_structured_synthesis(msg, papers), False


# ── LangGraph Node ────────────────────────────────────────────────────────────


def summarize_papers(state: ResearchState) -> dict:
    """LangGraph node: papers_with_text → papers with summaries, raw claims + synthesis."""
    papers = state.get("papers_with_text", [])
    topic = state.get("topic", "")
    model_name = state.get("model") or settings.model
    expertise_level = (state.get("expertise_level") or "intermediate").strip().lower()
    if expertise_level not in ("beginner", "intermediate", "advanced"):
        expertise_level = "intermediate"
    direction = (state.get("direction") or "").strip()
    logger.info(f"Summarizing {len(papers)} papers (model={model_name}, level={expertise_level})")

    errors: list[str] = []
    if not papers:
        return {
            "papers_completed": [],
            "synthesis": "",
            "structured_synthesis": _default_structured_synthesis("", [], expertise_level=expertise_level),
            "branch_statuses": {"summarizer": "not_applicable"},
            "errors": errors,
            "status": "summarized",
        }

    ok_count = 0
    for paper in papers:
        summary, raw_claims, ok = _summarize_single_paper(
            paper,
            model=model_name,
            expertise_level=expertise_level,
        )
        paper["summary"] = summary
        paper["claims"] = raw_claims
        if ok:
            ok_count += 1
        else:
            errors.append(f"Summary generation failed for '{paper.get('title', 'Unknown')}'.")

    # Generate structured cross-paper synthesis
    synthesis, structured_synthesis, synth_ok = _generate_synthesis(
        papers,
        topic,
        model=model_name,
        expertise_level=expertise_level,
        direction=direction,
    )
    if not synth_ok:
        errors.append("Cross-paper synthesis generation failed.")

    if ok_count == len(papers) and synth_ok:
        branch_status = "completed"
    elif ok_count == 0 and not synth_ok:
        branch_status = "failed"
    else:
        branch_status = "partial"

    return {
        "papers_completed": papers,
        "synthesis": synthesis,
        "structured_synthesis": structured_synthesis,
        "branch_statuses": {"summarizer": branch_status},
        "errors": errors,
        "status": "summarized",
    }
