"""Persistence layer for research runs, attempts, sources, reports, chat, and outbox."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import threading
from typing import Any, Protocol
from uuid import uuid4

from backend.core.config import backend_config


class QuotaExceededError(Exception):
    """Raised when a user's hourly research run quota is exhausted."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None = None) -> str:
    return (dt or _utcnow()).isoformat()


class ResearchStore(Protocol):
    def ping(self) -> bool: ...
    def get_app_settings(self) -> dict[str, int]: ...
    def update_app_settings(self, default_max_papers: int, max_papers_limit: int) -> dict[str, int]: ...
    def get_run_by_idempotency_key(self, user_id: str, idempotency_key: str) -> dict[str, Any] | None: ...
    def has_active_run_for_objective(self, user_id: str, objective_id: str) -> bool: ...
    def count_recent_runs(self, user_id: str, since_iso: str) -> int: ...
    def create_run_with_outbox(
        self,
        user_id: str,
        topic: str,
        options: dict[str, Any],
        idempotency_key: str | None,
        objective_id: str | None = None,
        objective_version: int | None = None,
        max_runs_per_hour: int | None = None,
        upload_paper: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], bool]: ...
    def get_upload_payload(self, run_id: str) -> dict[str, Any] | None: ...
    def delete_upload_payload(self, run_id: str) -> None: ...
    def mark_outbox_dispatched(self, run_id: str) -> None: ...
    def list_pending_outbox(self, limit: int = 50) -> list[dict[str, Any]]: ...
    def mark_outbox_failed(self, outbox_id: str, error_message: str) -> None: ...
    def list_runs(
        self,
        user_id: str,
        limit: int = 20,
        offset: int = 0,
        q: str | None = None,
        status: str | None = None,
        archived: str = "false",
        tag: str | None = None,
    ) -> list[dict[str, Any]]: ...
    def get_run(self, run_id: str, user_id: str | None = None) -> dict[str, Any] | None: ...
    def update_run_meta(self, run_id: str, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None: ...
    def retry_run(self, run_id: str, user_id: str, max_attempts: int = 3) -> dict[str, Any] | None: ...
    def delete_run(self, run_id: str, user_id: str) -> dict[str, Any] | None: ...
    def get_report(self, run_id: str, user_id: str) -> dict[str, Any] | None: ...
    def save_simplified_view(
        self,
        run_id: str,
        user_id: str,
        simplified_view: dict[str, Any],
    ) -> dict[str, Any] | None: ...
    def list_messages(self, run_id: str, user_id: str) -> list[dict[str, Any]]: ...
    def add_message(
        self,
        run_id: str,
        user_id: str,
        role: str,
        content: str,
        sources: list[dict[str, Any]] | None = None,
        thread_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...
    def get_or_create_default_thread(self, run_id: str, user_id: str) -> dict[str, Any] | None: ...
    def list_threads(self, run_id: str, user_id: str) -> list[dict[str, Any]]: ...
    def create_thread(self, run_id: str, user_id: str, title: str = "New Chat") -> dict[str, Any] | None: ...
    def get_thread(
        self,
        run_id: str,
        thread_id: str,
        user_id: str,
        include_deleted: bool = False,
    ) -> dict[str, Any] | None: ...
    def rename_thread(self, run_id: str, thread_id: str, user_id: str, title: str) -> dict[str, Any] | None: ...
    def delete_thread(
        self,
        run_id: str,
        thread_id: str,
        user_id: str,
        permanent: bool = False,
    ) -> dict[str, Any] | None: ...
    def restore_thread(self, run_id: str, thread_id: str, user_id: str) -> dict[str, Any] | None: ...
    def list_thread_messages(self, run_id: str, thread_id: str, user_id: str) -> list[dict[str, Any]]: ...
    def update_thread_summary(
        self,
        thread_id: str,
        user_id: str,
        summary: str,
        through_message_id: str | None,
    ) -> dict[str, Any] | None: ...
    def undo_last_turn(self, run_id: str, thread_id: str, user_id: str) -> dict[str, Any] | None: ...
    def edit_message_and_truncate(
        self,
        run_id: str,
        thread_id: str,
        message_id: str,
        user_id: str,
        new_content: str,
    ) -> dict[str, Any] | None: ...

    # Worker methods
    def claim_attempt(self, run_id: str, worker_id: str, lease_seconds: int) -> dict[str, Any] | None: ...
    def heartbeat_attempt(self, attempt_id: str, lease_seconds: int) -> None: ...
    def reclaim_stalled_attempts(self, max_attempts: int = 3) -> list[str]: ...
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
        rag_skip_reason: str | None = None,
        branch_statuses: dict[str, str] | None = None,
        structured_synthesis: dict[str, Any] | None = None,
        claim_verification_summary: dict[str, Any] | None = None,
        workflow_version: str = "v2.0",
        telemetry: dict[str, Any] | None = None,
        search_scope: dict[str, Any] | None = None,
    ) -> bool: ...
    def fail_attempt(self, run_id: str, attempt_id: str, error_message: str) -> None: ...
    def list_rag_chunks(self, run_id: str, user_id: str, limit: int = 40) -> list[dict[str, Any]]: ...
    def list_explainers(self, run_id: str, user_id: str) -> list[dict[str, Any]]: ...
    def get_explainer(self, run_id: str, explainer_id: str, user_id: str | None = None) -> dict[str, Any] | None: ...
    def create_explainer(self, run_id: str, user_id: str, data: dict[str, Any]) -> dict[str, Any]: ...
    def update_explainer(
        self,
        run_id: str,
        explainer_id: str,
        user_id: str | None,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None: ...
    def delete_explainer(self, run_id: str, explainer_id: str, user_id: str) -> dict[str, Any] | None: ...


class InMemoryStore:
    """Thread-safe in-memory store for unit tests and local dev without Supabase."""

    def __init__(self) -> None:
        self.runs: dict[str, dict[str, Any]] = {}
        self.attempts: dict[str, dict[str, Any]] = {}
        self.sources: dict[str, list[dict[str, Any]]] = {}
        self.reports: dict[str, dict[str, Any]] = {}
        self.messages: dict[str, list[dict[str, Any]]] = {}
        self.threads: dict[str, dict[str, Any]] = {}
        self.outbox: list[dict[str, Any]] = []
        self.upload_payloads: dict[str, dict[str, Any]] = {}
        self.explainers: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.app_settings: dict[str, int] = {
            "default_max_papers": backend_config.default_max_papers,
            "max_papers_limit": backend_config.max_papers_limit,
        }

    def ping(self) -> bool:
        return True

    def get_app_settings(self) -> dict[str, int]:
        return dict(self.app_settings)

    def update_app_settings(self, default_max_papers: int, max_papers_limit: int) -> dict[str, int]:
        limit = max(1, min(15, int(max_papers_limit)))
        default = max(1, min(limit, int(default_max_papers)))
        self.app_settings = {"default_max_papers": default, "max_papers_limit": limit}
        return dict(self.app_settings)

    def get_run_by_idempotency_key(self, user_id: str, idempotency_key: str) -> dict[str, Any] | None:
        if not idempotency_key:
            return None
        for r in self.runs.values():
            if r["user_id"] == user_id and r.get("idempotency_key") == idempotency_key:
                return r
        return None

    def has_active_run_for_objective(self, user_id: str, objective_id: str) -> bool:
        return any(
            r["user_id"] == user_id
            and r.get("objective_id") == objective_id
            and r.get("status") in ("queued", "running")
            for r in self.runs.values()
        )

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
        objective_id: str | None = None,
        objective_version: int | None = None,
        max_runs_per_hour: int | None = None,
        upload_paper: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], bool]:
        with self._lock:
            if idempotency_key:
                for r in self.runs.values():
                    if r["user_id"] == user_id and r.get("idempotency_key") == idempotency_key:
                        return r, False

            if max_runs_per_hour is not None and max_runs_per_hour > 0:
                since_iso = (_utcnow() - timedelta(hours=1)).isoformat()
                recent = sum(
                    1
                    for r in self.runs.values()
                    if r["user_id"] == user_id and r["created_at"] >= since_iso
                )
                if recent >= max_runs_per_hour:
                    raise QuotaExceededError("Hourly research run quota exceeded.")

            clean_options = {k: v for k, v in (options or {}).items() if k != "uploaded_paper"}
            run_id = str(uuid4())
            now = _iso()
            run = {
                "id": run_id,
                "user_id": user_id,
                "topic": topic,
                "options": clean_options,
                "idempotency_key": idempotency_key,
                "objective_id": objective_id,
                "objective_version": objective_version,
                "status": "queued",
                "stage": "queued",
                "attempt_count": 0,
                "active_attempt_id": None,
                "rag_status": "pending",
                "rag_skip_reason": None,
                "rag_collection": f"run_{run_id}",
                "rag_chunk_count": 0,
                "paper_count": 0,
                "is_pinned": False,
                "is_archived": False,
                "tags": [],
                "embedding_model": None,
                "branch_statuses": {},
                "workflow_version": "v2.0",
                "telemetry": {},
                "error_message": None,
                "created_at": now,
                "updated_at": now,
                "completed_at": None,
            }
            self.runs[run_id] = run
            if upload_paper is not None:
                self.upload_payloads[run_id] = dict(upload_paper)
            self.outbox.append(
                {
                    "id": str(uuid4()),
                    "run_id": run_id,
                    "event_type": "run.queued",
                    "payload": {"run_id": run_id},
                    "dispatched_at": None,
                    "dispatch_attempts": 0,
                    "last_error": None,
                    "created_at": now,
                }
            )
            return run, True

    def get_upload_payload(self, run_id: str) -> dict[str, Any] | None:
        payload = self.upload_payloads.get(run_id)
        return dict(payload) if payload is not None else None

    def delete_upload_payload(self, run_id: str) -> None:
        self.upload_payloads.pop(run_id, None)

    def mark_outbox_dispatched(self, run_id: str) -> None:
        for item in self.outbox:
            if item["run_id"] == run_id and item["dispatched_at"] is None:
                item["dispatched_at"] = _iso()

    def list_pending_outbox(self, limit: int = 50) -> list[dict[str, Any]]:
        pending = [item for item in self.outbox if item["dispatched_at"] is None]
        return pending[:limit]

    def mark_outbox_failed(self, outbox_id: str, error_message: str) -> None:
        for item in self.outbox:
            if item["id"] == outbox_id:
                item["dispatch_attempts"] = int(item.get("dispatch_attempts", 0)) + 1
                item["last_error"] = error_message[:500]
                return

    def list_runs(
        self,
        user_id: str,
        limit: int = 20,
        offset: int = 0,
        q: str | None = None,
        status: str | None = None,
        archived: str = "false",
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        user_runs = [r for r in self.runs.values() if r["user_id"] == user_id]
        if archived == "false":
            user_runs = [r for r in user_runs if not r.get("is_archived", False)]
        elif archived == "true":
            user_runs = [r for r in user_runs if r.get("is_archived", False)]
        if status and status in ("queued", "running", "succeeded", "failed"):
            user_runs = [r for r in user_runs if r.get("status") == status]
        if q and q.strip():
            needle = q.strip().lower()
            user_runs = [r for r in user_runs if needle in str(r.get("topic", "")).lower()]
        if tag and tag.strip():
            t_low = tag.strip().lower()
            user_runs = [
                r for r in user_runs
                if any(str(t).lower() == t_low for t in (r.get("tags") or []))
            ]
        user_runs.sort(key=lambda r: (bool(r.get("is_pinned", False)), r["created_at"]), reverse=True)
        return user_runs[offset : offset + limit]

    def get_run(self, run_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        run = self.runs.get(run_id)
        if not run:
            return None
        if user_id is not None and run["user_id"] != user_id:
            return None
        return run

    def update_run_meta(self, run_id: str, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        run = self.get_run(run_id, user_id)
        if not run:
            return None
        for key in ("is_pinned", "is_archived", "tags"):
            if key in updates and updates[key] is not None:
                run[key] = updates[key]
        run["updated_at"] = _iso()
        return run

    def retry_run(self, run_id: str, user_id: str, max_attempts: int = 3) -> dict[str, Any] | None:
        run = self.get_run(run_id, user_id)
        if not run:
            return None
        if run.get("status") != "failed":
            return None
        if int(run.get("attempt_count", 0)) >= max_attempts:
            return None
        now = _iso()
        run["status"] = "queued"
        run["stage"] = "queued"
        run["active_attempt_id"] = None
        run["error_message"] = None
        run["updated_at"] = now
        self.outbox.append(
            {
                "id": str(uuid4()),
                "run_id": run_id,
                "event_type": "run.queued",
                "payload": {"run_id": run_id},
                "dispatched_at": None,
                "dispatch_attempts": 0,
                "last_error": None,
                "created_at": now,
            }
        )
        return run

    def delete_run(self, run_id: str, user_id: str) -> dict[str, Any] | None:
        run = self.get_run(run_id, user_id)
        if not run:
            return None
        self.runs.pop(run_id, None)
        self.sources.pop(run_id, None)
        self.reports.pop(run_id, None)
        self.messages.pop(run_id, None)
        for tid in [k for k, t in self.threads.items() if t.get("run_id") == run_id]:
            self.threads.pop(tid, None)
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
            "rag_skip_reason": run.get("rag_skip_reason"),
            "rag_chunk_count": run["rag_chunk_count"],
            "workflow_version": run.get("workflow_version", "v1"),
            "branch_statuses": report.get("branch_statuses") or run.get("branch_statuses") or {},
            "claim_verification_summary": report.get("claim_verification_summary") or {},
            "search_scope": report.get("search_scope") or {},
            "synthesis": report.get("synthesis", ""),
            "structured_synthesis": report.get("structured_synthesis") or {},
            "formatted_markdown": report.get("formatted_markdown", ""),
            "papers": self.sources.get(run_id, []),
            "errors": report.get("errors", []),
        }

    def save_simplified_view(
        self,
        run_id: str,
        user_id: str,
        simplified_view: dict[str, Any],
    ) -> dict[str, Any] | None:
        if not self.get_run(run_id, user_id):
            return None
        report = self.reports.setdefault(run_id, {"run_id": run_id})
        struct = dict(report.get("structured_synthesis") or {})
        struct["simplified_view"] = simplified_view
        report["structured_synthesis"] = struct
        return simplified_view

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
        thread_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = _iso()
        msg = {
            "id": str(uuid4()),
            "run_id": run_id,
            "thread_id": thread_id,
            "user_id": user_id,
            "role": role,
            "content": content,
            "sources": sources or [],
            "metadata": metadata or {},
            "created_at": now,
        }
        self.messages.setdefault(run_id, []).append(msg)
        if thread_id and thread_id in self.threads:
            self.threads[thread_id]["updated_at"] = now
        return msg

    def _earliest_active_thread_id(self, run_id: str, user_id: str) -> str | None:
        active = [
            t
            for t in self.threads.values()
            if t["run_id"] == run_id and t["user_id"] == user_id and not t.get("deleted_at")
        ]
        if not active:
            return None
        active.sort(key=lambda t: t["created_at"])
        return active[0]["id"]

    def get_or_create_default_thread(self, run_id: str, user_id: str) -> dict[str, Any] | None:
        if not self.get_run(run_id, user_id):
            return None
        active = [
            t
            for t in self.threads.values()
            if t["run_id"] == run_id and t["user_id"] == user_id and not t.get("deleted_at")
        ]
        if active:
            active.sort(key=lambda t: (t.get("title") != "General", t["created_at"]))
            return active[0]
        return self.create_thread(run_id, user_id, title="General")

    def list_threads(self, run_id: str, user_id: str) -> list[dict[str, Any]]:
        if not self.get_run(run_id, user_id):
            return []
        active = [
            t
            for t in self.threads.values()
            if t["run_id"] == run_id and t["user_id"] == user_id and not t.get("deleted_at")
        ]
        earliest_id = min(active, key=lambda t: t["created_at"])["id"] if active else None
        all_msgs = self.messages.get(run_id, [])
        enriched: list[dict[str, Any]] = []
        for t in active:
            count = sum(
                1
                for m in all_msgs
                if m.get("thread_id") == t["id"]
                or (t["id"] == earliest_id and m.get("thread_id") is None)
            )
            enriched.append({**t, "message_count": count})
        enriched.sort(key=lambda t: t["updated_at"], reverse=True)
        return enriched

    def create_thread(self, run_id: str, user_id: str, title: str = "New Chat") -> dict[str, Any] | None:
        if not self.get_run(run_id, user_id):
            return None
        now = _iso()
        tid = str(uuid4())
        clean_title = (title or "New Chat").strip()[:80] or "New Chat"
        thread = {
            "id": tid,
            "run_id": run_id,
            "user_id": user_id,
            "title": clean_title,
            "summary": "",
            "summary_through_message_id": None,
            "deleted_at": None,
            "created_at": now,
            "updated_at": now,
        }
        self.threads[tid] = thread
        return {**thread, "message_count": 0}

    def get_thread(
        self,
        run_id: str,
        thread_id: str,
        user_id: str,
        include_deleted: bool = False,
    ) -> dict[str, Any] | None:
        thread = self.threads.get(thread_id)
        if not thread or thread["run_id"] != run_id or thread["user_id"] != user_id:
            return None
        if not include_deleted and thread.get("deleted_at"):
            return None
        return dict(thread)

    def rename_thread(self, run_id: str, thread_id: str, user_id: str, title: str) -> dict[str, Any] | None:
        thread = self.threads.get(thread_id)
        if not thread or thread["run_id"] != run_id or thread["user_id"] != user_id or thread.get("deleted_at"):
            return None
        thread["title"] = (title or "").strip()[:80] or thread["title"]
        thread["updated_at"] = _iso()
        return dict(thread)

    def delete_thread(
        self,
        run_id: str,
        thread_id: str,
        user_id: str,
        permanent: bool = False,
    ) -> dict[str, Any] | None:
        thread = self.threads.get(thread_id)
        if not thread or thread["run_id"] != run_id or thread["user_id"] != user_id:
            return None
        if permanent:
            self.threads.pop(thread_id, None)
            if run_id in self.messages:
                self.messages[run_id] = [m for m in self.messages[run_id] if m.get("thread_id") != thread_id]
            return dict(thread)
        now = _iso()
        thread["deleted_at"] = now
        thread["updated_at"] = now
        return dict(thread)

    def restore_thread(self, run_id: str, thread_id: str, user_id: str) -> dict[str, Any] | None:
        thread = self.threads.get(thread_id)
        if not thread or thread["run_id"] != run_id or thread["user_id"] != user_id:
            return None
        thread["deleted_at"] = None
        thread["updated_at"] = _iso()
        return dict(thread)

    def list_thread_messages(self, run_id: str, thread_id: str, user_id: str) -> list[dict[str, Any]]:
        if not self.get_thread(run_id, thread_id, user_id):
            return []
        earliest_id = self._earliest_active_thread_id(run_id, user_id)
        all_msgs = self.messages.get(run_id, [])
        return [
            dict(m)
            for m in all_msgs
            if m.get("thread_id") == thread_id
            or (thread_id == earliest_id and m.get("thread_id") is None)
        ]

    def update_thread_summary(
        self,
        thread_id: str,
        user_id: str,
        summary: str,
        through_message_id: str | None,
    ) -> dict[str, Any] | None:
        thread = self.threads.get(thread_id)
        if not thread or thread["user_id"] != user_id or thread.get("deleted_at"):
            return None
        thread["summary"] = summary
        thread["summary_through_message_id"] = through_message_id
        thread["updated_at"] = _iso()
        return dict(thread)

    def undo_last_turn(self, run_id: str, thread_id: str, user_id: str) -> dict[str, Any] | None:
        thread = self.threads.get(thread_id)
        if not thread or thread["run_id"] != run_id or thread["user_id"] != user_id or thread.get("deleted_at"):
            return None
        thread_msgs = self.list_thread_messages(run_id, thread_id, user_id)
        if not thread_msgs:
            return {"removed_message_ids": [], "restored_prompt": None, "summary_cleared": False}

        to_remove: list[dict[str, Any]] = []
        idx = len(thread_msgs) - 1
        while idx >= 0 and thread_msgs[idx]["role"] == "assistant":
            to_remove.append(thread_msgs[idx])
            idx -= 1
        if idx >= 0 and thread_msgs[idx]["role"] == "user":
            to_remove.append(thread_msgs[idx])

        if not to_remove:
            to_remove = [thread_msgs[-1]]

        removed_ids = {m["id"] for m in to_remove}
        restored_prompt = next((m["content"] for m in to_remove if m["role"] == "user"), None)

        self.messages[run_id] = [m for m in self.messages.get(run_id, []) if m["id"] not in removed_ids]
        summary_cleared = False
        cursor = thread.get("summary_through_message_id")
        remaining_in_thread = len(thread_msgs) - len(removed_ids)
        if (cursor and cursor in removed_ids) or remaining_in_thread <= 0:
            thread["summary"] = ""
            thread["summary_through_message_id"] = None
            summary_cleared = True
        thread["updated_at"] = _iso()
        return {
            "removed_message_ids": list(removed_ids),
            "restored_prompt": restored_prompt,
            "summary_cleared": summary_cleared,
        }

    def edit_message_and_truncate(
        self,
        run_id: str,
        thread_id: str,
        message_id: str,
        user_id: str,
        new_content: str,
    ) -> dict[str, Any] | None:
        thread = self.threads.get(thread_id)
        if not thread or thread["run_id"] != run_id or thread["user_id"] != user_id or thread.get("deleted_at"):
            return None
        thread_msgs = self.list_thread_messages(run_id, thread_id, user_id)
        target_idx = next((i for i, m in enumerate(thread_msgs) if m["id"] == message_id), None)
        if target_idx is None:
            return None
        if thread_msgs[target_idx]["role"] != "user":
            raise ValueError("Only user messages can be edited.")

        remove_ids = {m["id"] for m in thread_msgs[target_idx + 1 :]}
        affected_ids = remove_ids | {message_id}

        updated_msg = None
        kept: list[dict[str, Any]] = []
        for m in self.messages.get(run_id, []):
            if m["id"] in remove_ids:
                continue
            if m["id"] == message_id:
                m["content"] = new_content
                m["metadata"] = {**(m.get("metadata") or {}), "edited": True, "edited_at": _iso()}
                updated_msg = dict(m)
            kept.append(m)
        self.messages[run_id] = kept

        summary_cleared = False
        cursor = thread.get("summary_through_message_id")
        if cursor and cursor in affected_ids:
            thread["summary"] = ""
            thread["summary_through_message_id"] = None
            summary_cleared = True
        thread["updated_at"] = _iso()
        return {
            "message": updated_msg,
            "deleted_count": len(remove_ids),
            "summary_cleared": summary_cleared,
        }

    def claim_attempt(self, run_id: str, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
        run = self.runs.get(run_id)
        if not run or run["status"] == "succeeded":
            return None
        now = _utcnow()
        active_id = run.get("active_attempt_id")
        if run["status"] == "running" and active_id:
            active_attempt = self.attempts.get(active_id)
            if active_attempt and active_attempt.get("status") == "running":
                exp = active_attempt.get("lease_expires_at", "")
                if exp and exp > now.isoformat():
                    return None
                active_attempt["status"] = "stalled"
                active_attempt["finished_at"] = now.isoformat()

        attempt_id = str(uuid4())
        attempt_num = run["attempt_count"] + 1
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

    def reclaim_stalled_attempts(self, max_attempts: int = 3) -> list[str]:
        now = _iso()
        requeued: list[str] = []
        for attempt in list(self.attempts.values()):
            if attempt.get("status") != "running":
                continue
            if attempt.get("lease_expires_at", "") > now:
                continue
            attempt["status"] = "stalled"
            attempt["error_message"] = "Worker lease expired."
            attempt["finished_at"] = now
            run = self.runs.get(attempt["run_id"])
            if not run or run.get("active_attempt_id") != attempt["id"]:
                continue
            if int(run.get("attempt_count", 0)) < max_attempts:
                run["status"] = "queued"
                run["stage"] = "queued"
                run["active_attempt_id"] = None
                run["error_message"] = "Previous worker lease expired; requeued."
                run["updated_at"] = now
                self.outbox.append(
                    {
                        "id": str(uuid4()),
                        "run_id": run["id"],
                        "event_type": "run.queued",
                        "payload": {"run_id": run["id"]},
                        "dispatched_at": None,
                        "dispatch_attempts": 0,
                        "last_error": None,
                        "created_at": now,
                    }
                )
                requeued.append(run["id"])
            else:
                run["status"] = "failed"
                run["stage"] = "failed"
                run["error_message"] = "Worker lease expired and max retry attempts exhausted."
                run["updated_at"] = now
        return requeued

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
        rag_skip_reason: str | None = None,
        branch_statuses: dict[str, str] | None = None,
        structured_synthesis: dict[str, Any] | None = None,
        claim_verification_summary: dict[str, Any] | None = None,
        workflow_version: str = "v2.0",
        telemetry: dict[str, Any] | None = None,
        search_scope: dict[str, Any] | None = None,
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
                "source_coverage": p.get("source_coverage") or {},
                "summary": p.get("summary"),
                "quotes": p.get("quotes", []),
                "evidence_spans": p.get("evidence_spans", []),
                "claims": p.get("claims", []),
                "code_links": p.get("code_links", []),
                "citation_string": p.get("citation_string"),
            }
            for p in papers
        ]
        self.reports[run_id] = {
            "run_id": run_id,
            "synthesis": synthesis,
            "structured_synthesis": structured_synthesis or {},
            "formatted_markdown": formatted_markdown,
            "errors": errors,
            "branch_statuses": branch_statuses or {},
            "claim_verification_summary": claim_verification_summary or {},
            "search_scope": search_scope or {},
        }
        run["status"] = "succeeded"
        run["stage"] = "complete"
        run["rag_status"] = rag_status
        run["rag_skip_reason"] = rag_skip_reason
        run["rag_collection"] = rag_collection
        run["rag_chunk_count"] = rag_chunk_count
        run["paper_count"] = len(papers)
        run["embedding_model"] = embedding_model
        run["branch_statuses"] = branch_statuses or {}
        run["workflow_version"] = workflow_version
        run["telemetry"] = telemetry or {}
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

    def list_rag_chunks(self, run_id: str, user_id: str, limit: int = 40) -> list[dict[str, Any]]:
        return []

    def list_explainers(self, run_id: str, user_id: str) -> list[dict[str, Any]]:
        rows = [
            dict(e)
            for e in self.explainers.values()
            if e["run_id"] == run_id and e["user_id"] == user_id
        ]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        return rows

    def get_explainer(self, run_id: str, explainer_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        row = self.explainers.get(explainer_id)
        if not row or row["run_id"] != run_id:
            return None
        if user_id is not None and row["user_id"] != user_id:
            return None
        return dict(row)

    def create_explainer(self, run_id: str, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        now = _iso()
        eid = str(uuid4())
        row = {
            "id": eid,
            "run_id": run_id,
            "user_id": user_id,
            "paper_id": data.get("paper_id"),
            "expertise_level": data.get("expertise_level", "intermediate"),
            "use_latex": bool(data.get("use_latex", False)),
            "title": str(data.get("title") or "Research Explainer"),
            "storyboard": dict(data.get("storyboard") or {}),
            "manim_code": str(data.get("manim_code") or ""),
            "scene_class": str(data.get("scene_class") or "PaperExplainer"),
            "validation_status": str(data.get("validation_status") or "invalid"),
            "validation_errors": list(data.get("validation_errors") or []),
            "validation_warnings": list(data.get("validation_warnings") or []),
            "pipeline_methods": dict(data.get("pipeline_methods") or {}),
            "render_status": str(data.get("render_status") or "not_requested"),
            "render_error": data.get("render_error"),
            "video_storage_path": data.get("video_storage_path"),
            "duration_seconds": int(data.get("duration_seconds") or 0),
            "created_at": now,
            "updated_at": now,
        }
        self.explainers[eid] = row
        return dict(row)

    def update_explainer(
        self,
        run_id: str,
        explainer_id: str,
        user_id: str | None,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        row = self.explainers.get(explainer_id)
        if not row or row["run_id"] != run_id:
            return None
        if user_id is not None and row["user_id"] != user_id:
            return None
        allowed = {
            "title", "storyboard", "manim_code", "scene_class", "use_latex",
            "validation_status", "validation_errors", "validation_warnings",
            "pipeline_methods", "render_status", "render_error",
            "video_storage_path", "duration_seconds",
        }
        for k, v in updates.items():
            if k in allowed:
                row[k] = v
        row["updated_at"] = _iso()
        return dict(row)

    def delete_explainer(self, run_id: str, explainer_id: str, user_id: str) -> dict[str, Any] | None:
        row = self.explainers.get(explainer_id)
        if not row or row["run_id"] != run_id or row["user_id"] != user_id:
            return None
        return self.explainers.pop(explainer_id)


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

    def get_app_settings(self) -> dict[str, int]:
        try:
            resp = (
                self.client.table("app_settings")
                .select("default_max_papers, max_papers_limit")
                .eq("id", 1)
                .limit(1)
                .execute()
            )
            if resp.data:
                row = resp.data[0]
                return {
                    "default_max_papers": int(row["default_max_papers"]),
                    "max_papers_limit": int(row["max_papers_limit"]),
                }
        except Exception:
            pass
        return {
            "default_max_papers": backend_config.default_max_papers,
            "max_papers_limit": backend_config.max_papers_limit,
        }

    def update_app_settings(self, default_max_papers: int, max_papers_limit: int) -> dict[str, int]:
        limit = max(1, min(15, int(max_papers_limit)))
        default = max(1, min(limit, int(default_max_papers)))
        resp = (
            self.client.table("app_settings")
            .upsert({"id": 1, "default_max_papers": default, "max_papers_limit": limit})
            .execute()
        )
        if resp.data:
            row = resp.data[0]
            return {
                "default_max_papers": int(row["default_max_papers"]),
                "max_papers_limit": int(row["max_papers_limit"]),
            }
        return {"default_max_papers": default, "max_papers_limit": limit}

    def get_run_by_idempotency_key(self, user_id: str, idempotency_key: str) -> dict[str, Any] | None:
        if not idempotency_key:
            return None
        resp = (
            self.client.table("research_runs")
            .select("*")
            .eq("user_id", user_id)
            .eq("idempotency_key", idempotency_key)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def has_active_run_for_objective(self, user_id: str, objective_id: str) -> bool:
        resp = (
            self.client.table("research_runs")
            .select("id")
            .eq("user_id", user_id)
            .eq("objective_id", objective_id)
            .in_("status", ["queued", "running"])
            .limit(1)
            .execute()
        )
        return bool(resp.data)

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
        objective_id: str | None = None,
        objective_version: int | None = None,
        max_runs_per_hour: int | None = None,
        upload_paper: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], bool]:
        clean_options = {k: v for k, v in (options or {}).items() if k != "uploaded_paper"}
        rpc_resp = self.client.rpc(
            "create_run_with_outbox_tx",
            {
                "p_user_id": user_id,
                "p_topic": topic,
                "p_options": clean_options,
                "p_idempotency_key": idempotency_key,
                "p_objective_id": objective_id,
                "p_objective_version": objective_version,
                "p_max_runs_per_hour": max_runs_per_hour,
                "p_upload_paper": upload_paper,
            },
        ).execute()
        payload = rpc_resp.data or {}
        if isinstance(payload, list):
            payload = payload[0] if payload else {}
        if payload.get("quota_exceeded"):
            raise QuotaExceededError("Hourly research run quota exceeded.")
        return dict(payload["run"]), bool(payload.get("created", False))

    def get_upload_payload(self, run_id: str) -> dict[str, Any] | None:
        resp = (
            self.client.table("run_upload_payloads")
            .select("paper")
            .eq("run_id", run_id)
            .limit(1)
            .execute()
        )
        if resp.data and isinstance(resp.data[0].get("paper"), dict):
            return dict(resp.data[0]["paper"])
        return None

    def delete_upload_payload(self, run_id: str) -> None:
        self.client.table("run_upload_payloads").delete().eq("run_id", run_id).execute()

    def mark_outbox_dispatched(self, run_id: str) -> None:
        (
            self.client.table("job_outbox")
            .update({"dispatched_at": _iso()})
            .eq("run_id", run_id)
            .is_("dispatched_at", "null")
            .execute()
        )

    def list_pending_outbox(self, limit: int = 50) -> list[dict[str, Any]]:
        resp = (
            self.client.table("job_outbox")
            .select("*")
            .is_("dispatched_at", "null")
            .order("created_at", desc=False)
            .limit(limit)
            .execute()
        )
        return resp.data or []

    def mark_outbox_failed(self, outbox_id: str, error_message: str) -> None:
        existing = (
            self.client.table("job_outbox")
            .select("dispatch_attempts")
            .eq("id", outbox_id)
            .limit(1)
            .execute()
        )
        attempts = int((existing.data[0].get("dispatch_attempts") if existing.data else 0) or 0) + 1
        (
            self.client.table("job_outbox")
            .update({"dispatch_attempts": attempts, "last_error": error_message[:500]})
            .eq("id", outbox_id)
            .execute()
        )

    def list_runs(
        self,
        user_id: str,
        limit: int = 20,
        offset: int = 0,
        q: str | None = None,
        status: str | None = None,
        archived: str = "false",
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        query = (
            self.client.table("research_runs")
            .select("*")
            .eq("user_id", user_id)
        )
        if archived == "false":
            query = query.eq("is_archived", False)
        elif archived == "true":
            query = query.eq("is_archived", True)
        if status and status in ("queued", "running", "succeeded", "failed"):
            query = query.eq("status", status)
        if q and q.strip():
            # Escape LIKE wildcards cleanly
            escaped = q.strip().replace("%", "").replace("_", "")
            if escaped:
                query = query.ilike("topic", f"%{escaped}%")
        if tag and tag.strip():
            query = query.contains("tags", [tag.strip()])
        resp = (
            query.order("is_pinned", desc=True)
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

    def update_run_meta(self, run_id: str, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        payload = {k: v for k, v in updates.items() if k in ("is_pinned", "is_archived", "tags") and v is not None}
        if not payload:
            return self.get_run(run_id, user_id)
        resp = (
            self.client.table("research_runs")
            .update(payload)
            .eq("id", run_id)
            .eq("user_id", user_id)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def retry_run(self, run_id: str, user_id: str, max_attempts: int = 3) -> dict[str, Any] | None:
        rpc_resp = self.client.rpc(
            "retry_run_tx",
            {
                "p_run_id": run_id,
                "p_user_id": user_id,
                "p_max_attempts": max_attempts,
            },
        ).execute()
        data = rpc_resp.data
        return dict(data) if isinstance(data, dict) else None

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
            "rag_skip_reason": run.get("rag_skip_reason"),
            "rag_chunk_count": run["rag_chunk_count"],
            "workflow_version": run.get("workflow_version", "v1"),
            "branch_statuses": report.get("branch_statuses") or run.get("branch_statuses") or {},
            "claim_verification_summary": report.get("claim_verification_summary") or {},
            "search_scope": report.get("search_scope") or {},
            "synthesis": report.get("synthesis", ""),
            "structured_synthesis": report.get("structured_synthesis") or {},
            "formatted_markdown": report.get("formatted_markdown", ""),
            "papers": sources_resp.data or [],
            "errors": report.get("errors", []),
        }

    def save_simplified_view(
        self,
        run_id: str,
        user_id: str,
        simplified_view: dict[str, Any],
    ) -> dict[str, Any] | None:
        if not self.get_run(run_id, user_id):
            return None
        report_resp = self.client.table("run_reports").select("structured_synthesis").eq("run_id", run_id).limit(1).execute()
        struct = dict((report_resp.data[0].get("structured_synthesis") if report_resp.data else None) or {})
        struct["simplified_view"] = simplified_view
        self.client.table("run_reports").update({"structured_synthesis": struct}).eq("run_id", run_id).execute()
        return simplified_view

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
        thread_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "run_id": run_id,
            "user_id": user_id,
            "role": role,
            "content": content,
            "sources": sources or [],
            "metadata": metadata or {},
        }
        if thread_id is not None:
            payload["thread_id"] = thread_id
        resp = self.client.table("chat_messages").insert(payload).execute()
        if thread_id is not None:
            (
                self.client.table("chat_threads")
                .update({"updated_at": _iso()})
                .eq("id", thread_id)
                .eq("user_id", user_id)
                .execute()
            )
        return resp.data[0]

    def _earliest_active_thread_id(self, run_id: str, user_id: str) -> str | None:
        resp = (
            self.client.table("chat_threads")
            .select("id")
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .is_("deleted_at", "null")
            .order("created_at", desc=False)
            .limit(1)
            .execute()
        )
        return resp.data[0]["id"] if resp.data else None

    def get_or_create_default_thread(self, run_id: str, user_id: str) -> dict[str, Any] | None:
        if not self.get_run(run_id, user_id):
            return None
        resp = (
            self.client.table("chat_threads")
            .select("*")
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .is_("deleted_at", "null")
            .order("created_at", desc=False)
            .execute()
        )
        rows = resp.data or []
        if rows:
            rows.sort(key=lambda t: (t.get("title") != "General", t["created_at"]))
            return rows[0]
        return self.create_thread(run_id, user_id, title="General")

    def list_threads(self, run_id: str, user_id: str) -> list[dict[str, Any]]:
        if not self.get_run(run_id, user_id):
            return []
        resp = (
            self.client.table("chat_threads")
            .select("*")
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .is_("deleted_at", "null")
            .order("updated_at", desc=True)
            .execute()
        )
        threads = resp.data or []
        if not threads:
            return []
        earliest_id = min(threads, key=lambda t: t["created_at"])["id"]
        msgs_resp = (
            self.client.table("chat_messages")
            .select("thread_id")
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .execute()
        )
        counts: dict[str, int] = {}
        null_count = 0
        for row in msgs_resp.data or []:
            tid = row.get("thread_id")
            if tid is None:
                null_count += 1
            else:
                counts[tid] = counts.get(tid, 0) + 1
        enriched: list[dict[str, Any]] = []
        for t in threads:
            cnt = counts.get(t["id"], 0) + (null_count if t["id"] == earliest_id else 0)
            enriched.append({**t, "message_count": cnt})
        return enriched

    def create_thread(self, run_id: str, user_id: str, title: str = "New Chat") -> dict[str, Any] | None:
        if not self.get_run(run_id, user_id):
            return None
        clean_title = (title or "New Chat").strip()[:80] or "New Chat"
        resp = (
            self.client.table("chat_threads")
            .insert({"run_id": run_id, "user_id": user_id, "title": clean_title})
            .execute()
        )
        row = resp.data[0]
        return {**row, "message_count": 0}

    def get_thread(
        self,
        run_id: str,
        thread_id: str,
        user_id: str,
        include_deleted: bool = False,
    ) -> dict[str, Any] | None:
        q = (
            self.client.table("chat_threads")
            .select("*")
            .eq("id", thread_id)
            .eq("run_id", run_id)
            .eq("user_id", user_id)
        )
        if not include_deleted:
            q = q.is_("deleted_at", "null")
        resp = q.limit(1).execute()
        return resp.data[0] if resp.data else None

    def rename_thread(self, run_id: str, thread_id: str, user_id: str, title: str) -> dict[str, Any] | None:
        clean_title = (title or "").strip()[:80]
        if not clean_title:
            return self.get_thread(run_id, thread_id, user_id)
        resp = (
            self.client.table("chat_threads")
            .update({"title": clean_title})
            .eq("id", thread_id)
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .is_("deleted_at", "null")
            .execute()
        )
        return resp.data[0] if resp.data else None

    def delete_thread(
        self,
        run_id: str,
        thread_id: str,
        user_id: str,
        permanent: bool = False,
    ) -> dict[str, Any] | None:
        thread = self.get_thread(run_id, thread_id, user_id, include_deleted=True)
        if not thread:
            return None
        if permanent:
            (
                self.client.table("chat_threads")
                .delete()
                .eq("id", thread_id)
                .eq("run_id", run_id)
                .eq("user_id", user_id)
                .execute()
            )
            return thread
        resp = (
            self.client.table("chat_threads")
            .update({"deleted_at": _iso()})
            .eq("id", thread_id)
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .execute()
        )
        return resp.data[0] if resp.data else thread

    def restore_thread(self, run_id: str, thread_id: str, user_id: str) -> dict[str, Any] | None:
        resp = (
            self.client.table("chat_threads")
            .update({"deleted_at": None})
            .eq("id", thread_id)
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def list_thread_messages(self, run_id: str, thread_id: str, user_id: str) -> list[dict[str, Any]]:
        if not self.get_thread(run_id, thread_id, user_id):
            return []
        earliest_id = self._earliest_active_thread_id(run_id, user_id)
        if thread_id == earliest_id:
            resp = (
                self.client.table("chat_messages")
                .select("*")
                .eq("run_id", run_id)
                .eq("user_id", user_id)
                .or_(f"thread_id.eq.{thread_id},thread_id.is.null")
                .order("created_at", desc=False)
                .execute()
            )
        else:
            resp = (
                self.client.table("chat_messages")
                .select("*")
                .eq("run_id", run_id)
                .eq("thread_id", thread_id)
                .eq("user_id", user_id)
                .order("created_at", desc=False)
                .execute()
            )
        return resp.data or []

    def update_thread_summary(
        self,
        thread_id: str,
        user_id: str,
        summary: str,
        through_message_id: str | None,
    ) -> dict[str, Any] | None:
        resp = (
            self.client.table("chat_threads")
            .update({"summary": summary, "summary_through_message_id": through_message_id})
            .eq("id", thread_id)
            .eq("user_id", user_id)
            .is_("deleted_at", "null")
            .execute()
        )
        return resp.data[0] if resp.data else None

    def undo_last_turn(self, run_id: str, thread_id: str, user_id: str) -> dict[str, Any] | None:
        thread = self.get_thread(run_id, thread_id, user_id)
        if not thread:
            return None
        thread_msgs = self.list_thread_messages(run_id, thread_id, user_id)
        if not thread_msgs:
            return {"removed_message_ids": [], "restored_prompt": None, "summary_cleared": False}

        to_remove: list[dict[str, Any]] = []
        idx = len(thread_msgs) - 1
        while idx >= 0 and thread_msgs[idx]["role"] == "assistant":
            to_remove.append(thread_msgs[idx])
            idx -= 1
        if idx >= 0 and thread_msgs[idx]["role"] == "user":
            to_remove.append(thread_msgs[idx])
        if not to_remove:
            to_remove = [thread_msgs[-1]]

        removed_ids = [m["id"] for m in to_remove]
        restored_prompt = next((m["content"] for m in to_remove if m["role"] == "user"), None)

        (
            self.client.table("chat_messages")
            .delete()
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .in_("id", removed_ids)
            .execute()
        )
        summary_cleared = False
        cursor = thread.get("summary_through_message_id")
        if (cursor and cursor in removed_ids) or len(removed_ids) >= len(thread_msgs):
            self.update_thread_summary(thread_id, user_id, "", None)
            summary_cleared = True
        else:
            (
                self.client.table("chat_threads")
                .update({"updated_at": _iso()})
                .eq("id", thread_id)
                .eq("user_id", user_id)
                .execute()
            )
        return {
            "removed_message_ids": removed_ids,
            "restored_prompt": restored_prompt,
            "summary_cleared": summary_cleared,
        }

    def edit_message_and_truncate(
        self,
        run_id: str,
        thread_id: str,
        message_id: str,
        user_id: str,
        new_content: str,
    ) -> dict[str, Any] | None:
        thread = self.get_thread(run_id, thread_id, user_id)
        if not thread:
            return None
        thread_msgs = self.list_thread_messages(run_id, thread_id, user_id)
        target_idx = next((i for i, m in enumerate(thread_msgs) if m["id"] == message_id), None)
        if target_idx is None:
            return None
        target = thread_msgs[target_idx]
        if target["role"] != "user":
            raise ValueError("Only user messages can be edited.")

        remove_ids = [m["id"] for m in thread_msgs[target_idx + 1 :]]
        affected_ids = set(remove_ids) | {message_id}

        new_meta = {**(target.get("metadata") or {}), "edited": True, "edited_at": _iso()}
        upd_resp = (
            self.client.table("chat_messages")
            .update({"content": new_content, "metadata": new_meta})
            .eq("id", message_id)
            .eq("user_id", user_id)
            .execute()
        )
        updated_msg = upd_resp.data[0] if upd_resp.data else {**target, "content": new_content, "metadata": new_meta}

        if remove_ids:
            (
                self.client.table("chat_messages")
                .delete()
                .eq("run_id", run_id)
                .eq("user_id", user_id)
                .in_("id", remove_ids)
                .execute()
            )

        summary_cleared = False
        cursor = thread.get("summary_through_message_id")
        if cursor and cursor in affected_ids:
            self.update_thread_summary(thread_id, user_id, "", None)
            summary_cleared = True
        else:
            (
                self.client.table("chat_threads")
                .update({"updated_at": _iso()})
                .eq("id", thread_id)
                .eq("user_id", user_id)
                .execute()
            )
        return {
            "message": updated_msg,
            "deleted_count": len(remove_ids),
            "summary_cleared": summary_cleared,
        }

    def claim_attempt(self, run_id: str, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
        rpc_resp = self.client.rpc(
            "claim_attempt_tx",
            {
                "p_run_id": run_id,
                "p_worker_id": worker_id,
                "p_lease_seconds": lease_seconds,
            },
        ).execute()
        data = rpc_resp.data
        return dict(data) if isinstance(data, dict) else None

    def reclaim_stalled_attempts(self, max_attempts: int = 3) -> list[str]:
        rpc_resp = self.client.rpc(
            "reclaim_stalled_attempts_tx",
            {"p_max_attempts": max_attempts},
        ).execute()
        data = rpc_resp.data
        return [str(x) for x in data] if isinstance(data, list) else []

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
        rag_skip_reason: str | None = None,
        branch_statuses: dict[str, str] | None = None,
        structured_synthesis: dict[str, Any] | None = None,
        claim_verification_summary: dict[str, Any] | None = None,
        workflow_version: str = "v2.0",
        telemetry: dict[str, Any] | None = None,
        search_scope: dict[str, Any] | None = None,
    ) -> bool:
        sources_payload = [
            {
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
                "source_coverage": p.get("source_coverage") or {},
                "summary": p.get("summary"),
                "quotes": p.get("quotes", []),
                "evidence_spans": p.get("evidence_spans", []),
                "claims": p.get("claims", []),
                "code_links": p.get("code_links", []),
                "citation_string": p.get("citation_string"),
            }
            for idx, p in enumerate(papers)
        ]

        rpc_resp = self.client.rpc(
            "save_run_results_tx",
            {
                "p_run_id": run_id,
                "p_attempt_id": attempt_id,
                "p_sources": sources_payload,
                "p_synthesis": synthesis,
                "p_structured_synthesis": structured_synthesis or {},
                "p_formatted_markdown": formatted_markdown,
                "p_errors": errors,
                "p_rag_status": rag_status,
                "p_rag_collection": rag_collection,
                "p_rag_chunk_count": rag_chunk_count,
                "p_embedding_model": embedding_model,
                "p_rag_skip_reason": rag_skip_reason,
                "p_branch_statuses": branch_statuses or {},
                "p_claim_verification_summary": claim_verification_summary or {},
                "p_workflow_version": workflow_version,
                "p_telemetry": telemetry or {},
                "p_search_scope": search_scope or {},
            },
        ).execute()
        return bool(rpc_resp.data)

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

    def list_rag_chunks(self, run_id: str, user_id: str, limit: int = 40) -> list[dict[str, Any]]:
        try:
            resp = (
                self.client.table("rag_chunks")
                .select("chunk_key, paper_id, title, section, chunk_index, content")
                .eq("run_id", run_id)
                .eq("user_id", user_id)
                .order("chunk_index", desc=False)
                .limit(limit)
                .execute()
            )
            return resp.data or []
        except Exception:
            return []

    def list_explainers(self, run_id: str, user_id: str) -> list[dict[str, Any]]:
        resp = (
            self.client.table("run_explainers")
            .select("*")
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )
        return resp.data or []

    def get_explainer(self, run_id: str, explainer_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        q = self.client.table("run_explainers").select("*").eq("id", explainer_id).eq("run_id", run_id)
        if user_id is not None:
            q = q.eq("user_id", user_id)
        resp = q.limit(1).execute()
        return resp.data[0] if resp.data else None

    def create_explainer(self, run_id: str, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "run_id": run_id,
            "user_id": user_id,
            "paper_id": data.get("paper_id"),
            "expertise_level": data.get("expertise_level", "intermediate"),
            "use_latex": bool(data.get("use_latex", False)),
            "title": str(data.get("title") or "Research Explainer"),
            "storyboard": data.get("storyboard") or {},
            "manim_code": str(data.get("manim_code") or ""),
            "scene_class": str(data.get("scene_class") or "PaperExplainer"),
            "validation_status": str(data.get("validation_status") or "invalid"),
            "validation_errors": data.get("validation_errors") or [],
            "validation_warnings": data.get("validation_warnings") or [],
            "pipeline_methods": data.get("pipeline_methods") or {},
            "render_status": str(data.get("render_status") or "not_requested"),
            "duration_seconds": int(data.get("duration_seconds") or 0),
        }
        return self.client.table("run_explainers").insert(payload).execute().data[0]

    def update_explainer(
        self,
        run_id: str,
        explainer_id: str,
        user_id: str | None,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        allowed = {
            "title", "storyboard", "manim_code", "scene_class", "use_latex",
            "validation_status", "validation_errors", "validation_warnings",
            "pipeline_methods", "render_status", "render_error",
            "video_storage_path", "duration_seconds",
        }
        payload = {k: v for k, v in updates.items() if k in allowed}
        if not payload:
            return self.get_explainer(run_id, explainer_id, user_id)
        q = self.client.table("run_explainers").update(payload).eq("id", explainer_id).eq("run_id", run_id)
        if user_id is not None:
            q = q.eq("user_id", user_id)
        resp = q.execute()
        return resp.data[0] if resp.data else None

    def delete_explainer(self, run_id: str, explainer_id: str, user_id: str) -> dict[str, Any] | None:
        existing = self.get_explainer(run_id, explainer_id, user_id)
        if not existing:
            return None
        (
            self.client.table("run_explainers")
            .delete()
            .eq("id", explainer_id)
            .eq("run_id", run_id)
            .eq("user_id", user_id)
            .execute()
        )
        return existing


def create_default_store() -> ResearchStore:
    if backend_config.supabase_configured:
        return SupabaseStore()
    return InMemoryStore()
