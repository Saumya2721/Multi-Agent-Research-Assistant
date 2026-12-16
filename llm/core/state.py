"""
LangGraph shared state schema for the research pipeline.
Every agent node reads from and writes to this TypedDict.
"""

from __future__ import annotations

import operator
from typing import Annotated, TypedDict


def _merge_lists(left: list, right: list) -> list:
    """Reducer that appends new items to existing list (no duplicates by value)."""
    seen = {id(x) for x in left}
    merged = list(left)
    for item in right:
        if id(item) not in seen:
            merged.append(item)
    return merged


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

    # Added by summarizer
    summary: dict | None     # {tldr, problem, method, findings, limitations}

    # Added by quote extractor
    quotes: list[dict] | None  # [{quote, section, page_or_position}]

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
    max_papers: int
    max_queries: int
    citation_style: str
    model: str

    # Orchestrator output
    search_queries: list[str]
    retry_count: int

    # Retrieval output
    raw_papers: Annotated[list[dict], _merge_lists]
    papers: list[dict]  # deduplicated & ranked

    # Full-text fetch output
    papers_with_text: list[dict]

    # Summarizer + Quote extractor output
    papers_completed: list[dict]  # papers with summaries and quotes attached

    # Synthesis
    synthesis: str

    # Formatter output
    formatted_output: str

    # RAG pipeline (parallel)
    rag_indexed: bool
    rag_chunk_count: int
    rag_collection: str

    # Observability
    errors: Annotated[list[str], operator.add]
    status: Annotated[str, _latest]  # current pipeline stage for UI progress
