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
    model: str | None = None,
    chat_history: list[dict] | None = None,
    existing_summary: str = "",
    long_term_memories: list[str] | None = None,
    thread_id: str | None = None,
    expertise_level: str = "intermediate",
):
    from llm.rag.query import query_papers as query

    return query(
        topic,
        question,
        run_id=run_id,
        collection_name=collection_name,
        model=model,
        chat_history=chat_history,
        existing_summary=existing_summary,
        long_term_memories=long_term_memories,
        thread_id=thread_id,
        expertise_level=expertise_level,
    )


__all__ = [
    "MODEL",
    "settings",
    "get_cached_papers",
    "query_papers",
    "run_research",
    "stream_research",
]
