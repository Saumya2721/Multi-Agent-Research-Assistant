"""Application entry points for local research clients."""

from llm.core.config import MODEL, settings


def run_research(initial_state):
    from llm.pipeline.graph import research_graph

    return research_graph.invoke(initial_state)


def stream_research(initial_state, **options):
    from llm.pipeline.graph import research_graph

    return research_graph.stream(initial_state, **options)


def get_cached_papers(topic):
    from llm.cache.cache import cache

    return cache.get("papers", topic)


def query_papers(
    topic: str,
    question: str,
    run_id: str | None = None,
    collection_name: str | None = None,
):
    from llm.rag.query import query_papers as query

    return query(topic, question, run_id=run_id, collection_name=collection_name)


__all__ = [
    "MODEL",
    "settings",
    "get_cached_papers",
    "query_papers",
    "run_research",
    "stream_research",
]
