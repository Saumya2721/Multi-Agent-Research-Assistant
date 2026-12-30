"""User-supplied PDF validation, safe user-scoped storage, and bounded text extraction."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

from llm.agents.fulltext import (
    _extract_sections,
    _extract_text_from_pdf,
    _is_garbled,
    _make_coverage,
)
from llm.core.config import settings as llm_settings
from llm.providers.scholarly.github_artifacts import extract_code_links

logger = logging.getLogger(__name__)

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class DocumentValidationError(Exception):
    """Raised when an uploaded document violates PDF type, size, or readability rules."""


def sanitize_filename(name: str | None) -> str:
    base = Path(name or "document.pdf").name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._") or "document.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned[:120]


def validate_and_extract_pdf(
    pdf_bytes: bytes,
    filename: str | None,
    max_bytes: int | None = None,
) -> dict[str, Any]:
    """Validate uploaded PDF bytes and extract sections + honest source_coverage."""
    limit = max_bytes if max_bytes is not None else llm_settings.max_pdf_bytes
    safe_name = sanitize_filename(filename)

    if not pdf_bytes:
        raise DocumentValidationError("Uploaded PDF file is empty.")
    if len(pdf_bytes) > limit:
        raise DocumentValidationError(
            f"PDF exceeds maximum allowed size ({limit // (1024 * 1024)} MB)."
        )
    if not (filename or "document.pdf").lower().endswith(".pdf"):
        raise DocumentValidationError("Only PDF files (.pdf) are supported.")
    if not pdf_bytes.startswith(b"%PDF-"):
        raise DocumentValidationError("Uploaded file is not a valid PDF document.")

    try:
        full_text, pages_fetched, total_pages = _extract_text_from_pdf(pdf_bytes)
    except Exception as exc:
        raise DocumentValidationError(f"Could not parse PDF content: {exc}") from exc

    if not full_text.strip() or _is_garbled(full_text):
        raise DocumentValidationError(
            "Could not extract readable text from the PDF (it may be scanned or image-only)."
        )

    sections = _extract_sections(full_text)
    truncated = total_pages > pages_fetched
    coverage = _make_coverage(
        "partial_full_text" if truncated else "full_text",
        pages_fetched=pages_fetched,
        total_pages=total_pages,
        chars_extracted=len(full_text),
        sections_detected=len(sections),
        truncated=truncated,
        text_for_hash=full_text,
    )
    abstract = sections.get("Abstract") or full_text[:1000]
    digest = hashlib.sha256(pdf_bytes).hexdigest()[:16]
    doc_id = str(uuid4())
    title = Path(safe_name).stem.replace("_", " ").replace("-", " ").strip() or "Uploaded Document"

    paper: dict[str, Any] = {
        "paper_id": f"upload:{digest}",
        "document_id": doc_id,
        "title": title,
        "authors": ["User Upload"],
        "year": None,
        "abstract": abstract[:1500],
        "venue": "User Uploaded PDF",
        "url": None,
        "pdf_url": None,
        "doi": None,
        "source": "user_upload",
        "citation_count": 0,
        "full_text": full_text,
        "sections": sections,
        "abstract_only": False,
        "source_coverage": coverage,
    }
    paper["code_links"] = extract_code_links(paper)
    return paper


def run_single_document_pipeline(
    paper: dict[str, Any],
    topic: str,
    run_id: str,
    user_id: str,
    rag_collection: str,
    model: str | None = None,
    expertise_level: str = "intermediate",
    direction: str = "",
) -> dict[str, Any]:
    """Run summarize → extract_quotes → verify_claims → index_rag → format_output on one PDF."""
    from llm.agents.claim_verifier import verify_claims
    from llm.agents.formatter import format_output
    from llm.agents.quote_extractor import extract_quotes
    from llm.agents.summarizer import summarize_papers
    from llm.rag.indexer import index_papers_for_rag

    state: dict[str, Any] = {
        "topic": topic,
        "run_id": run_id,
        "user_id": user_id,
        "workflow_version": llm_settings.workflow_version,
        "max_papers": 1,
        "citation_style": "apa",
        "model": model or llm_settings.model,
        "expertise_level": expertise_level,
        "direction": direction,
        "rag_collection": rag_collection,
        "papers_with_text": [paper],
        "branch_statuses": {"retrieval": "not_applicable", "fulltext": "completed"},
        "errors": [],
    }

    for node_fn in (summarize_papers, extract_quotes, verify_claims, index_papers_for_rag, format_output):
        update = node_fn(state)
        for k, v in update.items():
            if k == "errors":
                state["errors"] = list(state.get("errors") or []) + list(v or [])
            elif k == "branch_statuses" and isinstance(v, dict):
                merged = dict(state.get("branch_statuses") or {})
                merged.update(v)
                state["branch_statuses"] = merged
            else:
                state[k] = v

    return state
