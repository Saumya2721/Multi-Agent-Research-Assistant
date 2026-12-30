"""User-scoped semantic findings retrieval (Supabase pgvector with keyword fallback)."""

from __future__ import annotations

import logging
import re
from typing import Any

from llm.rag.embeddings import embed_texts, embeddings_configured
from llm.rag.indexer import _get_supabase_client, active_vector_store

logger = logging.getLogger(__name__)
_WORD_RE = re.compile(r"[a-z0-9]+")


def index_finding_embedding(user_id: str, finding_id: str, statement: str) -> bool:
    """Upsert a user-scoped 384-dim embedding for a durable finding into pgvector.

    Returns True when stored in pgvector, False when skipped/unavailable.
    """
    if not user_id or not finding_id or not statement.strip():
        return False
    if active_vector_store() != "pgvector" or not embeddings_configured():
        return False
    try:
        vectors = embed_texts([statement.strip()[:1500]])
        if not vectors:
            return False
        client = _get_supabase_client()
        client.table("finding_embeddings").upsert(
            {
                "finding_id": finding_id,
                "user_id": user_id,
                "content": statement.strip()[:1500],
                "embedding": vectors[0],
            },
            on_conflict="finding_id",
        ).execute()
        return True
    except Exception as exc:
        logger.warning("Failed to index finding embedding id=%s: %s", finding_id, exc)
        return False


def semantic_search_finding_ids(
    user_id: str,
    query: str,
    top_k: int = 10,
) -> list[dict[str, Any]]:
    """Query pgvector for matching finding IDs scoped strictly to `user_id`."""
    if not user_id or not query.strip():
        return []
    if active_vector_store() != "pgvector" or not embeddings_configured():
        return []
    try:
        vectors = embed_texts([query.strip()])
        if not vectors:
            return []
        resp = _get_supabase_client().rpc(
            "match_user_findings",
            {
                "p_user_id": user_id,
                "p_query_embedding": vectors[0],
                "p_match_count": max(1, min(top_k, 50)),
            },
        ).execute()
        return [
            {"finding_id": row["finding_id"], "similarity": round(float(row.get("similarity", 0.0)), 4)}
            for row in (resp.data or [])
            if row.get("finding_id")
        ]
    except Exception as exc:
        logger.warning("Semantic findings search failed for user=%s: %s", user_id, exc)
        return []


def keyword_rank_findings(
    findings: list[dict[str, Any]],
    query: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Deterministic keyword-overlap fallback when pgvector is unavailable or in tests."""
    q_tokens = set(_WORD_RE.findall((query or "").lower()))
    if not q_tokens:
        return findings[:limit]
    scored: list[tuple[float, dict[str, Any]]] = []
    for f in findings:
        if f.get("status") == "revoked":
            continue
        text = f"{f.get('statement', '')} {(f.get('provenance') or {}).get('paper_title', '')}".lower()
        doc_tokens = set(_WORD_RE.findall(text))
        overlap = len(q_tokens & doc_tokens)
        if overlap > 0:
            score = overlap / len(q_tokens)
            scored.append((round(score, 4), {**f, "similarity": round(score, 4)}))
    scored.sort(key=lambda t: (t[0], float(t[1].get("confidence", 0.0))), reverse=True)
    return [item[1] for item in scored[:limit]]
