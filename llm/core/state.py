"""
LangGraph shared state schema for the research pipeline.
Every agent node reads from and writes to this TypedDict.
"""

from __future__ import annotations

import json
import operator
import re
from typing import Annotated, Literal, TypedDict

BranchStatus = Literal["completed", "partial", "skipped", "failed", "not_applicable"]
CoverageStatus = Literal["abstract_only", "partial_full_text", "full_text"]
ClaimVerificationStatus = Literal[
    "supported",
    "partially_supported",
    "contradicted",
    "insufficient_evidence",
    "needs_review",
]
SupportRelation = Literal["supports", "partially_supports", "contradicts", "contextualizes"]


def _item_dedup_key(item: object) -> str:
    """Compute a stable value-based deduplication key for state list items."""
    if isinstance(item, dict):
        doi = (item.get("doi") or "").strip().lower()
        if doi:
            return f"doi:{doi}"
        paper_id = str(item.get("paper_id") or "").strip()
        source = str(item.get("source") or "").strip().lower()
        if paper_id:
            return f"id:{source}:{paper_id}"
        title = re.sub(r"[^a-z0-9 ]", "", str(item.get("title") or "").lower()).strip()
        if title:
            return f"title:{title}"
        try:
            return f"json:{json.dumps(item, sort_keys=True, default=str)}"
        except Exception:
            return f"repr:{repr(item)}"
    return f"val:{repr(item)}"


def _merge_lists(left: list | None, right: list | None) -> list:
    """Reducer that appends new items to existing list without value duplicates."""
    merged: list = []
    seen: set[str] = set()
    for item in (left or []) + (right or []):
        key = _item_dedup_key(item)
        if key not in seen:
            seen.add(key)
            merged.append(item)
    return merged


def _merge_dicts(left: dict | None, right: dict | None) -> dict:
    """Reducer that shallow-merges parallel branch status updates."""
    merged = dict(left or {})
    merged.update(right or {})
    return merged


class SourceCoverage(TypedDict, total=False):
    """Explicit disclosure of how much of a paper was retrieved and analyzed."""
    status: CoverageStatus
    pages_fetched: int
    total_pages: int | None
    chars_extracted: int
    chars_analyzed: int | None
    sections_detected: int
    truncated: bool
    acquisition_error: str | None
    content_hash: str | None


class EvidenceSpan(TypedDict, total=False):
    """Exact source-verified passage locator."""
    span_id: str
    paper_id: str
    section: str
    page_or_position: str
    text: str
    char_start: int | None
    char_end: int | None
    text_hash: str
    match_type: Literal["exact", "section_fallback"]
    source_coverage_status: CoverageStatus


class ResearchClaim(TypedDict, total=False):
    """Atomic claim extracted from paper analysis with verification metadata."""
    claim_id: str
    paper_id: str
    claim_text: str
    claim_type: Literal["factual", "method", "limitation", "interpretation"]
    scope: str
    section_hint: str
    verification_status: ClaimVerificationStatus
    support_relation: SupportRelation
    confidence: float
    rationale: str
    evidence_span_ids: list[str]
    verification_provider: str
    source_coverage_status: CoverageStatus


class StructuredSynthesis(TypedDict, total=False):
    """Structured cross-paper synthesis separating evidence from interpretation."""
    summary_paragraph: str
    key_findings: list[dict]
    evidence_summary: str
    interpretation: str
    disagreements: list[str]
    limitations: list[str]
    research_gaps: list[str]
    search_scope_note: str
    expertise_level: str
    glossary: list[dict]
    learning_roadmap: list[str]


class PaperMeta(TypedDict, total=False):
    """Metadata for a single paper flowing through the pipeline."""
    paper_id: str           # unique id (arxiv id, S2 id, or DOI)
    title: str
    authors: list[str]
    year: int
    abstract: str
    venue: str
    url: str
    pdf_url: str | None
    doi: str | None
    source: str             # "arxiv", "semantic_scholar", "crossref"
    citation_count: int
    relevance_score: float

    # Added by fulltext agent
    full_text: str | None
    sections: dict[str, str] | None  # section_name → text
    abstract_only: bool
    source_coverage: SourceCoverage

    # Added by summarizer
    summary: dict | None     # {tldr, problem, method, findings, limitations}

    # Added by quote extractor
    quotes: list[dict] | None  # [{quote, section, page_or_position, ...}]
    evidence_spans: list[EvidenceSpan] | None

    # Added by summarizer + claim verifier
    claims: list[ResearchClaim] | None

    # Added by formatter
    citation_string: str | None


def _latest(current: str, update: str) -> str:
    """Reducer that keeps the latest update when parallel nodes update status."""
    return update


class ResearchState(TypedDict, total=False):
    """The shared state passed between all LangGraph nodes."""

    # Input & per-run options (isolated from global settings)
    topic: str
    run_id: str
    user_id: str
    workflow_version: str
    max_papers: int
    max_queries: int
    max_retries: int
    citation_style: str
    model: str
    expertise_level: str  # "beginner" | "intermediate" | "advanced"
    direction: str        # optional focus angle

    # Orchestrator output
    search_queries: list[str]
    retry_count: int

    # Retrieval output
    raw_papers: Annotated[list[dict], _merge_lists]
    papers: list[dict]  # deduplicated & ranked
    retrieval_diagnostics: dict

    # Full-text fetch output
    papers_with_text: list[dict]

    # Summarizer + Quote extractor output
    papers_completed: list[dict]  # papers with summaries and quotes attached

    # Synthesis
    synthesis: str
    structured_synthesis: StructuredSynthesis
    claim_verification_summary: dict

    # Formatter output
    formatted_output: str

    # RAG pipeline (parallel)
    rag_indexed: bool
    rag_status: str  # "indexed" | "skipped" | "failed"
    rag_skip_reason: str | None
    rag_chunk_count: int
    rag_collection: str

    # Observability
    branch_statuses: Annotated[dict[str, str], _merge_dicts]
    errors: Annotated[list[str], operator.add]
    status: Annotated[str, _latest]  # current pipeline stage for UI progress
