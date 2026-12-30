"""Adapter wrappers exposing existing retrieval fetchers through ScholarlyProvider."""

from __future__ import annotations

import time
from typing import Any, Callable

from llm.core.config import settings
from llm.providers.scholarly.base import ProviderResult, ScholarlyProvider
from llm.providers.scholarly.openalex import OpenAlexProvider


class _FunctionProviderAdapter:
    """Wraps a `(query, max_results) -> (papers, error)` fetcher as a ScholarlyProvider."""

    def __init__(
        self,
        name: str,
        search_fn: Callable[[str, int], tuple[list[dict[str, Any]], str | None]],
    ) -> None:
        self.name = name
        self._search_fn = search_fn

    def search(self, query: str, max_results: int) -> ProviderResult:
        t0 = time.monotonic()
        papers, err = self._search_fn(query, max_results)
        elapsed = int((time.monotonic() - t0) * 1000)
        rate_limited = bool(err and "429" in err)
        if err:
            status = "rate_limited" if rate_limited else "error"
        elif papers:
            status = "ok"
        else:
            status = "empty"
        return ProviderResult(
            provider=self.name,
            papers=papers,
            status=status,
            error=err,
            latency_ms=elapsed,
            rate_limited=rate_limited,
        )

    def fetch_by_id(self, paper_id: str) -> dict[str, Any] | None:
        if not paper_id:
            return None
        res = self.search(paper_id, 1)
        return res.papers[0] if res.papers else None


def build_default_providers(
    arxiv_fn: Callable[[str, int], tuple[list[dict[str, Any]], str | None]],
    s2_fn: Callable[[str, int], tuple[list[dict[str, Any]], str | None]],
    crossref_fn: Callable[[str, int], tuple[list[dict[str, Any]], str | None]],
    include_openalex: bool | None = None,
) -> list[ScholarlyProvider]:
    providers: list[ScholarlyProvider] = [
        _FunctionProviderAdapter("arxiv", arxiv_fn),
        _FunctionProviderAdapter("semantic_scholar", s2_fn),
        _FunctionProviderAdapter("crossref", crossref_fn),
    ]
    use_oa = settings.enable_openalex if include_openalex is None else include_openalex
    if use_oa:
        providers.append(OpenAlexProvider())
    return providers
