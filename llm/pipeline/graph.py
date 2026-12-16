"""
LangGraph StateGraph wiring for the research pipeline.
Defines the agent graph with conditional edges, retry logic,
and parallel RAG indexing.
"""

import logging

from langgraph.graph import StateGraph, END

from llm.core.state import ResearchState
from llm.agents.orchestrator import generate_queries
from llm.agents.retrieval import retrieve_papers
from llm.agents.fulltext import fetch_fulltext
from llm.agents.summarizer import summarize_papers
from llm.agents.quote_extractor import extract_quotes
from llm.agents.formatter import format_output
from llm.rag.indexer import index_papers_for_rag
from llm.core.config import settings
from llm.providers.jev import get_jev_client

logger = logging.getLogger(__name__)


# ── Routing logic ─────────────────────────────────────────────────────────────


def _should_retry_retrieval(state: ResearchState) -> str:
    """
    Conditional edge after retrieval:
    - If we have < 2 papers AND haven't exhausted retries → retry with broader queries
    - Otherwise → proceed to fulltext fetch
    """
    papers = state.get("papers", [])
    retry_count = state.get("retry_count", 0)
    topic = state.get("topic", "")

    if get_jev_client().should_broaden(topic, len(papers), retry_count, settings.max_retries):
        logger.warning(
            f"Only {len(papers)} papers found (retry {retry_count}/{settings.max_retries}). "
            "Retrying with broader queries."
        )
        return "retry"
    return "continue"


def _increment_retry(state: ResearchState) -> dict:
    """Bump the retry counter before re-generating queries."""
    return {"retry_count": state.get("retry_count", 0) + 1}


def _merge_after_parallel(state: ResearchState) -> dict:
    """
    Join node after the parallel summarization + RAG indexing branches.
    LangGraph requires an explicit node to merge parallel branches.
    This is a pass-through — state is already merged by the framework.
    """
    rag_indexed = state.get("rag_indexed", False)
    chunk_count = state.get("rag_chunk_count", 0)
    if rag_indexed:
        logger.info(f"Parallel merge: RAG indexed {chunk_count} chunks")
    else:
        logger.info("Parallel merge: RAG indexing was skipped or unavailable")
    return {"status": "parallel_complete"}


# ── Graph Construction ────────────────────────────────────────────────────────


def build_graph() -> StateGraph:
    """
    Construct and compile the research pipeline graph.
    
    Flow:
        START → generate_queries → retrieve_papers → [retry?]
                                                    ↓
                                              fetch_fulltext
                                              ↙          ↘
                                  summarize_papers    index_papers_rag  (PARALLEL)
                                        ↓                   ↓
                                  extract_quotes      ────────┘
                                        ↓            ↙
                                  merge_parallel  ←──┘
                                        ↓
                                  format_output → END
    """

    graph = StateGraph(ResearchState)

    # Add nodes
    graph.add_node("generate_queries", generate_queries)
    graph.add_node("retrieve_papers", retrieve_papers)
    graph.add_node("increment_retry", _increment_retry)
    graph.add_node("fetch_fulltext", fetch_fulltext)
    graph.add_node("summarize_papers", summarize_papers)
    graph.add_node("extract_quotes", extract_quotes)
    graph.add_node("index_papers_rag", index_papers_for_rag)
    graph.add_node("merge_parallel", _merge_after_parallel)
    graph.add_node("format_output", format_output)

    # Set entry point
    graph.set_entry_point("generate_queries")

    # Edges
    graph.add_edge("generate_queries", "retrieve_papers")

    # Conditional edge: retry or continue
    graph.add_conditional_edges(
        "retrieve_papers",
        _should_retry_retrieval,
        {
            "retry": "increment_retry",
            "continue": "fetch_fulltext",
        },
    )

    graph.add_edge("increment_retry", "generate_queries")

    # After fulltext fetch: fan out to TWO parallel branches
    # Branch 1: Summarization pipeline
    # Branch 2: RAG indexing pipeline (does not block summarization)
    graph.add_edge("fetch_fulltext", "summarize_papers")
    graph.add_edge("fetch_fulltext", "index_papers_rag")

    # Summarization continues to quote extraction
    graph.add_edge("summarize_papers", "extract_quotes")

    # Both branches converge at merge_parallel
    graph.add_edge("extract_quotes", "merge_parallel")
    graph.add_edge("index_papers_rag", "merge_parallel")

    # After merge → format and finish
    graph.add_edge("merge_parallel", "format_output")
    graph.add_edge("format_output", END)

    return graph.compile()


# Module-level compiled graph
research_graph = build_graph()
