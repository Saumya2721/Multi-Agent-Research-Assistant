"""Canonical paper identity resolution and reusable finding extraction/versioning."""

from __future__ import annotations

import hashlib
import re
from typing import Any

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_ARXIV_RE = re.compile(r"(?:arxiv(?:\.org/(?:abs|pdf)/|:))(\d{4}\.\d{4,5}(?:v\d+)?)", re.IGNORECASE)
_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)


def normalize_doi(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = _DOI_PREFIX_RE.sub("", str(raw).strip()).strip().lower()
    if "/" in cleaned and len(cleaned) >= 6:
        return cleaned
    return None


def extract_arxiv_id(paper: dict[str, Any]) -> str | None:
    for candidate in (
        paper.get("arxiv_id"),
        paper.get("paper_id"),
        paper.get("url"),
        paper.get("pdf_url"),
    ):
        if not candidate:
            continue
        text = str(candidate).strip()
        match = _ARXIV_RE.search(text)
        if match:
            # Strip trailing version suffix (v1, v2) so revisions map to one canonical paper
            return re.sub(r"v\d+$", "", match.group(1).lower())
        if re.match(r"^\d{4}\.\d{4,5}(?:v\d+)?$", text):
            return re.sub(r"v\d+$", "", text.lower())
    return None


def normalize_title(title: str | None) -> str:
    lowered = (title or "").strip().lower()
    return _NON_ALNUM_RE.sub(" ", lowered).strip()


def _first_author_token(authors: list[Any] | None) -> str:
    if not authors:
        return "unknown"
    first = str(authors[0]).strip().lower()
    if not first:
        return "unknown"
    parts = [p for p in _NON_ALNUM_RE.split(first) if p]
    return parts[-1] if parts else "unknown"


def resolve_paper_identity(
    paper: dict[str, Any],
    existing_papers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve a paper dict to a layered canonical identity key.

    Priority:
      1. Exact DOI
      2. Exact arXiv ID (version-stripped)
      3. Normalized title + first author surname + year
    If a title matches an existing canonical record with conflicting metadata
    (no shared DOI/arXiv ID), marks `resolution_status="needs_review"` rather than
    blindly merging distinct works.
    """
    doi = normalize_doi(paper.get("doi"))
    arxiv_id = extract_arxiv_id(paper)
    norm_title = normalize_title(paper.get("title"))
    author_tok = _first_author_token(paper.get("authors"))
    year = paper.get("year")
    year_str = str(year) if year else "ny"

    if doi:
        canonical_key = f"doi:{doi}"
        key_type = "doi"
    elif arxiv_id:
        canonical_key = f"arxiv:{arxiv_id}"
        key_type = "arxiv"
    else:
        short_hash = hashlib.sha1(f"{norm_title}|{author_tok}|{year_str}".encode("utf-8")).hexdigest()[:12]
        canonical_key = f"title:{short_hash}"
        key_type = "title_author_year"

    resolution_status = "resolved"
    matched_id: str | None = None

    if existing_papers:
        for ex in existing_papers:
            ex_doi = normalize_doi(ex.get("doi"))
            ex_arxiv = ex.get("arxiv_id")
            if doi and ex_doi and doi == ex_doi:
                return {
                    "canonical_key": ex.get("canonical_key") or canonical_key,
                    "doi": doi,
                    "arxiv_id": arxiv_id or ex_arxiv,
                    "normalized_title": norm_title,
                    "key_type": "doi",
                    "resolution_status": "resolved",
                    "matched_paper_id": ex.get("id"),
                }
            if arxiv_id and ex_arxiv and arxiv_id == str(ex_arxiv).lower():
                return {
                    "canonical_key": ex.get("canonical_key") or canonical_key,
                    "doi": doi or ex_doi,
                    "arxiv_id": arxiv_id,
                    "normalized_title": norm_title,
                    "key_type": "arxiv",
                    "resolution_status": "resolved",
                    "matched_paper_id": ex.get("id"),
                }

        # Fallback ambiguity check: same normalized title, different key
        if norm_title and len(norm_title) >= 12:
            for ex in existing_papers:
                if ex.get("normalized_title") == norm_title and ex.get("canonical_key") != canonical_key:
                    resolution_status = "needs_review"
                    break

    return {
        "canonical_key": canonical_key,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "normalized_title": norm_title,
        "key_type": key_type,
        "resolution_status": resolution_status,
        "matched_paper_id": matched_id,
    }


def build_finding_key(canonical_paper_key: str, statement: str) -> str:
    norm = normalize_title(statement)
    digest = hashlib.sha256(f"{canonical_paper_key}|{norm}".encode("utf-8")).hexdigest()[:20]
    return f"fnd_{digest}"


def _default_confidence_for_status(verification_status: str, scope: str) -> float:
    base = {
        "supported": 0.9,
        "partially_supported": 0.72,
        "contradicted": 0.8,
        "needs_review": 0.5,
        "insufficient_evidence": 0.35,
    }.get(verification_status, 0.5)
    if scope == "full_text":
        return min(1.0, round(base + 0.05, 4))
    if scope == "abstract_only":
        return max(0.1, round(base - 0.1, 4))
    return round(base, 4)


def extract_findings_from_paper(
    paper: dict[str, Any],
    canonical_paper_key: str,
    run_id: str,
    paper_id: str | None = None,
    objective_id: str | None = None,
) -> list[dict[str, Any]]:
    """Extract reusable finding candidates from a paper's claims (or summary TLDR fallback)."""
    coverage = paper.get("source_coverage") or {}
    scope = str(coverage.get("status") or ("abstract_only" if paper.get("abstract_only", True) else "full_text"))
    claims = paper.get("claims") or []
    evidence_spans = paper.get("evidence_spans") or []

    findings: list[dict[str, Any]] = []
    if claims:
        for claim in claims:
            if not isinstance(claim, dict):
                continue
            statement = str(claim.get("claim_text") or "").strip()
            if len(statement) < 12:
                continue
            ver_status = str(claim.get("verification_status") or "needs_review").strip()
            conf_raw = claim.get("confidence")
            if isinstance(conf_raw, (int, float)):
                confidence = max(0.0, min(1.0, round(float(conf_raw), 4)))
            else:
                confidence = _default_confidence_for_status(ver_status, scope)

            linked_evidence = [
                {
                    "text": claim.get("evidence_excerpt") or sp.get("text", ""),
                    "section": sp.get("section", claim.get("section", "")),
                    "span_id": sp.get("span_id"),
                }
                for sp in evidence_spans[:3]
                if isinstance(sp, dict)
            ]
            if not linked_evidence and claim.get("rationale"):
                linked_evidence = [{"text": str(claim["rationale"])[:300], "section": "verification"}]

            findings.append(
                {
                    "finding_key": build_finding_key(canonical_paper_key, statement),
                    "statement": statement,
                    "status": "challenged" if ver_status == "contradicted" else "active",
                    "confidence": confidence,
                    "verification_status": ver_status,
                    "scope": scope,
                    "paper_id": paper_id,
                    "run_id": run_id,
                    "objective_id": objective_id,
                    "evidence": linked_evidence,
                    "provenance": {
                        "paper_title": paper.get("title", "Untitled"),
                        "canonical_key": canonical_paper_key,
                        "doi": paper.get("doi"),
                        "claim_id": claim.get("claim_id"),
                        "support_relation": claim.get("support_relation"),
                    },
                }
            )
        return findings

    # Fallback: emit one finding from paper summary TLDR if no atomic claims exist
    summary = paper.get("summary") or {}
    tldr = str(summary.get("tldr") or "").strip() if isinstance(summary, dict) else ""
    if len(tldr) >= 12:
        findings.append(
            {
                "finding_key": build_finding_key(canonical_paper_key, tldr),
                "statement": tldr,
                "status": "active",
                "confidence": _default_confidence_for_status("needs_review", scope),
                "verification_status": "needs_review",
                "scope": scope,
                "paper_id": paper_id,
                "run_id": run_id,
                "objective_id": objective_id,
                "evidence": [],
                "provenance": {
                    "paper_title": paper.get("title", "Untitled"),
                    "canonical_key": canonical_paper_key,
                    "doi": paper.get("doi"),
                    "source": "summary_tldr_fallback",
                },
            }
        )
    return findings


def classify_finding_change(
    existing: dict[str, Any],
    incoming: dict[str, Any],
) -> tuple[str | None, str | None]:
    """Compare an existing finding with an incoming observation.

    Returns `(new_status, change_reason)` or `(None, None)` if unchanged.
    """
    old_ver = str(existing.get("verification_status") or "")
    new_ver = str(incoming.get("verification_status") or "")
    old_scope = str(existing.get("scope") or "abstract_only")
    new_scope = str(incoming.get("scope") or "abstract_only")
    old_conf = float(existing.get("confidence", 0.5))
    new_conf = float(incoming.get("confidence", 0.5))

    if new_ver == "contradicted" and old_ver != "contradicted":
        return "challenged", f"Verification shifted from {old_ver} to contradicted."
    if old_scope == "abstract_only" and new_scope in ("partial_full_text", "full_text"):
        return "superseded", f"Re-verified using {new_scope} instead of abstract_only."
    if old_ver != new_ver:
        return "updated", f"Verification status updated from {old_ver} to {new_ver}."
    if abs(new_conf - old_conf) >= 0.08:
        return "updated", f"Confidence shifted from {old_conf:.2f} to {new_conf:.2f}."
    return None, None
