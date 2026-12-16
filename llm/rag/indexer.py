"""
RAG Indexer Agent
Runs in parallel with the summarization pipeline.
Chunks papers by section, generates embeddings via HuggingFace Inference API,
and stores them in ChromaDB for follow-up question answering.
"""

import hashlib
import logging
import re
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings
import requests

from llm.core.config import settings
from llm.core.state import ResearchState

logger = logging.getLogger(__name__)

# ── ChromaDB Client ──────────────────────────────────────────────────────────

_chroma_client: chromadb.ClientAPI | None = None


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
    """Delete a run-scoped ChromaDB collection during cascade cleanup."""
    if not settings.chroma_api_key or not collection_name:
        return
    try:
        client = _get_chroma_client()
        client.delete_collection(name=collection_name)
    except Exception as exc:
        logger.warning("Failed to delete Chroma collection %s: %s", collection_name, exc)


# ── HuggingFace Embeddings ───────────────────────────────────────────────────

HF_EMBED_URL = "https://api-inference.huggingface.co/pipeline/feature-extraction/"


def _embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Generate embeddings using the HuggingFace Inference API.
    Uses BAAI/bge-small-en-v1.5 — fast, 384-dim, excellent for semantic search.
    """
    if not texts:
        return []

    model_id = settings.hf_embedding_model
    api_key = settings.hf_api_key

    if not api_key:
        logger.error("HF_API_KEY not set — cannot generate embeddings")
        return []

    url = f"{HF_EMBED_URL}{model_id}"
    headers = {"Authorization": f"Bearer {api_key}"}

    all_embeddings: list[list[float]] = []

    # Batch in groups of 32 to stay within API limits
    batch_size = 32
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]

        try:
            resp = requests.post(
                url,
                headers=headers,
                json={"inputs": batch, "options": {"wait_for_model": True}},
                timeout=60,
            )
            resp.raise_for_status()
            embeddings = resp.json()

            # The API returns list[list[float]] for batch inputs
            for emb in embeddings:
                if isinstance(emb, list) and len(emb) > 0:
                    # Handle nested structure — some models return [[vec]]
                    if isinstance(emb[0], list):
                        # Mean pooling across tokens
                        import numpy as np
                        all_embeddings.append(
                            np.mean(emb, axis=0).tolist()
                        )
                    else:
                        all_embeddings.append(emb)

        except Exception as e:
            logger.error(f"HF embedding API error (batch {i}): {e}")
            # Return zero vectors as fallback so we don't break the pipeline
            all_embeddings.extend([[0.0] * 384] * len(batch))

    return all_embeddings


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


# ── LangGraph Node ────────────────────────────────────────────────────────────


def index_papers_for_rag(state: ResearchState) -> dict:
    """
    LangGraph node: papers_with_text → indexed in ChromaDB.
    Runs in PARALLEL with the summarizer — does not block the main pipeline.
    """
    papers = state.get("papers_with_text", [])
    topic = state.get("topic", "research")
    run_id = state.get("run_id")
    collection_name = state.get("rag_collection") or build_collection_name(topic, run_id=run_id)
    errors: list[str] = []

    missing_keys = []
    if not settings.hf_api_key:
        missing_keys.append("HF_API_KEY")
    if not settings.chroma_api_key:
        missing_keys.append("CHROMA_API_KEY")

    if missing_keys:
        msg = f"RAG indexing skipped: {', '.join(missing_keys)} not set."
        logger.warning(msg)
        return {"rag_indexed": False, "rag_chunk_count": 0, "errors": [msg], "status": "rag_skipped"}

    logger.info(f"RAG indexing {len(papers)} papers for topic: {topic!r}")

    try:
        collection = get_or_create_collection(topic, run_id=run_id, collection_name=collection_name)
        total_chunks = 0

        for paper in papers:
            chunks = _chunk_paper(paper)
            indexed = _index_chunks(collection, chunks)
            total_chunks += indexed

        logger.info(f"RAG indexing complete: {total_chunks} chunks indexed in {collection_name}")

        return {
            "rag_indexed": True,
            "rag_chunk_count": total_chunks,
            "rag_collection": collection_name,
            "status": "rag_indexed",
        }

    except Exception as e:
        msg = f"RAG indexing failed: {e}"
        logger.error(msg)
        return {
            "rag_indexed": False,
            "rag_chunk_count": 0,
            "errors": [msg],
            "status": "rag_error",
        }
