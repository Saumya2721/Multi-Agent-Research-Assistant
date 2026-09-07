"""
RAG Query Agent
Handles follow-up questions by retrieving relevant chunks from ChromaDB
and generating grounded answers via Groq LLM.
"""

import logging

from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage, HumanMessage

from backend.config import settings
from backend.rag.indexer import get_or_create_collection, _embed_texts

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


def query_papers(topic: str, question: str, top_k: int = 5) -> dict:
    """
    Query the RAG index for a follow-up question.
    
    Returns:
        {
            "answer": str,
            "sources": [{"title", "section", "text", "score"}],
            "error": str | None,
        }
    """
    missing_keys = []
    if not settings.hf_api_key:
        missing_keys.append("HF_API_KEY")
    if not settings.chroma_api_key:
        missing_keys.append("CHROMA_API_KEY")

    if missing_keys:
        return {
            "answer": f"RAG is not available — {', '.join(missing_keys)} not set.",
            "sources": [],
            "error": f"{', '.join(missing_keys)} not set",
        }

    try:
        collection = get_or_create_collection(topic)

        # Check if collection has any documents
        if collection.count() == 0:
            return {
                "answer": "No papers have been indexed for this topic yet. Please run a search first.",
                "sources": [],
                "error": None,
            }

        # Embed the question
        query_embedding = _embed_texts([question])
        if not query_embedding:
            return {
                "answer": "Failed to generate embedding for the question.",
                "sources": [],
                "error": "Embedding failed",
            }

        # Query ChromaDB
        results = collection.query(
            query_embeddings=query_embedding,
            n_results=min(top_k, collection.count()),
            include=["documents", "metadatas", "distances"],
        )

        # Extract sources
        sources = []
        context_parts = []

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

        # Generate answer using Groq LLM
        context = "\n\n---\n\n".join(context_parts)

        llm = ChatGroq(
            model=settings.model,
            api_key=settings.groq_api_key,
            temperature=0.3,
        )

        # Truncate context to a safe maximum to prevent 413 Request Entity Too Large
        max_context_length = 6000
        safe_context = context[:max_context_length]

        max_retries = 3
        response = None
        for attempt in range(max_retries):
            try:
                response = llm.invoke([
                    SystemMessage(content=SYSTEM_PROMPT),
                    HumanMessage(content=f"""Context from retrieved paper excerpts:

{safe_context}

---

Question: {question}
"""),
                ])
                break
            except Exception as e:
                err_str = str(e)
                if "413" in err_str or "too large" in err_str.lower():
                    logger.warning(f"413 Request Entity Too Large (attempt {attempt+1}). Truncating context further.")
                    max_context_length //= 2
                    safe_context = context[:max_context_length]
                elif "429" in err_str and attempt < max_retries - 1:
                    logger.warning(f"Rate limited (429). Retrying in {2 ** attempt + 1}s...")
                    import time
                    time.sleep(2 ** attempt + 1)
                else:
                    if attempt == max_retries - 1:
                        raise e

        answer = response.content.strip()
        logger.info(f"RAG query answered: {question[:60]}... ({len(sources)} sources)")

        return {
            "answer": answer,
            "sources": sources,
            "error": None,
        }

    except Exception as e:
        logger.error(f"RAG query failed: {e}")
        return {
            "answer": f"An error occurred while searching the papers: {e}",
            "sources": [],
            "error": str(e),
        }
