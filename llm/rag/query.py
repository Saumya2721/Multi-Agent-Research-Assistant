"""
RAG Query Agent
Handles follow-up questions by retrieving relevant chunks from ChromaDB
and generating grounded answers via Groq LLM.
"""

import logging

from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage, HumanMessage

from llm.core.config import settings
from llm.memory import MemoryContextAssembler, TokenBudget
from llm.providers.jev import get_jev_client
from llm.rag.embeddings import embeddings_configured, missing_embedding_config_reason
from llm.rag.indexer import (
    _embed_texts,
    _get_supabase_client,
    active_vector_store,
    build_collection_name,
    get_or_create_collection,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a research assistant answering follow-up questions about academic papers.
You are given relevant excerpts retrieved from the papers. Base your answer ONLY on these excerpts.

Rules:
1. Answer the question using ONLY information from the provided excerpts.
2. Cite the paper title and section for each claim you make.
3. If the excerpts don't contain enough information to answer, say so clearly.
4. Be concise but thorough — aim for 2-5 sentences.
5. Use academic language appropriate for the topic.

Format your answer as:
- A direct answer to the question
- Citations in the format [Paper Title, Section Name]
"""


def query_papers(
    topic: str,
    question: str,
    top_k: int = 5,
    run_id: str | None = None,
    collection_name: str | None = None,
    model: str | None = None,
    chat_history: list[dict] | None = None,
    existing_summary: str = "",
    long_term_memories: list[str] | None = None,
    thread_id: str | None = None,
    budget: TokenBudget | None = None,
    expertise_level: str = "intermediate",
) -> dict:
    """
    Query the RAG index for a follow-up question.
    
    Returns:
        {
            "answer": str,
            "sources": [{"title", "section", "text", "score"}],
            "error": str | None,
        }
    """
    store = active_vector_store()
    missing_reasons: list[str] = []
    if not embeddings_configured():
        missing_reasons.append(missing_embedding_config_reason())
    if store == "none":
        missing_reasons.append("No vector store configured (Supabase pgvector or CHROMA_API_KEY).")

    if missing_reasons:
        err = " ".join(missing_reasons)
        return {
            "answer": f"RAG is not available — {err}",
            "sources": [],
            "error": err,
        }

    try:
        routing = get_jev_client().route_followup_intent(question, topic)
        if routing.get("intent") == "out_of_scope":
            return {
                "answer": "This question appears outside the scope of the indexed research papers. Please ask a question grounded in the retrieved papers.",
                "sources": [],
                "error": None,
            }
        retrieval_query = routing.get("rewritten_query") or question

        # Embed the (optionally rewritten) question
        query_embedding = _embed_texts([retrieval_query])
        if not query_embedding:
            return {
                "answer": "Failed to generate embedding for the question.",
                "sources": [],
                "error": "Embedding failed",
            }

        sources = []
        context_parts = []
        target_collection = collection_name or build_collection_name(topic, run_id=run_id)

        if store == "pgvector":
            rpc_resp = _get_supabase_client().rpc(
                "match_rag_chunks",
                {
                    "p_collection_name": target_collection,
                    "p_query_embedding": query_embedding[0],
                    "p_match_count": top_k,
                },
            ).execute()
            rows = rpc_resp.data or []
            if not rows:
                return {
                    "answer": "No papers have been indexed for this run yet.",
                    "sources": [],
                    "error": None,
                }
            for row in rows:
                source = {
                    "title": row.get("title", "Unknown"),
                    "section": row.get("section", "Unknown"),
                    "text": row.get("content", ""),
                    "score": round(float(row.get("similarity", 0.0)), 3),
                }
                sources.append(source)
                context_parts.append(
                    f"[From: {source['title']} — {source['section']}]\n{source['text']}"
                )
        else:
            collection = get_or_create_collection(topic, run_id=run_id, collection_name=target_collection)
            if collection.count() == 0:
                return {
                    "answer": "No papers have been indexed for this run yet.",
                    "sources": [],
                    "error": None,
                }
            results = collection.query(
                query_embeddings=query_embedding,
                n_results=min(top_k, collection.count()),
                include=["documents", "metadatas", "distances"],
            )
            documents = results.get("documents", [[]])[0]
            metadatas = results.get("metadatas", [[]])[0]
            distances = results.get("distances", [[]])[0]
            for doc, meta, dist in zip(documents, metadatas, distances):
                similarity = 1 - dist  # cosine distance → similarity
                source = {
                    "title": meta.get("title", "Unknown"),
                    "section": meta.get("section", "Unknown"),
                    "text": doc,
                    "score": round(similarity, 3),
                }
                sources.append(source)
                context_parts.append(
                    f"[From: {source['title']} — {source['section']}]\n{doc}"
                )

        # Assemble token-budgeted multi-turn context (memories + summary + recent history + RAG excerpts)
        raw_rag_context = "\n\n---\n\n".join(context_parts)
        selected_model = model or settings.model
        assembler = MemoryContextAssembler(budget=budget)
        mem_ctx = assembler.assemble(
            thread_id=thread_id or run_id or "default",
            raw_messages=chat_history or [],
            rag_context=raw_rag_context,
            existing_summary=existing_summary,
            long_term_memories=long_term_memories,
            model=selected_model,
        )
        conversation_block = assembler.format_prompt_sections(mem_ctx)
        safe_context = mem_ctx.rag_context

        llm = ChatGroq(
            model=selected_model,
            api_key=settings.groq_api_key,
            temperature=0.3,
        )

        level_hint = {
            "beginner": "Explain simply in plain language for a beginner and briefly define jargon.",
            "advanced": "Respond with technical rigor, focusing on assumptions, trade-offs, and quantitative details.",
        }.get((expertise_level or "intermediate").strip().lower(), "")
        sys_prompt = f"{SYSTEM_PROMPT}\n\n{level_hint}".strip() if level_hint else SYSTEM_PROMPT

        max_context_length = len(safe_context) or 6000
        max_retries = 3
        response = None
        for attempt in range(max_retries):
            try:
                user_sections = []
                if conversation_block:
                    user_sections.append(conversation_block)
                user_sections.append(f"Context from retrieved paper excerpts:\n\n{safe_context}")
                user_sections.append(f"Question: {question}")
                response = llm.invoke([
                    SystemMessage(content=sys_prompt),
                    HumanMessage(content="\n\n---\n\n".join(user_sections)),
                ])
                break
            except Exception as e:
                err_str = str(e)
                if "413" in err_str or "too large" in err_str.lower():
                    logger.warning(f"413 Request Entity Too Large (attempt {attempt+1}). Truncating context further.")
                    max_context_length = max(500, max_context_length // 2)
                    safe_context = safe_context[:max_context_length]
                elif "429" in err_str and attempt < max_retries - 1:
                    logger.warning(f"Rate limited (429). Retrying in {2 ** attempt + 1}s...")
                    import time
                    time.sleep(2 ** attempt + 1)
                else:
                    if attempt == max_retries - 1:
                        raise e

        answer = response.content.strip()
        logger.info(
            "RAG query answered: %s... (%s sources, %s tokens)",
            question[:60],
            len(sources),
            mem_ctx.total_tokens,
        )

        return {
            "answer": answer,
            "sources": sources,
            "error": None,
            "memory_meta": {
                "total_tokens": mem_ctx.total_tokens,
                "budget_remaining": mem_ctx.budget_remaining,
                "max_total_tokens": assembler.budget.max_total_tokens,
                "is_truncated": mem_ctx.is_truncated,
                "has_summary": bool(mem_ctx.summary),
                "summary": mem_ctx.summary,
                "summary_updated": mem_ctx.summary_updated,
                "summary_through_message_id": mem_ctx.summary_through_message_id,
                "memories_used": len(mem_ctx.memories),
            },
        }

    except Exception as e:
        logger.error(f"RAG query failed: {e}")
        return {
            "answer": f"An error occurred while searching the papers: {e}",
            "sources": [],
            "error": str(e),
        }
