"""Persistence layer for research runs, attempts, sources, reports, chat, and outbox."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from uuid import uuid4

from backend.core.config import backend_config


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None = None) -> str:
    return (dt or _utcnow()).isoformat()


class ResearchStore(Protocol):
    def ping(self) -> bool: ...
    def count_recent_runs(self, user_id: str, since_iso: str) -> int: ...
    def create_run_with_outbox(
        self,
        user_id: str,
        topic: str,
        options: dict[str, Any],
        idempotency_key: str | None,
    ) -> tuple[dict[str, Any], bool]: ...
    def mark_outbox_dispatched(self, run_id: str) -> None: ...
    def list_runs(self, user_id: str, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]: ...
    def get_run(self, run_id: str, user_id: str | None = None) -> dict[str, Any] | None: ...
    def retry_run(self, run_id: str, user_id: str) -> dict[str, Any] | None: ...
    def delete_run(self, run_id: str, user_id: str) -> dict[str, Any] | None: ...
    def get_report(self, run_id: str, user_id: str) -> dict[str, Any] | None: ...
    def list_messages(self, run_id: str, user_id: str) -> list[dict[str, Any]]: ...
    def add_message(
        self,
        run_id: str,
        user_id: str,
        role: str,
        content: str,
        sources: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]: ...

    # Worker methods
    def claim_attempt(self, run_id: str, worker_id: str, lease_seconds: int) -> dict[str, Any] | None: ...
    def heartbeat_attempt(self, attempt_id: str, lease_seconds: int) -> None: ...
    def update_run_stage(self, run_id: str, attempt_id: str, stage: str) -> bool: ...
    def save_run_results(
        self,
        run_id: str,
        attempt_id: str,
        papers: list[dict[str, Any]],
        synthesis: str,
        formatted_markdown: str,
        errors: list[str],
        rag_status: str,
        rag_collection: str | None,
        rag_chunk_count: int,
        embedding_model: str,
    ) -> bool: ...
    def fail_attempt(self, run_id: str, attempt_id: str, error_message: str) -> None: ...


class InMemoryStore:
    """Thread-safe in-memory store for unit tests and local dev without Supabase."""

    def __init__(self) -> None:
        self.runs: dict[str, dict[str, Any]] = {}
        self.attempts: dict[str, dict[str, Any]] = {}
        self.sources: dict[str, list[dict[str, Any]]] = {}
        self.reports: dict[str, dict[str, Any]] = {}
        self.messages: dict[str, list[dict[str, Any]]] = {}
        self.outbox: list[dict[str, Any]] = []

    def ping(self) -> bool:
        return True

    def count_recent_runs(self, user_id: str, since_iso: str) -> int:
        return sum(
            1
            for r in self.runs.values()
            if r["user_id"] == user_id and r["created_at"] >= since_iso
        )

    def create_run_with_outbox(
        self,
        user_id: str,
        topic: str,
        options: dict[str, Any],
        idempotency_key: str | None,
    ) -> tuple[dict[str, Any], bool]:
        if idempotency_key:
            for r in self.runs.values():
                if r["user_id"] == user_id and r.get("idempotency_key") == idempotency_key:
                    return r, False

        run_id = str(uuid4())
        now = _iso()
        run = {
            "id": run_id,
            "user_id": user_id,
            "topic": topic,
            "options": options,
            "idempotency_key": idempotency_key,
            "status": "queued",
            "stage": "queued",
            "attempt_count": 0,
            "active_attempt_id": None,
            "rag_status": "pending",
            "rag_collection": f"run_{run_id}",
            "rag_chunk_count": 0,
            "embedding_model": None,
            "error_message": None,
            "created_at": now,
            "updated_at": now,
            "completed_at": None,
        }
        self.runs[run_id] = run
        self.outbox.append(
            {
                "id": str(uuid4()),
                "run_id": run_id,
                "event_type": "run.queued",
                "payload": {"run_id": run_id},
                "dispatched_at": None,
            }
        )
        return run, True

    def mark_outbox_dispatched(self, run_id: str) -> None:
        for item in self.outbox:
            if item["run_id"] == run_id and item["dispatched_at"] is None:
                item["dispatched_at"] = _iso()

    def list_runs(self, user_id: str, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        user_runs = [r for r in self.runs.values() if r["user_id"] == user_id]
        user_runs.sort(key=lambda r: r["created_at"], reverse=True)
        return user_runs[offset : offset + limit]

    def get_run(self, run_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        run = self.runs.get(run_id)
        if not run:
            return None
        if user_id is not None and run["user_id"] != user_id:
            return None
        return run

    def retry_run(self, run_id: str, user_id: str) -> dict[str, Any] | None:
        run = self.get_run(run_id, user_id)
        if not run:
            return None
        run["status"] = "queued"
        run["stage"] = "queued"
        run["error_message"] = None
        run["updated_at"] = _iso()
        return run

    def delete_run(self, run_id: str, user_id: str) -> dict[str, Any] | None:
        run = self.get_run(run_id, user_id)
        if not run:
            return None
        self.runs.pop(run_id, None)
        self.sources.pop(run_id, None)
        self.reports.pop(run_id, None)
        self.messages.pop(run_id, None)
        return run

    def get_report(self, run_id: str, user_id: str) -> dict[str, Any] | None:
        run = self.get_run(run_id, user_id)
        if not run:
            return None
        report = self.reports.get(run_id, {})
        return {
            "run_id": run_id,
            "topic": run["topic"],
            "status": run["status"],
            "rag_status": run["rag_status"],
            "rag_chunk_count": run["rag_chunk_count"],
            "synthesis": report.get("synthesis", ""),
            "formatted_markdown": report.get("formatted_markdown", ""),
            "papers": self.sources.get(run_id, []),
            "errors": report.get("errors", []),
        }

    def list_messages(self, run_id: str, user_id: str) -> list[dict[str, Any]]:
        if not self.get_run(run_id, user_id):
            return []
        return list(self.messages.get(run_id, []))

    def add_message(
        self,
        run_id: str,
        user_id: str,
        role: str,
        content: str,
        sources: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        msg = {
            "id": str(uuid4()),
            "run_id": run_id,
            "user_id": user_id,
            "role": role,
            "content": content,
            "sources": sources or [],
            "created_at": _iso(),
        }
        self.messages.setdefault(run_id, []).append(msg)
        return msg

    def claim_attempt(self, run_id: str, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
        run = self.runs.get(run_id)
        if not run or run["status"] == "succeeded":
            return None
        attempt_id = str(uuid4())
        attempt_num = run["attempt_count"] + 1
        now = _utcnow()
        attempt = {
            "id": attempt_id,
            "run_id": run_id,
            "attempt_number": attempt_num,
            "worker_id": worker_id,
            "status": "running",
            "lease_expires_at": (now + timedelta(seconds=lease_seconds)).isoformat(),
            "heartbeat_at": now.isoformat(),
        }
        self.attempts[attempt_id] = attempt
        run["status"] = "running"
        run["stage"] = "starting"
        run["attempt_count"] = attempt_num
        run["active_attempt_id"] = attempt_id
        run["updated_at"] = now.isoformat()
        return attempt

    def heartbeat_attempt(self, attempt_id: str, lease_seconds: int) -> None:
        attempt = self.attempts.get(attempt_id)
        if attempt and attempt["status"] == "running":
            now = _utcnow()
            attempt["heartbeat_at"] = now.isoformat()
            attempt["lease_expires_at"] = (now + timedelta(seconds=lease_seconds)).isoformat()

    def update_run_stage(self, run_id: str, attempt_id: str, stage: str) -> bool:
        run = self.runs.get(run_id)
        if not run or run.get("active_attempt_id") != attempt_id:
            return False
        run["stage"] = stage
        run["updated_at"] = _iso()
        return True

    def save_run_results(
        self,
        run_id: str,
        attempt_id: str,
        papers: list[dict[str, Any]],
        synthesis: str,
        formatted_markdown: str,
        errors: list[str],
        rag_status: str,
        rag_collection: str | None,
        rag_chunk_count: int,
        embedding_model: str,
    ) -> bool:
        run = self.runs.get(run_id)
        if not run or run.get("active_attempt_id") != attempt_id:
            return False
        now = _iso()
        self.sources[run_id] = [
            {
                "paper_id": p.get("paper_id", ""),
                "title": p.get("title", "Untitled"),
                "authors": p.get("authors", []),
                "year": p.get("year"),
                "venue": p.get("venue"),
                "url": p.get("url"),
                "pdf_url": p.get("pdf_url"),
                "doi": p.get("doi"),
                "source": p.get("source", ""),
                "citation_count": p.get("citation_count", 0) or 0,
                "relevance_score": p.get("relevance_score"),
                "abstract_only": bool(p.get("abstract_only", True)),
                "summary": p.get("summary"),
                "quotes": p.get("quotes", []),
                "citation_string": p.get("citation_string"),
            }
            for p in papers
        ]
        self.reports[run_id] = {
            "run_id": run_id,
            "synthesis": synthesis,
            "formatted_markdown": formatted_markdown,
            "errors": errors,
        }
        run["status"] = "succeeded"
        run["stage"] = "complete"
        run["rag_status"] = rag_status
        run["rag_collection"] = rag_collection
        run["rag_chunk_count"] = rag_chunk_count
        run["embedding_model"] = embedding_model
        run["completed_at"] = now
        run["updated_at"] = now
        if attempt_id in self.attempts:
            self.attempts[attempt_id]["status"] = "succeeded"
            self.attempts[attempt_id]["finished_at"] = now
        return True

    def fail_attempt(self, run_id: str, attempt_id: str, error_message: str) -> None:
        now = _iso()
        run = self.runs.get(run_id)
        if run and run.get("active_attempt_id") == attempt_id:
            run["status"] = "failed"
            run["stage"] = "failed"
            run["error_message"] = error_message[:500]
            run["updated_at"] = now
        if attempt_id in self.attempts:
            self.attempts[attempt_id]["status"] = "failed"
            self.attempts[attempt_id]["error_message"] = error_message[:500]
            self.attempts[attempt_id]["finished_at"] = now


class SupabaseStore:
    """Production persistence store backed by Supabase Postgres (service_role)."""

    def __init__(self) -> None:
        from supabase import create_client

        self.client = create_client(
            backend_config.supabase_url,
            backend_config.supabase_service_role_key,
        )

    def ping(self) -> bool:
        try:
            self.client.table("research_runs").select("id").limit(1).execute()
            return True
        except Exception:
            return False

    def count_recent_runs(self, user_id: str, since_iso: str) -> int:
        resp = (
            self.client.table("research_runs")
            .select("id", count="exact")
            .eq("user_id", user_id)
            .gte("created_at", since_iso)
            .execute()
        )
        return int(resp.count or 0)

    def create_run_with_outbox(
        self,
        user_id: str,
        topic: str,
        options: dict[str, Any],
        idempotency_key: str | None,
    ) -> tuple[dict[str, Any], bool]:
        if idempotency_key:
            existing = (
                self.client.table("research_runs")
                .select("*")
                .eq("user_id", user_id)
                .eq("idempotency_key", idempotency_key)
                .limit(1)
                .execute()
            )
            if existing.data:
                return existing.data[0], False

        run_id = str(uuid4())
        inserted = (
            self.client.table("research_runs")
            .insert(
                {
                    "id": run_id,
                    "user_id": user_id,
                    "topic": topic,
                    "options": options,
                    "idempotency_key": idempotency_key,
                    "status": "queued",
                    "stage": "queued",
                    "rag_collection": f"run_{run_id}",
                }
            )
            .execute()
        )
        run = inserted.data[0]
        self.client.table("job_outbox").insert(
            {
                "run_id": run_id,
                "event_type": "run.queued",
                "payload": {"run_id": run_id},
            }
        ).execute()
        return run, True

    def mark_outbox_dispatched(self, run_id: str) -> None:
        (
            self.client.table("job_outbox")
            .update({"dispatched_at": _iso()})
            .eq("run_id", run_id)
            .is_("dispatched_at", "null")
            .execute()
        )

    def list_runs(self, user_id: str, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        resp = (
            self.client.table("research_runs")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .range(offset, offset + limit - 1)
            .execute()
        )
        return resp.data or []

    def get_run(self, run_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        q = self.client.table("research_runs").select("*").eq("id", run_id)
        if user_id is not None:
            q = q.eq("user_id", user_id)
        resp = q.limit(1).execute()
        return resp.data[0] if resp.data else None

    def retry_run(self, run_id: str, user_id: str) -> dict[str, Any] | None:
        resp = (
            self.client.table("research_runs")
            .update({"status": "queued", "stage": "queued", "error_message": None})
            .eq("id", run_id)
            .eq("user_id", user_id)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def delete_run(self, run_id: str, user_id: str) -> dict[str, Any] | None:
        run = self.get_run(run_id, user_id)
        if not run:
            return None
        self.client.table("research_runs").delete().eq("id", run_id).eq("user_id", user_id).execute()
        return run

    def get_report(self, run_id: str, user_id: str) -> dict[str, Any] | None:
        run = self.get_run(run_id, user_id)
        if not run:
            return None
        report_resp = self.client.table("run_reports").select("*").eq("run_id", run_id).limit(1).execute()
        sources_resp = self.client.table("run_sources").select("*").eq("run_id", run_id).execute()
        report = report_resp.data[0] if report_resp.data else {}
        return {
            "run_id": run_id,
            "topic": run["topic"],
            "status": run["status"],
            "rag_status": run["rag_status"],
            "rag_chunk_count": run["rag_chunk_count"],
            "synthesis": report.get("synthesis", ""),
            "formatted_markdown": report.get("formatted_markdown", ""),
            "papers": sources_resp.data or [],
            "errors": report.get("errors", []),
        }

    def list_messages(self, run_id: str, user_id: str) -> list[dict[str, Any]]:
        if not self.get_run(run_id, user_id):
            return []
        resp = (
            self.client.table("chat_messages")
            .select("*")
            .eq("run_id", run_id)
            .order("created_at", desc=False)
            .execute()
        )
        return resp.data or []

    def add_message(
        self,
        run_id: str,
        user_id: str,
        role: str,
        content: str,
        sources: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        resp = (
            self.client.table("chat_messages")
            .insert(
                {
                    "run_id": run_id,
                    "user_id": user_id,
                    "role": role,
                    "content": content,
                    "sources": sources or [],
                }
            )
            .execute()
        )
        return resp.data[0]

    def claim_attempt(self, run_id: str, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
        run = self.get_run(run_id)
        if not run or run["status"] == "succeeded":
            return None
        attempt_id = str(uuid4())
        attempt_num = int(run.get("attempt_count", 0)) + 1
        now = _utcnow()
        lease_exp = (now + timedelta(seconds=lease_seconds)).isoformat()
        attempt = (
            self.client.table("run_attempts")
            .insert(
                {
                    "id": attempt_id,
                    "run_id": run_id,
                    "attempt_number": attempt_num,
                    "worker_id": worker_id,
                    "status": "running",
                    "lease_expires_at": lease_exp,
                    "heartbeat_at": now.isoformat(),
                }
            )
            .execute()
            .data[0]
        )
        (
            self.client.table("research_runs")
            .update(
                {
                    "status": "running",
                    "stage": "starting",
                    "attempt_count": attempt_num,
                    "active_attempt_id": attempt_id,
                }
            )
            .eq("id", run_id)
            .execute()
        )
        return attempt

    def heartbeat_attempt(self, attempt_id: str, lease_seconds: int) -> None:
        now = _utcnow()
        (
            self.client.table("run_attempts")
            .update(
                {
                    "heartbeat_at": now.isoformat(),
                    "lease_expires_at": (now + timedelta(seconds=lease_seconds)).isoformat(),
                }
            )
            .eq("id", attempt_id)
            .eq("status", "running")
            .execute()
        )

    def update_run_stage(self, run_id: str, attempt_id: str, stage: str) -> bool:
        resp = (
            self.client.table("research_runs")
            .update({"stage": stage})
            .eq("id", run_id)
            .eq("active_attempt_id", attempt_id)
            .execute()
        )
        return bool(resp.data)

    def save_run_results(
        self,
        run_id: str,
        attempt_id: str,
        papers: list[dict[str, Any]],
        synthesis: str,
        formatted_markdown: str,
        errors: list[str],
        rag_status: str,
        rag_collection: str | None,
        rag_chunk_count: int,
        embedding_model: str,
    ) -> bool:
        run = self.get_run(run_id)
        if not run or run.get("active_attempt_id") != attempt_id:
            return False

        rows = [
            {
                "run_id": run_id,
                "paper_id": str(p.get("paper_id") or p.get("title") or idx),
                "title": p.get("title", "Untitled"),
                "authors": p.get("authors", []),
                "year": p.get("year"),
                "venue": p.get("venue"),
                "url": p.get("url"),
                "pdf_url": p.get("pdf_url"),
                "doi": p.get("doi"),
                "source": p.get("source", ""),
                "citation_count": int(p.get("citation_count", 0) or 0),
                "relevance_score": p.get("relevance_score"),
                "abstract_only": bool(p.get("abstract_only", True)),
                "summary": p.get("summary"),
                "quotes": p.get("quotes", []),
                "citation_string": p.get("citation_string"),
            }
            for idx, p in enumerate(papers)
        ]
        if rows:
            self.client.table("run_sources").upsert(rows, on_conflict="run_id,paper_id").execute()

        self.client.table("run_reports").upsert(
            {
                "run_id": run_id,
                "synthesis": synthesis,
                "formatted_markdown": formatted_markdown,
                "errors": errors,
            },
            on_conflict="run_id",
        ).execute()

        now = _iso()
        (
            self.client.table("research_runs")
            .update(
                {
                    "status": "succeeded",
                    "stage": "complete",
                    "rag_status": rag_status,
                    "rag_collection": rag_collection,
                    "rag_chunk_count": rag_chunk_count,
                    "embedding_model": embedding_model,
                    "completed_at": now,
                }
            )
            .eq("id", run_id)
            .eq("active_attempt_id", attempt_id)
            .execute()
        )
        (
            self.client.table("run_attempts")
            .update({"status": "succeeded", "finished_at": now})
            .eq("id", attempt_id)
            .execute()
        )
        return True

    def fail_attempt(self, run_id: str, attempt_id: str, error_message: str) -> None:
        now = _iso()
        (
            self.client.table("research_runs")
            .update({"status": "failed", "stage": "failed", "error_message": error_message[:500]})
            .eq("id", run_id)
            .eq("active_attempt_id", attempt_id)
            .execute()
        )
        (
            self.client.table("run_attempts")
            .update({"status": "failed", "error_message": error_message[:500], "finished_at": now})
            .eq("id", attempt_id)
            .execute()
        )


def create_default_store() -> ResearchStore:
    if backend_config.supabase_configured:
        return SupabaseStore()
    return InMemoryStore()
