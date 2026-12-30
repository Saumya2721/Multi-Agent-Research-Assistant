"""
Claim Verification Agent
Verifies atomic claims extracted per paper against verified evidence spans
(and section text fallback). Uses Jev decision API with a deterministic
heuristic fallback (polarity/negation + overlap + abstract-only scope guard).
"""

from __future__ import annotations

import hashlib
import logging
import re

from llm.core.state import ResearchState
from llm.eval.citation_judge import _content_tokens, _heuristic_citation_support
from llm.providers.jev import get_jev_client

logger = logging.getLogger(__name__)

# Patterns suggesting a claim asserts details rarely present in an abstract alone
_FULL_TEXT_ONLY_HINTS = re.compile(
    r"\b(appendix|ablation|table\s+\d+|figure\s+\d+|hyperparameter|epoch|learning rate|batch size|proof)\b",
    re.IGNORECASE,
)


def _fallback_claims_from_summary(paper: dict) -> list[dict]:
    """Derive deterministic candidate claims from paper summary when combined extraction is empty."""
    summary = paper.get("summary") or {}
    cov_status = (paper.get("source_coverage") or {}).get("status") or (
        "abstract_only" if paper.get("abstract_only", True) else "full_text"
    )
    candidates: list[dict] = []
    for field, ctype, hint in (
        ("findings", "factual", "Results / Findings"),
        ("method", "method", "Method"),
        ("limitations", "limitation", "Limitations"),
    ):
        text = str(summary.get(field) or "").strip()
        if not text or text in ("N/A", "Error during summarization.", "Summary generation failed."):
            continue
        # Take first concise sentence if multi-sentence
        first_sent = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0].strip()
        if len(first_sent) >= 12:
            candidates.append({
                "claim_text": first_sent,
                "claim_type": ctype,
                "scope": "abstract-only" if cov_status == "abstract_only" else cov_status,
                "section_hint": hint,
            })
    return candidates


def _select_best_evidence(claim_text: str, paper: dict) -> tuple[str, list[str], str]:
    """Select the highest-overlap evidence span (or section fallback) for a claim.
    Returns (excerpt_text, evidence_span_ids, section_label).
    """
    claim_tokens = _content_tokens(claim_text)
    spans = paper.get("evidence_spans") or []

    best_span: dict | None = None
    best_overlap = -1.0
    for span in spans:
        span_text = str(span.get("text") or "")
        span_tokens = _content_tokens(span_text)
        if not span_tokens:
            continue
        overlap = len(claim_tokens & span_tokens) / max(len(claim_tokens), 1)
        if overlap > best_overlap:
            best_overlap = overlap
            best_span = span

    if best_span is not None and best_overlap >= 0.15:
        span_id = best_span.get("span_id")
        return (
            str(best_span.get("text") or ""),
            [span_id] if span_id else [],
            str(best_span.get("section") or "Unknown"),
        )

    # Section / full_text fallback when no verified quote matches well
    full_text = str(paper.get("full_text") or paper.get("abstract") or "")
    sections = paper.get("sections") or {}
    best_sec_name = "Full Text"
    best_sec_text = full_text[:1200]
    best_sec_overlap = -1.0
    for sec_name, sec_text in sections.items():
        if sec_name.lower() in ("references", "bibliography"):
            continue
        sec_tokens = _content_tokens(sec_text[:1500])
        if not sec_tokens:
            continue
        ov = len(claim_tokens & sec_tokens) / max(len(claim_tokens), 1)
        if ov > best_sec_overlap:
            best_sec_overlap = ov
            best_sec_name = sec_name
            best_sec_text = sec_text[:1200]

    return best_sec_text, [], best_sec_name


