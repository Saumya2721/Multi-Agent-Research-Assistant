"""
RAG Indexer Agent
Runs in parallel with the summarization pipeline.
Chunks papers by section, generates embeddings (Cloudflare Workers AI or
HuggingFace Inference API), and stores them in Supabase pgvector (preferred)
or ChromaDB Cloud for follow-up question answering.
"""

import hashlib
import logging
import os
import re
from typing import Any

import chromadb

from llm.core.config import settings
from llm.core.state import ResearchState
from llm.rag.embeddings import (
    active_embedding_model,
    embed_texts,
    embeddings_configured,
    missing_embedding_config_reason,
)

logger = logging.getLogger(__name__)

# ── Vector Store Selection (Supabase pgvector preferred; Chroma optional) ────

_chroma_client: chromadb.ClientAPI | None = None
_supabase_client: Any = None


def _supabase_configured() -> bool:
    return bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_ROLE_KEY"))


def active_vector_store() -> str:
    """Return the active RAG backend: 'pgvector', 'chroma', or 'none'."""
    mode = (settings.vector_store or "auto").strip().lower()
    if mode == "pgvector":
        return "pgvector" if _supabase_configured() else "none"
    if mode == "chroma":
        return "chroma" if settings.chroma_api_key else "none"
    if _supabase_configured():
        return "pgvector"
    if settings.chroma_api_key:
        return "chroma"
    return "none"


def _get_supabase_client() -> Any:
    global _supabase_client
    if _supabase_client is None:
        from supabase import create_client

        _supabase_client = create_client(
            os.getenv("SUPABASE_URL", ""),
            os.getenv("SUPABASE_SERVICE_ROLE_KEY", ""),
        )
    return _supabase_client


def _get_chroma_client() -> chromadb.ClientAPI:
    """Get or create the ChromaDB Cloud client."""
    global _chroma_client
    if _chroma_client is None:
        if not settings.chroma_api_key:
            raise ValueError(
                "CHROMA_API_KEY is not set. Please set CHROMA_API_KEY in your .env file to use Chroma Cloud."
            )
        _chroma_client = chromadb.CloudClient(
            api_key=settings.chroma_api_key,
            tenant=settings.chroma_tenant or None,
            database=settings.chroma_database or "default_database",
        )
    return _chroma_client


def build_collection_name(topic: str, run_id: str | None = None) -> str:
    """Build a run-scoped ChromaDB collection name (or topic-derived for legacy CLI)."""
    if run_id:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", run_id.strip())[:55]
        return f"run_{safe_id}"
    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", topic.lower().strip()).strip("_")[:50]
    return f"research_{safe_name}"


def get_or_create_collection(topic: str, run_id: str | None = None, collection_name: str | None = None) -> chromadb.Collection:
    """Get or create a ChromaDB collection scoped by run_id (preferred) or topic."""
    name = collection_name or build_collection_name(topic, run_id=run_id)
    client = _get_chroma_client()
    return client.get_or_create_collection(
        name=name,
        metadata={
            "topic": topic,
            "run_id": run_id or "",
            "embedding_model": settings.hf_embedding_model,
            "hnsw:space": "cosine",
        },
    )


def delete_collection(collection_name: str) -> None:
    """Delete a run-scoped RAG collection/namespace during cascade cleanup."""
    if not collection_name:
        return
    store = active_vector_store()
    if store == "pgvector":
        try:
            _get_supabase_client().table("rag_chunks").delete().eq(
                "collection_name", collection_name
            ).execute()
        except Exception as exc:
            logger.warning("Failed to delete pgvector chunks for %s: %s", collection_name, exc)
        return
    if not settings.chroma_api_key:
        return
    try:
        client = _get_chroma_client()
        client.delete_collection(name=collection_name)
    except Exception as exc:
        logger.warning("Failed to delete Chroma collection %s: %s", collection_name, exc)


# ── Embeddings (Cloudflare Workers AI preferred; HuggingFace fallback) ───────


def _embed_texts(texts: list[str]) -> list[list[float]]:
    """Generate embeddings using the configured embedding provider."""
    return embed_texts(texts)


# ── Section-Aware Chunking ───────────────────────────────────────────────────

# Why section-aware? Academic papers have natural semantic boundaries (Abstract,
# Methods, Results, etc.). Chunking by section preserves context better than
# fixed-size or sentence-level splitting. Within long sections, we use a sliding
# window with overlap to stay within embedding model token limits.

CHUNK_SIZE = 500       # chars (~125 tokens) — keeps chunks focused
CHUNK_OVERLAP = 75     # chars overlap between windows within a section
MIN_CHUNK_SIZE = 50    # skip tiny fragments


