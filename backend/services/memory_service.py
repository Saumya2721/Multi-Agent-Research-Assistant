"""Long-term agent memory persistence, Jaccard deduplication, and background auto-extraction."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any, Protocol
from uuid import uuid4

from backend.core.config import backend_config
from llm.memory.extractor import ALLOWED_MEMORY_KINDS, extract_memories_from_turn

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-z0-9]+")
JACCARD_DEDUP_THRESHOLD = 0.80


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_memory_text(text: str) -> str:
    return " ".join(_WORD_RE.findall((text or "").lower()))


def jaccard_similarity(a: str, b: str) -> float:
    sa = set(_WORD_RE.findall((a or "").lower()))
    sb = set(_WORD_RE.findall((b or "").lower()))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def find_duplicate_memory(content: str, existing: list[dict[str, Any]], threshold: float = JACCARD_DEDUP_THRESHOLD) -> dict[str, Any] | None:
    norm = normalize_memory_text(content)
    if not norm:
        return None
    for row in existing:
        other = str(row.get("content", ""))
        if normalize_memory_text(other) == norm:
            return row
        if jaccard_similarity(content, other) >= threshold:
            return row
    return None


class MemoryService(Protocol):
    def list_memories(
        self,
        user_id: str,
        kind: str | None = None,
        run_id: str | None = None,
        include_disabled: bool = True,
    ) -> list[dict[str, Any]]: ...
    def create_memory(
        self,
        user_id: str,
        kind: str,
        content: str,
        importance: float = 0.8,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        deduplicate: bool = True,
    ) -> tuple[dict[str, Any], bool]: ...
    def update_memory(self, memory_id: str, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None: ...
    def delete_memory(self, memory_id: str, user_id: str) -> bool: ...
    def export_memories(self, user_id: str) -> dict[str, Any]: ...
    def get_active_memory_texts(self, user_id: str, run_id: str | None = None, limit: int = 8) -> list[str]: ...
    def extract_and_store_turn(
        self,
        user_id: str,
        run_id: str,
        thread_id: str,
        user_message: str,
        assistant_message: str,
        topic: str = "",
        model: str | None = None,
    ) -> list[dict[str, Any]]: ...
    def schedule_extraction(
        self,
        background_tasks: Any,
        user_id: str,
        run_id: str,
        thread_id: str,
        user_message: str,
        assistant_message: str,
        topic: str = "",
        model: str | None = None,
    ) -> None: ...


class _MemoryHookMixin:
    def get_active_memory_texts(self, user_id: str, run_id: str | None = None, limit: int = 8) -> list[str]:
        try:
            rows = self.list_memories(user_id=user_id, include_disabled=False)
        except Exception as exc:
            logger.warning("Failed to load long-term memories for user=%s: %s", user_id, exc)
            return []
        # Prefer global memories + memories matching the current run
        scored = [
            r for r in rows
            if r.get("is_active", True) and (r.get("run_id") is None or r.get("run_id") == run_id)
        ]
        scored.sort(
            key=lambda r: (
                1 if (run_id and r.get("run_id") == run_id) else 0,
                float(r.get("importance", 0.0)),
                str(r.get("created_at", "")),
            ),
            reverse=True,
        )
        chosen = scored[:limit]
        self._touch_accessed([r["id"] for r in chosen], user_id)
        return [str(r["content"]) for r in chosen if r.get("content")]

    def extract_and_store_turn(
        self,
        user_id: str,
        run_id: str,
        thread_id: str,
        user_message: str,
        assistant_message: str,
        topic: str = "",
        model: str | None = None,
    ) -> list[dict[str, Any]]:
        try:
            candidates = extract_memories_from_turn(
                user_message=user_message,
                assistant_message=assistant_message,
                topic=topic,
                model=model,
                importance_threshold=backend_config.memory_importance_threshold,
            )
            saved: list[dict[str, Any]] = []
            for cand in candidates:
                meta = {
                    **cand.metadata,
                    "source": "auto_extracted",
                    "source_thread_id": thread_id,
                    "source_run_id": run_id,
                }
                # Preferences are global (run_id=None); decisions/facts tie to run_id unless general
                target_run_id = None if cand.kind == "preference" else run_id
                try:
                    row, created = self.create_memory(
                        user_id=user_id,
                        kind=cand.kind,
                        content=cand.content,
                        importance=cand.importance,
                        run_id=target_run_id,
                        metadata=meta,
                        deduplicate=True,
                    )
                    if created:
                        saved.append(row)
                except ValueError as limit_exc:
                    logger.info("Skipping auto-extracted memory for user=%s: %s", user_id, limit_exc)
                    break
            return saved
        except Exception as exc:
            logger.warning("Background memory extraction failed for user=%s: %s", user_id, exc)
            return []

    def schedule_extraction(
        self,
        background_tasks: Any,
        user_id: str,
        run_id: str,
        thread_id: str,
        user_message: str,
        assistant_message: str,
        topic: str = "",
        model: str | None = None,
    ) -> None:
        if background_tasks is None:
            return
        background_tasks.add_task(
            self.extract_and_store_turn,
            user_id=user_id,
            run_id=run_id,
            thread_id=thread_id,
            user_message=user_message,
            assistant_message=assistant_message,
            topic=topic,
            model=model,
        )


class InMemoryMemoryService(_MemoryHookMixin):
    """In-memory long-term memory service for tests and local dev."""

    def __init__(self, per_user_limit: int | None = None) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.per_user_limit = per_user_limit if per_user_limit is not None else backend_config.memory_per_user_limit

    def _touch_accessed(self, ids: list[str], user_id: str) -> None:
        now = _utcnow_iso()
        for mid in ids:
            row = self.rows.get(mid)
            if row and row["user_id"] == user_id:
                row["last_accessed_at"] = now

    def list_memories(
        self,
        user_id: str,
        kind: str | None = None,
        run_id: str | None = None,
        include_disabled: bool = True,
    ) -> list[dict[str, Any]]:
        items = [dict(r) for r in self.rows.values() if r["user_id"] == user_id]
        if not include_disabled:
            items = [r for r in items if r.get("is_active", True)]
        if kind and kind in ALLOWED_MEMORY_KINDS:
            items = [r for r in items if r.get("kind") == kind]
        if run_id:
            items = [r for r in items if r.get("run_id") == run_id]
        items.sort(key=lambda r: (bool(r.get("is_active", True)), float(r.get("importance", 0.0)), r["created_at"]), reverse=True)
        return items

    def create_memory(
        self,
        user_id: str,
        kind: str,
        content: str,
        importance: float = 0.8,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        deduplicate: bool = True,
    ) -> tuple[dict[str, Any], bool]:
        existing = [r for r in self.rows.values() if r["user_id"] == user_id]
        if deduplicate:
            dup = find_duplicate_memory(content, existing)
            if dup is not None:
                return dict(dup), False
        if len(existing) >= self.per_user_limit:
            raise ValueError(f"Memory limit reached ({self.per_user_limit}). Delete old memories first.")

        now = _utcnow_iso()
        mid = str(uuid4())
        row = {
            "id": mid,
            "user_id": user_id,
            "run_id": run_id,
            "kind": kind if kind in ALLOWED_MEMORY_KINDS else "fact",
            "content": content.strip(),
            "importance": round(max(0.0, min(1.0, float(importance))), 4),
            "is_active": True,
            "disabled_at": None,
            "last_accessed_at": now,
            "metadata": dict(metadata or {"source": "manual"}),
            "created_at": now,
            "updated_at": now,
        }
        self.rows[mid] = row
        return dict(row), True

    def update_memory(self, memory_id: str, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        row = self.rows.get(memory_id)
        if not row or row["user_id"] != user_id:
            return None
        now = _utcnow_iso()
        if updates.get("kind") in ALLOWED_MEMORY_KINDS:
            row["kind"] = updates["kind"]
        if "content" in updates and updates["content"] is not None:
            row["content"] = str(updates["content"]).strip()
        if "importance" in updates and updates["importance"] is not None:
            row["importance"] = round(max(0.0, min(1.0, float(updates["importance"]))), 4)
        if "is_active" in updates and updates["is_active"] is not None:
            active = bool(updates["is_active"])
            row["is_active"] = active
            row["disabled_at"] = None if active else now
        row["updated_at"] = now
        return dict(row)

    def delete_memory(self, memory_id: str, user_id: str) -> bool:
        row = self.rows.get(memory_id)
        if not row or row["user_id"] != user_id:
            return False
        self.rows.pop(memory_id, None)
        return True

    def export_memories(self, user_id: str) -> dict[str, Any]:
        items = self.list_memories(user_id=user_id, include_disabled=True)
        return {
            "exported_at": _utcnow_iso(),
            "user_id": user_id,
            "count": len(items),
            "memories": items,
        }


class SupabaseMemoryService(_MemoryHookMixin):
    """Production long-term memory service backed by Supabase public.agent_memories."""

    def __init__(self, per_user_limit: int | None = None) -> None:
        from supabase import create_client

        self.client = create_client(
            backend_config.supabase_url,
            backend_config.supabase_service_role_key,
        )
        self.per_user_limit = per_user_limit if per_user_limit is not None else backend_config.memory_per_user_limit

    def _touch_accessed(self, ids: list[str], user_id: str) -> None:
        if not ids:
            return
        try:
            (
                self.client.table("agent_memories")
                .update({"last_accessed_at": _utcnow_iso()})
                .eq("user_id", user_id)
                .in_("id", ids)
                .execute()
            )
        except Exception as exc:
            logger.debug("Failed to bump last_accessed_at: %s", exc)

    def list_memories(
        self,
        user_id: str,
        kind: str | None = None,
        run_id: str | None = None,
        include_disabled: bool = True,
    ) -> list[dict[str, Any]]:
        q = self.client.table("agent_memories").select("*").eq("user_id", user_id)
        if not include_disabled:
            q = q.eq("is_active", True)
        if kind and kind in ALLOWED_MEMORY_KINDS:
            q = q.eq("kind", kind)
        if run_id:
            q = q.eq("run_id", run_id)
        resp = (
            q.order("is_active", desc=True)
            .order("importance", desc=True)
            .order("created_at", desc=True)
            .execute()
        )
        return resp.data or []

    def create_memory(
        self,
        user_id: str,
        kind: str,
        content: str,
        importance: float = 0.8,
        run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        deduplicate: bool = True,
    ) -> tuple[dict[str, Any], bool]:
        existing = self.list_memories(user_id=user_id, include_disabled=True)
        if deduplicate:
            dup = find_duplicate_memory(content, existing)
            if dup is not None:
                return dup, False
        if len(existing) >= self.per_user_limit:
            raise ValueError(f"Memory limit reached ({self.per_user_limit}). Delete old memories first.")

        payload = {
            "user_id": user_id,
            "run_id": run_id,
            "kind": kind if kind in ALLOWED_MEMORY_KINDS else "fact",
            "content": content.strip(),
            "importance": round(max(0.0, min(1.0, float(importance))), 4),
            "is_active": True,
            "metadata": dict(metadata or {"source": "manual"}),
        }
        resp = self.client.table("agent_memories").insert(payload).execute()
        return resp.data[0], True

    def update_memory(self, memory_id: str, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        payload: dict[str, Any] = {}
        if updates.get("kind") in ALLOWED_MEMORY_KINDS:
            payload["kind"] = updates["kind"]
        if "content" in updates and updates["content"] is not None:
            payload["content"] = str(updates["content"]).strip()
        if "importance" in updates and updates["importance"] is not None:
            payload["importance"] = round(max(0.0, min(1.0, float(updates["importance"]))), 4)
        if "is_active" in updates and updates["is_active"] is not None:
            active = bool(updates["is_active"])
            payload["is_active"] = active
            payload["disabled_at"] = None if active else _utcnow_iso()
        if not payload:
            rows = self.list_memories(user_id=user_id, include_disabled=True)
            return next((r for r in rows if r["id"] == memory_id), None)
        resp = (
            self.client.table("agent_memories")
            .update(payload)
            .eq("id", memory_id)
            .eq("user_id", user_id)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def delete_memory(self, memory_id: str, user_id: str) -> bool:
        resp = (
            self.client.table("agent_memories")
            .delete()
            .eq("id", memory_id)
            .eq("user_id", user_id)
            .execute()
        )
        return bool(resp.data)

    def export_memories(self, user_id: str) -> dict[str, Any]:
        items = self.list_memories(user_id=user_id, include_disabled=True)
        return {
            "exported_at": _utcnow_iso(),
            "user_id": user_id,
            "count": len(items),
            "memories": items,
        }


def create_default_memory_service() -> MemoryService:
    if backend_config.supabase_configured:
        return SupabaseMemoryService()
    return InMemoryMemoryService()