def verify_single_claim(
    claim: dict,
    paper: dict,
    jev_client=None,
) -> dict:
    """Verify one atomic claim against the paper's evidence spans and coverage."""
    paper_id = str(paper.get("paper_id") or paper.get("title") or "unknown")
    claim_text = str(claim.get("claim_text") or "").strip()
    cov_status = (paper.get("source_coverage") or {}).get("status") or (
        "abstract_only" if paper.get("abstract_only", True) else "full_text"
    )
    claim_id = claim.get("claim_id") or f"cl_{hashlib.sha256(f'{paper_id}:{claim_text}'.encode()).hexdigest()[:10]}"

    excerpt, span_ids, section_label = _select_best_evidence(claim_text, paper)
    if not excerpt.strip():
        return {
            "claim_id": claim_id,
            "paper_id": paper_id,
            "claim_text": claim_text,
            "claim_type": claim.get("claim_type", "factual"),
            "scope": claim.get("scope", cov_status),
            "section_hint": claim.get("section_hint") or section_label,
            "verification_status": "insufficient_evidence",
            "support_relation": "contextualizes",
            "confidence": 0.9,
            "rationale": "No source text or evidence span available for verification.",
            "evidence_span_ids": [],
            "verification_provider": "heuristic",
            "source_coverage_status": cov_status,
        }

    client = jev_client if jev_client is not None else get_jev_client()
    jev_result = client.verify_claim_support(claim_text, excerpt, source_coverage_status=cov_status)

    if jev_result is not None:
        status = jev_result["verification_status"]
        relation = jev_result["support_relation"]
        confidence = jev_result["confidence"]
        rationale = jev_result["rationale"]
        provider = jev_result.get("provider", "jev")
    else:
        heur = _heuristic_citation_support(claim_text, excerpt)
        rationale = str(heur.get("rationale") or "")
        confidence = float(heur.get("confidence", 0.5))
        provider = "heuristic"

        if "polarity/negation mismatch" in rationale.lower():
            status = "contradicted"
            relation = "contradicts"
        elif heur.get("supported") == 1:
            status = "supported" if span_ids else "partially_supported"
            relation = "supports" if span_ids else "partially_supports"
            if not span_ids:
                rationale = f"{rationale}; matched section text without exact quote span."
        else:
            # Check token overlap loosely to distinguish insufficient vs partially supported
            claim_tokens = _content_tokens(claim_text)
            excerpt_tokens = _content_tokens(excerpt)
            ov = len(claim_tokens & excerpt_tokens) / max(len(claim_tokens), 1)
            if ov >= 0.3:
                status = "partially_supported"
                relation = "partially_supports"
            else:
                status = "insufficient_evidence"
                relation = "contextualizes"

    # Deterministic abstract-only scope guardrail: never mark full-text-specific claims fully supported
    if (
        cov_status == "abstract_only"
        and status == "supported"
        and _FULL_TEXT_ONLY_HINTS.search(claim_text)
    ):
        status = "needs_review"
        relation = "contextualizes"
        rationale = f"{rationale}; downgraded because paper is abstract-only and claim references full-text details."

    return {
        "claim_id": claim_id,
        "paper_id": paper_id,
        "claim_text": claim_text,
        "claim_type": claim.get("claim_type", "factual"),
        "scope": claim.get("scope", "abstract-only" if cov_status == "abstract_only" else cov_status),
        "section_hint": claim.get("section_hint") or section_label,
        "verification_status": status,
        "support_relation": relation,
        "confidence": round(confidence, 4),
        "rationale": rationale,
        "evidence_span_ids": span_ids,
        "verification_provider": provider,
        "source_coverage_status": cov_status,
    }


# ── LangGraph Node ────────────────────────────────────────────────────────────


def verify_claims(state: ResearchState) -> dict:
    """LangGraph node: papers_completed → papers with verified claims & summary counts."""
    papers = state.get("papers_completed", [])
    logger.info(f"Verifying claims for {len(papers)} papers")

    if not papers:
        return {
            "papers_completed": [],
            "claim_verification_summary": {
                "total": 0,
                "supported": 0,
                "partially_supported": 0,
                "contradicted": 0,
                "insufficient_evidence": 0,
                "needs_review": 0,
            },
            "branch_statuses": {"claim_verifier": "not_applicable"},
            "status": "claims_verified",
        }

    jev_client = get_jev_client()
    counts = {
        "total": 0,
        "supported": 0,
        "partially_supported": 0,
        "contradicted": 0,
        "insufficient_evidence": 0,
        "needs_review": 0,
    }
    errors: list[str] = []
    papers_with_claims = 0

    for paper in papers:
        raw_claims = paper.get("claims") or _fallback_claims_from_summary(paper)
        verified_claims: list[dict] = []
        for raw_claim in raw_claims:
            if not isinstance(raw_claim, dict) or not str(raw_claim.get("claim_text") or "").strip():
                continue
            vc = verify_single_claim(raw_claim, paper, jev_client=jev_client)
            verified_claims.append(vc)
            counts["total"] += 1
            st = vc["verification_status"]
            counts[st] = counts.get(st, 0) + 1
        paper["claims"] = verified_claims
        if verified_claims:
            papers_with_claims += 1

    if papers_with_claims == len(papers):
        branch_status = "completed"
    elif papers_with_claims == 0:
        branch_status = "partial"
    else:
        branch_status = "partial"

    logger.info("Claim verification summary: %s", counts)
    return {
        "papers_completed": papers,
        "claim_verification_summary": counts,
        "branch_statuses": {"claim_verifier": branch_status},
        "errors": errors,
        "status": "claims_verified",
    }