def _chunk_text(text: str, section_name: str = "Unknown") -> list[dict]:
    """
    Chunk a text block with sliding window.
    Returns list of {text, section, chunk_index}.
    """
    if not text or len(text.strip()) < MIN_CHUNK_SIZE:
        return []

    text = text.strip()
    chunks: list[dict] = []

    if len(text) <= CHUNK_SIZE:
        # Short enough to be a single chunk
        chunks.append({
            "text": text,
            "section": section_name,
            "chunk_index": 0,
        })
    else:
        # Sliding window with overlap
        start = 0
        idx = 0
        while start < len(text):
            end = start + CHUNK_SIZE

            # Try to break at a sentence boundary
            if end < len(text):
                # Look for the last period/newline in the window
                boundary = text.rfind(". ", start + CHUNK_SIZE // 2, end)
                if boundary == -1:
                    boundary = text.rfind("\n", start + CHUNK_SIZE // 2, end)
                if boundary != -1:
                    end = boundary + 1

            chunk_text = text[start:end].strip()
            if len(chunk_text) >= MIN_CHUNK_SIZE:
                chunks.append({
                    "text": chunk_text,
                    "section": section_name,
                    "chunk_index": idx,
                })
                idx += 1

            start = end - CHUNK_OVERLAP
            if start >= len(text):
                break

    return chunks


def _chunk_paper(paper: dict) -> list[dict]:
    """
    Chunk a paper using section-aware strategy.
    Primary: split by detected sections.
    Fallback: if no sections, chunk the full text directly.
    """
    paper_id = paper.get("paper_id", "unknown")
    title = paper.get("title", "Untitled")
    sections = paper.get("sections") or {}
    abstract = paper.get("abstract", "")

    all_chunks: list[dict] = []

    if sections and len(sections) > 1:
        # Section-aware chunking
        for section_name, section_text in sections.items():
            if section_name.lower() in ("references", "bibliography"):
                continue  # Skip references section
            chunks = _chunk_text(section_text, section_name)
            for chunk in chunks:
                chunk["paper_id"] = paper_id
                chunk["title"] = title
                all_chunks.append(chunk)
    else:
        # Fallback: chunk the full text or abstract
        full_text = paper.get("full_text", abstract)
        chunks = _chunk_text(full_text, "Full Text")
        for chunk in chunks:
            chunk["paper_id"] = paper_id
            chunk["title"] = title
            all_chunks.append(chunk)

    # Always include abstract as its own chunk if not already captured
    if abstract and not any(c.get("section") == "Abstract" for c in all_chunks):
        all_chunks.insert(0, {
            "text": abstract,
            "section": "Abstract",
            "chunk_index": 0,
            "paper_id": paper_id,
            "title": title,
        })

    logger.info(f"Chunked '{title[:50]}' into {len(all_chunks)} chunks")
    return all_chunks


# ── Indexing ─────────────────────────────────────────────────────────────────


def _index_chunks(collection: chromadb.Collection, chunks: list[dict]) -> int:
    """Embed and store chunks in ChromaDB. Returns count of chunks indexed."""
    if not chunks:
        return 0

    texts = [c["text"] for c in chunks]
    embeddings = _embed_texts(texts)

    if not embeddings or len(embeddings) != len(texts):
        logger.error(f"Embedding count mismatch: {len(embeddings)} vs {len(texts)} texts")
        return 0

    # Prepare IDs and metadata
    ids: list[str] = []
    metadatas: list[dict] = []
    documents: list[str] = []

    for i, chunk in enumerate(chunks):
        # Deterministic ID to avoid duplicates on re-index
        chunk_id = hashlib.md5(
            f"{chunk['paper_id']}_{chunk['section']}_{chunk['chunk_index']}".encode()
        ).hexdigest()

        ids.append(chunk_id)
        metadatas.append({
            "paper_id": chunk["paper_id"],
            "title": chunk["title"],
            "section": chunk["section"],
            "chunk_index": chunk["chunk_index"],
        })
        documents.append(chunk["text"])

    # Upsert in batches (ChromaDB limit)
    batch_size = 100
    total = 0
    for i in range(0, len(ids), batch_size):
        end = i + batch_size
        collection.upsert(
            ids=ids[i:end],
            embeddings=embeddings[i:end],
            metadatas=metadatas[i:end],
            documents=documents[i:end],
        )
        total += len(ids[i:end])

    return total


def _index_chunks_pgvector(
    collection_name: str,
    chunks: list[dict],
    run_id: str,
    user_id: str | None = None,
) -> int:
    """Embed and upsert chunks into Supabase pgvector `public.rag_chunks`."""
    if not chunks:
        return 0

    texts = [c["text"] for c in chunks]
    embeddings = _embed_texts(texts)
    if not embeddings or len(embeddings) != len(texts):
        raise RuntimeError(f"Embedding count mismatch: {len(embeddings)} vs {len(texts)} texts")

    rows: list[dict] = []
    for chunk, vec in zip(chunks, embeddings):
        chunk_key = hashlib.md5(
            f"{chunk['paper_id']}_{chunk['section']}_{chunk['chunk_index']}".encode()
        ).hexdigest()
        row: dict[str, Any] = {
            "run_id": run_id,
            "collection_name": collection_name,
            "chunk_key": chunk_key,
            "paper_id": str(chunk["paper_id"]),
            "title": chunk["title"],
            "section": chunk["section"],
            "chunk_index": int(chunk["chunk_index"]),
            "content": chunk["text"],
            "embedding": vec,
        }
        if user_id:
            row["user_id"] = user_id
        rows.append(row)

    client = _get_supabase_client()
    batch_size = 50
    total = 0
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        client.table("rag_chunks").upsert(
            batch, on_conflict="collection_name,chunk_key"
        ).execute()
        total += len(batch)
    return total


# ── LangGraph Node ────────────────────────────────────────────────────────────


def index_papers_for_rag(state: ResearchState) -> dict:
    """
    LangGraph node: papers_with_text → indexed in Supabase pgvector (or ChromaDB).
    Runs in PARALLEL with the summarizer — does not block the main pipeline.
    """
    papers = state.get("papers_with_text", [])
    topic = state.get("topic", "research")
    run_id = state.get("run_id")
    user_id = state.get("user_id")
    collection_name = state.get("rag_collection") or build_collection_name(topic, run_id=run_id)

    store = active_vector_store()
    missing_reasons: list[str] = []
    if not embeddings_configured():
        missing_reasons.append(missing_embedding_config_reason())
    if store == "none":
        missing_reasons.append("No vector store configured (Supabase pgvector or CHROMA_API_KEY).")
    elif store == "pgvector" and not run_id:
        missing_reasons.append("pgvector indexing requires run_id.")

    if missing_reasons:
        msg = f"RAG indexing skipped: {' '.join(missing_reasons)}"
        logger.warning(msg)
        return {
            "rag_indexed": False,
            "rag_status": "skipped",
            "rag_skip_reason": msg,
            "rag_chunk_count": 0,
            "branch_statuses": {"rag_indexing": "skipped"},
            "errors": [msg],
            "status": "rag_skipped",
        }

    if not papers:
        msg = "RAG indexing skipped: no papers available to index."
        logger.info(msg)
        return {
            "rag_indexed": False,
            "rag_status": "skipped",
            "rag_skip_reason": msg,
            "rag_chunk_count": 0,
            "branch_statuses": {"rag_indexing": "not_applicable"},
            "status": "rag_skipped",
        }

    logger.info(
        "RAG indexing %s papers using store=%s model=%s for topic=%r",
        len(papers),
        store,
        active_embedding_model(),
        topic,
    )

    try:
        total_chunks = 0
        if store == "pgvector":
            for paper in papers:
                chunks = _chunk_paper(paper)
                total_chunks += _index_chunks_pgvector(
                    collection_name, chunks, run_id=str(run_id), user_id=user_id
                )
        else:
            collection = get_or_create_collection(topic, run_id=run_id, collection_name=collection_name)
            for paper in papers:
                chunks = _chunk_paper(paper)
                total_chunks += _index_chunks(collection, chunks)

        if total_chunks == 0:
            msg = "RAG indexing failed: 0 chunks were embedded and stored."
            logger.error(msg)
            return {
                "rag_indexed": False,
                "rag_status": "failed",
                "rag_skip_reason": None,
                "rag_chunk_count": 0,
                "rag_collection": collection_name,
                "branch_statuses": {"rag_indexing": "failed"},
                "errors": [msg],
                "status": "rag_error",
            }

        logger.info("RAG indexing complete: %s chunks in %s (%s)", total_chunks, collection_name, store)

        return {
            "rag_indexed": True,
            "rag_status": "indexed",
            "rag_skip_reason": None,
            "rag_chunk_count": total_chunks,
            "rag_collection": collection_name,
            "branch_statuses": {"rag_indexing": "completed"},
            "status": "rag_indexed",
        }

    except Exception as e:
        msg = f"RAG indexing failed: {e}"
        logger.error(msg)
        return {
            "rag_indexed": False,
            "rag_status": "failed",
            "rag_skip_reason": None,
            "rag_chunk_count": 0,
            "rag_collection": collection_name,
            "branch_statuses": {"rag_indexing": "failed"},
            "errors": [msg],
            "status": "rag_error",
        }
