"""Automatic long-term memory extraction with strict classification and Jev importance gating."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from llm.core.config import settings
from llm.providers.jev import _extract_json, get_jev_client

logger = logging.getLogger(__name__)

ALLOWED_MEMORY_KINDS = ("preference", "decision", "fact")

_SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|ghp_[0-9A-Za-z]{20,}|eyJ[A-Za-z0-9_-]{20,}|password\s*[:=]\s*\S+)",
    re.IGNORECASE,
)

_TRIVIAL_RE = re.compile(
    r"^(hi|hello|hey|thanks|thank you|ok|okay|cool|great|got it|yes|no|sure|bye)[.!?]*$",
    re.IGNORECASE,
)

EXTRACTION_SYSTEM_PROMPT = """You are a strict memory classifier for an academic research assistant.
Your ONLY job is to decide whether a single chat turn reveals any DURABLE, USER-SPECIFIC point worth remembering across future research sessions.

Classify qualifying points into exactly one kind:
- "preference": Lasting user preferences about style, format, citation style, methodology focus, paper recency, or depth (e.g. "Prefer structured comparison tables", "Prioritize peer-reviewed work after 2022").
- "decision": Explicit research scoping or methodological decisions the user committed to (e.g. "Exclude synthetic-only benchmarks from the literature review", "Compare hybrid sparse-dense retrieval against BM25").
- "fact": Durable facts about the user's own project, goal, domain, or constraints (e.g. "Writing an MSc thesis on hallucination detection in biomedical RAG").

DO NOT extract:
- Greetings, acknowledgements, or conversational filler.
- One-off questions about a specific paper or term (e.g. "What is the F1 score in Table 2?").
- Claims or findings from academic papers (those already live in the report and RAG index).
- Generic textbook facts, assistant suggestions the user didn't commit to, or speculative inferences.
- Credentials, API keys, passwords, emails, or personal identifiers.

Quality bar:
- Most turns have ZERO qualifying memories — returning {"candidates": []} is completely normal and preferred over noisy notes.
- Write each memory as one crisp, standalone, third-person-neutral imperative or declarative statement (10 to 240 chars).
- Assign importance in [0.0, 1.0]. Only truly durable, reusable points should be >= 0.7.

Return ONLY valid JSON:
{"candidates": [{"kind": "preference"|"decision"|"fact", "content": "...", "importance": 0.0..1.0, "rationale": "brief reason"}]}"""


@dataclass
class MemoryCandidate:
    kind: str
    content: str
    importance: float
    rationale: str = ""
    gated_by: str = "groq"
    metadata: dict[str, Any] = field(default_factory=dict)


def _passes_deterministic_safety(content: str) -> bool:
    cleaned = content.strip()
    if len(cleaned) < 12 or len(cleaned) > 320:
        return False
    if _TRIVIAL_RE.match(cleaned):
        return False
    if _SECRET_RE.search(cleaned):
        return False
    return True


def extract_memories_from_turn(
    user_message: str,
    assistant_message: str = "",
    topic: str = "",
    model: str | None = None,
    importance_threshold: float = 0.7,
    max_candidates: int = 3,
    jev_client=None,
) -> list[MemoryCandidate]:
    """Extract and importance-gate durable long-term memories from a single chat turn.

    Returns an empty list when Groq is unconfigured, the turn is trivial, or no
    candidate clears the safety filter and importance gate.
    """
    user_text = (user_message or "").strip()
    if len(user_text) < 10 or _TRIVIAL_RE.match(user_text):
        return []
    if not settings.groq_api_key:
        return []

    human_prompt = (
        f"Research topic: {topic or '(unspecified)'}\n\n"
        f"User message:\n{user_text[:1500]}\n\n"
        f"Assistant reply (context only — do NOT extract paper facts unless user explicitly decided on them):\n"
        f"{(assistant_message or '')[:800]}"
    )

    try:
        llm = ChatGroq(
            model=model or settings.model,
            api_key=settings.groq_api_key,
            temperature=0.0,
            max_tokens=450,
        )
        response = llm.invoke([
            SystemMessage(content=EXTRACTION_SYSTEM_PROMPT),
            HumanMessage(content=human_prompt),
        ])
        parsed = _extract_json(str(response.content))
    except Exception as exc:
        logger.warning("Memory extraction Groq call failed: %s", exc)
        return []

    raw_items = parsed.get("candidates") if isinstance(parsed, dict) else []
    if not isinstance(raw_items, list) or not raw_items:
        return []

    jev = jev_client if jev_client is not None else get_jev_client()
    accepted: list[MemoryCandidate] = []

    for item in raw_items:
        if len(accepted) >= max_candidates or not isinstance(item, dict):
            break
        kind = str(item.get("kind", "")).strip().lower()
        content = str(item.get("content", "")).strip()
        rationale = str(item.get("rationale", "")).strip()[:240]
        try:
            groq_score = max(0.0, min(1.0, float(item.get("importance", 0.0))))
        except (TypeError, ValueError):
            groq_score = 0.0

        if kind not in ALLOWED_MEMORY_KINDS:
            continue
        if not _passes_deterministic_safety(content):
            continue
        # Pre-filter weak candidates before spending a Jev gate call
        if groq_score < max(0.5, importance_threshold - 0.15):
            continue

        jev_score = jev.score_memory_importance(content=content, kind=kind, topic=topic)
        if jev_score is not None:
            final_score = jev_score
            gated_by = "jev"
        else:
            final_score = groq_score
            gated_by = "groq_fallback"

        if final_score < importance_threshold:
            continue

        accepted.append(
            MemoryCandidate(
                kind=kind,
                content=content,
                importance=round(final_score, 4),
                rationale=rationale,
                gated_by=gated_by,
                metadata={
                    "groq_importance": round(groq_score, 4),
                    "jev_importance": round(jev_score, 4) if jev_score is not None else None,
                    "gated_by": gated_by,
                    "rationale": rationale,
                },
            )
        )

    return accepted
