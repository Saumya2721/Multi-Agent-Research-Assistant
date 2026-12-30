"""Lightweight structured telemetry collector for research runs.

Records node timings, branch outcomes, source coverage counts, and claim
verification stats without logging secrets or full paper text.
"""

from __future__ import annotations

import time
from typing import Any


class RunTelemetry:
    """Per-run trace collector attached to a single worker attempt."""

    def __init__(self, run_id: str, workflow_version: str = "v2.0") -> None:
        self.run_id = run_id
        self.workflow_version = workflow_version
        self._started_at = time.monotonic()
        self._last_tick = self._started_at
        self.node_timings_ms: dict[str, int] = {}

    def record_node(self, node_name: str, now: float | None = None) -> None:
        current = time.monotonic() if now is None else now
        elapsed_ms = max(0, int((current - self._last_tick) * 1000))
        self.node_timings_ms[node_name] = self.node_timings_ms.get(node_name, 0) + elapsed_ms
        self._last_tick = current

    def build_summary(self, final_state: dict[str, Any]) -> dict[str, Any]:
        papers = final_state.get("papers_completed") or final_state.get("papers") or []
        coverage_counts = {"full_text": 0, "partial_full_text": 0, "abstract_only": 0}
        for p in papers:
            st = (p.get("source_coverage") or {}).get("status") or (
                "abstract_only" if p.get("abstract_only", True) else "full_text"
            )
            coverage_counts[st] = coverage_counts.get(st, 0) + 1

        total_ms = max(0, int((time.monotonic() - self._started_at) * 1000))
        return {
            "run_id": self.run_id,
            "workflow_version": self.workflow_version,
            "total_duration_ms": total_ms,
            "node_timings_ms": dict(self.node_timings_ms),
            "paper_count": len(papers),
            "coverage_counts": coverage_counts,
            "retrieval_diagnostics": final_state.get("retrieval_diagnostics") or {},
            "claim_verification_summary": final_state.get("claim_verification_summary") or {},
            "branch_statuses": final_state.get("branch_statuses") or {},
            "retry_count": int(final_state.get("retry_count", 0) or 0),
            "error_count": len(final_state.get("errors") or []),
        }
