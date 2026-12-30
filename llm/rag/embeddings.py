"""Shared embedding provider supporting Cloudflare Workers AI and HuggingFace.

Never fabricates zero vectors on error — raises RuntimeError so callers accurately
record rag_status="failed" rather than storing corrupted embeddings.
"""

from __future__ import annotations

import logging
from typing import Any

import requests

from llm.core.config import settings

logger = logging.getLogger(__name__)

HF_EMBED_URL = "https://api-inference.huggingface.co/pipeline/feature-extraction/"


def cloudflare_configured() -> bool:
    return bool(settings.cloudflare_account_id and settings.embedding_api_key)


def hf_configured() -> bool:
    return bool(settings.hf_api_key)


def embeddings_configured() -> bool:
    return cloudflare_configured() or hf_configured()


def missing_embedding_config_reason() -> str:
    return "Neither Cloudflare Workers AI (CLOUDFLARE_ACCOUNT_ID + EMBEDDING_API_KEY) nor HF_API_KEY is configured."


def active_embedding_model() -> str:
    if cloudflare_configured():
        return settings.embedding_model or "@cf/baai/bge-small-en-v1.5"
    return settings.hf_embedding_model


def _embed_cloudflare(texts: list[str]) -> list[list[float]]:
    account_id = settings.cloudflare_account_id
    api_key = settings.embedding_api_key
    model_id = settings.embedding_model or "@cf/baai/bge-small-en-v1.5"
    batch_size = max(1, min(int(settings.embedding_batch_size or 32), 100))
    expected_dim = int(settings.embedding_dimension or 384)

    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model_id}"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    all_embeddings: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        try:
            resp = requests.post(url, headers=headers, json={"text": batch}, timeout=60)
            resp.raise_for_status()
            payload: dict[str, Any] = resp.json()
            if payload.get("success") is False:
                raise RuntimeError(f"Cloudflare API error: {payload.get('errors')}")
            result = payload.get("result") or {}
            vectors = result.get("data") or []
            if len(vectors) != len(batch):
                raise RuntimeError(
                    f"Cloudflare embedding count mismatch: got {len(vectors)} for {len(batch)} texts"
                )
            for vec in vectors:
                if not isinstance(vec, list) or len(vec) != expected_dim:
                    raise RuntimeError(
                        f"Cloudflare embedding dim mismatch: expected {expected_dim}, got {len(vec) if isinstance(vec, list) else type(vec)}"
                    )
                all_embeddings.append([float(x) for x in vec])
        except Exception as exc:
            logger.error("Cloudflare embedding API error (batch %s): %s", i, exc)
            raise RuntimeError(f"Cloudflare embedding API error (batch {i}): {exc}") from exc

    return all_embeddings


def _embed_huggingface(texts: list[str]) -> list[list[float]]:
    model_id = settings.hf_embedding_model
    api_key = settings.hf_api_key
    url = f"{HF_EMBED_URL}{model_id}"
    headers = {"Authorization": f"Bearer {api_key}"}

    all_embeddings: list[list[float]] = []
    batch_size = max(1, min(int(settings.embedding_batch_size or 32), 64))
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
            for emb in embeddings:
                if isinstance(emb, list) and len(emb) > 0:
                    if isinstance(emb[0], list):
                        import numpy as np

                        all_embeddings.append(np.mean(emb, axis=0).tolist())
                    else:
                        all_embeddings.append(emb)
        except Exception as exc:
            logger.error("HF embedding API error (batch %s): %s", i, exc)
            raise RuntimeError(f"HF embedding API error (batch {i}): {exc}") from exc

    if len(all_embeddings) != len(texts):
        raise RuntimeError(
            f"Embedding count mismatch: got {len(all_embeddings)} for {len(texts)} texts"
        )
    return all_embeddings


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Generate embeddings using Cloudflare Workers AI (preferred) or HuggingFace."""
    if not texts:
        return []
    if cloudflare_configured():
        return _embed_cloudflare(texts)
    if hf_configured():
        return _embed_huggingface(texts)
    raise RuntimeError(missing_embedding_config_reason())
