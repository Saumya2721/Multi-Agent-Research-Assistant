"""
Orchestrator / Planner Agent
Takes a raw user topic and decomposes it into 2-4 focused search queries
using the Groq LLM.
"""

import json
import logging
import re

from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage, HumanMessage

from llm.core.config import settings
from llm.providers.jev import get_jev_client
from llm.core.state import ResearchState

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a research query planner. Given a research topic or question,
generate 2-4 focused, specific search queries that would find relevant academic papers.

Rules:
- Each query should target a different angle or sub-topic.
- Use precise academic terminology.
- If the topic is broad, narrow it to the most impactful sub-areas.
- If the topic is already specific, generate variations and related terms.
- Return ONLY a JSON array of query strings, nothing else.

Example input: "retrieval-augmented generation"
Example output: ["retrieval augmented generation LLM", "RAG knowledge retrieval neural", "dense passage retrieval question answering", "in-context learning external knowledge"]
"""


def generate_queries(state: ResearchState) -> dict:
    """LangGraph node: topic → search_queries."""
    topic = state["topic"]
    direction = (state.get("direction") or "").strip()
    expertise_level = (state.get("expertise_level") or "intermediate").strip().lower()
    if expertise_level not in ("beginner", "intermediate", "advanced"):
        expertise_level = "intermediate"
    retry_count = state.get("retry_count", 0)
    max_queries = state.get("max_queries") or settings.max_queries
    model_name = state.get("model") or settings.model

    effective_topic = f"{topic} — focus: {direction}" if direction else topic
    logger.info(
        "Generating search queries for topic=%r level=%s (retry=%s)",
        effective_topic,
        expertise_level,
        retry_count,
    )

    # Prefer Jev API for query planning/rewriting; fall back to Groq if unconfigured/unavailable
    jev_queries = get_jev_client().generate_queries(effective_topic, max_queries, retry_count)
    if jev_queries:
        logger.info(f"Jev generated {len(jev_queries)} queries: {jev_queries}")
        return {
            "search_queries": jev_queries,
            "retry_count": retry_count,
            "status": "queries_generated",
        }

    llm = ChatGroq(
        model=model_name,
        api_key=settings.groq_api_key,
        temperature=0.4,
    )

    level_hint = {
        "beginner": "Prioritize introductory surveys, tutorials, overview reviews, and foundational seminal papers.",
        "intermediate": "Balance foundational papers with recent empirical studies and comparisons.",
        "advanced": "Prioritize recent SOTA papers, ablations, benchmarks, scaling studies, and competing approaches.",
    }[expertise_level]

    human_content = f"Research topic: {topic}\nReader level: {expertise_level} — {level_hint}"
    if direction:
        human_content += f"\nPreferred focus / direction: {direction}"
    if retry_count > 0:
        human_content += (
            "\n\nPrevious queries returned too few papers. "
            "Generate BROADER, more general queries this time."
        )

    try:
        response = llm.invoke([
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=human_content),
        ])

        raw = str(response.content).strip()
        # Strip reasoning tags (e.g. <think>...</think>)
        raw = re.sub(r"<[Tt]hink>.*?</[Tt]hink>", "", raw, flags=re.DOTALL).strip()

        # Extract JSON array or markdown codeblock
        if "```" in raw:
            match = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", raw, re.DOTALL)
            if match:
                raw = match.group(1).strip()
            else:
                raw = re.sub(r"```[a-zA-Z]*", "", raw).replace("```", "").strip()

        # Find first [ and last ]
        start = raw.find("[")
        end = raw.rfind("]")
        if start != -1 and end != -1 and end > start:
            raw = raw[start:end + 1]

        queries = json.loads(raw)

        if not isinstance(queries, list) or not queries:
            raise ValueError(f"Expected JSON array, got: {raw[:200]}")

        # Limit to max_queries
        queries = queries[:max_queries]
        logger.info(f"Generated {len(queries)} queries: {queries}")

        return {
            "search_queries": queries,
            "retry_count": retry_count,
            "status": "queries_generated",
        }

    except Exception as e:
        logger.error(f"Query generation failed: {e}")
        # Fallback: use the topic itself as the query
        return {
            "search_queries": [topic],
            "retry_count": retry_count,
            "errors": [f"Query generation error: {e}. Using topic as fallback query."],
            "status": "queries_generated",
        }
