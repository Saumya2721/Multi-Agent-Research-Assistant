"""Optional OpenAlex scholarly provider adapter (enabled via ENABLE_OPENALEX=true)."""

from __future__ import annotations

import logging
import time
from typing import Any

import requests

from llm.cache.cache import cache
from llm.core.config import settings
from llm.providers.scholarly.base import ProviderResult

logger = logging.getLogger(__name__)
_CACHE_VERSION = "v1"


def _reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    positions: dict[int, str] = {}
    for word, idxs in inverted_index.items():
        if not isinstance(idxs, list):
            continue
        for pos in idxs:
            if isinstance(pos, int):
                positions[pos] = word
    if not positions:
        return ""
    return " ".join(positions[k] for k in sorted(positions))


def _normalize_work(item: dict[str, Any]) -> dict[str, Any]:
    authorships = item.get("authorships") or []
    authors = [
        str((a.get("author") or {}).get("display_name") or "").strip()
        for a in authorships
        if (a.get("author") or {}).get("display_name")
    ]
    primary_loc = item.get("primary_location") or {}
    source_obj = primary_loc.get("source") or {}
    oa = item.get("open_access") or {}
    raw_doi = item.get("doi") or ""
    doi = raw_doi.replace("https://doi.org/", "").strip() or None
    work_id = str(item.get("id") or "").split("/")[-1]
    return {
        "paper_id": work_id or (doi or ""),
        "title": str(item.get("title") or "").strip(),
        "authors": authors,
        "year": item.get("publication_year"),
        "abstract": _reconstruct_abstract(item.get("abstract_inverted_index")),
        "venue": str(source_obj.get("display_name") or "").strip(),
        "url": primary_loc.get("landing_page_url") or item.get("id") or "",
        "pdf_url": oa.get("oa_url") or primary_loc.get("pdf_url"),
        "doi": doi,
        "source": "openalex",
        "citation_count": int(item.get("cited_by_count") or 0),
    }


class OpenAlexProvider:
    name = "openalex"

    def search(self, query: str, max_results: int) -> ProviderResult:
        t0 = time.monotonic()
        cached = cache.get("api_responses", "openalex", _CACHE_VERSION, query)
        if cached is not None:
            return ProviderResult(
                provider=self.name,
                papers=cached,
                status="ok" if cached else "empty",
                latency_ms=int((time.monotonic() - t0) * 1000),
            )
        try:
            resp = requests.get(
                "https://api.openalex.org/works",
                params={"search": query, "per-page": min(max(1, max_results), 20)},
                timeout=settings.request_timeout,
            )
            if resp.status_code == 429:
                return ProviderResult(
                    provider=self.name,
                    papers=[],
                    status="rate_limited",
                    error="HTTP 429 rate limited",
                    rate_limited=True,
                    latency_ms=int((time.monotonic() - t0) * 1000),
                )
            resp.raise_for_status()
            data = resp.json()
            papers = [_normalize_work(item) for item in (data.get("results") or []) if item.get("title")]
            cache.set("api_responses", papers, "openalex", _CACHE_VERSION, query)
            return ProviderResult(
                provider=self.name,
                papers=papers,
                status="ok" if papers else "empty",
                latency_ms=int((time.monotonic() - t0) * 1000),
            )
        except Exception as exc:
            logger.warning("OpenAlex fetch failed for %r: %s", query, exc)
            return ProviderResult(
                provider=self.name,
                papers=[],
                status="error",
                error=str(exc),
                latency_ms=int((time.monotonic() - t0) * 1000),
            )

    def fetch_by_id(self, paper_id: str) -> dict[str, Any] | None:
        if not paper_id:
            return None
        try:
            resp = requests.get(
                f"https://api.openalex.org/works/{paper_id}",
                timeout=settings.request_timeout,
            )
            resp.raise_for_status()
            return _normalize_work(resp.json())
        except Exception as exc:
            logger.warning("OpenAlex fetch_by_id failed for %r: %s", paper_id, exc)
            return None
