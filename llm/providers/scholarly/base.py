"""Standardized scholarly provider protocol and normalized result types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

ProviderStatus = Literal["ok", "empty", "rate_limited", "error"]


@dataclass
class ProviderResult:
    provider: str
    papers: list[dict[str, Any]] = field(default_factory=list)
    status: ProviderStatus = "ok"
    error: str | None = None
    latency_ms: int = 0
    rate_limited: bool = False

    def to_diagnostics(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "status": self.status,
            "count": len(self.papers),
            "error": self.error,
            "latency_ms": self.latency_ms,
            "rate_limited": self.rate_limited,
        }


class ScholarlyProvider(Protocol):
    name: str

    def search(self, query: str, max_results: int) -> ProviderResult: ...
    def fetch_by_id(self, paper_id: str) -> dict[str, Any] | None: ...
