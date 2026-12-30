"""
Shared caching layer for API responses and parsed texts.

Uses Postgres `public.cache_entries` (Supabase) when deployed and configured,
and falls back cleanly to local SQLite for offline development and unit tests.
Keys are hashed with namespace + workflow version so schema upgrades never serve
stale entries.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from llm.core.config import settings

logger = logging.getLogger(__name__)


def _make_key(namespace: str, *parts: str) -> str:
    """Create a deterministic, namespace- and version-scoped cache key."""
    raw = "|".join([settings.workflow_version, namespace, *(str(p) for p in parts)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _supabase_cache_enabled() -> bool:
    mode = os.getenv("CACHE_BACKEND", "auto").strip().lower()
    if mode == "sqlite":
        return False
    if mode == "supabase":
        return True
    return bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_ROLE_KEY"))


class Cache:
    """Key→JSON cache with TTL expiry backed by Supabase Postgres or SQLite."""

    TABLES = ("api_responses", "parsed_texts", "summaries", "papers")

    def __init__(self, db_path: str | None = None, backend: str | None = None):
        self.db_path = db_path or settings.cache_db_path
        self.ttl_seconds = settings.cache_ttl_hours * 3600
        if backend in ("sqlite", "supabase"):
            self.backend = backend
        elif db_path is not None:
            # Explicit db_path (e.g. unit tests) always uses SQLite
            self.backend = "sqlite"
        else:
            self.backend = "supabase" if _supabase_cache_enabled() else "sqlite"

        self._conn: sqlite3.Connection | None = None
        self._sb_client: Any = None
        if self.backend == "sqlite":
            self._init_db()

    # ── SQLite lifecycle ──────────────────────────────────────────────────

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
        return self._conn

    def _init_db(self) -> None:
        conn = self._get_conn()
        for table in self.TABLES:
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    key   TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    ts    REAL NOT NULL
                )
            """)
        conn.commit()

    # ── Supabase Postgres lifecycle ───────────────────────────────────────

    def _get_supabase(self) -> Any:
        if self._sb_client is None:
            from supabase import create_client

            self._sb_client = create_client(
                os.getenv("SUPABASE_URL", ""),
                os.getenv("SUPABASE_SERVICE_ROLE_KEY", ""),
            )
        return self._sb_client

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    # ── public API ────────────────────────────────────────────────────────

    def get(self, table: str, *key_parts: str) -> Any | None:
        """Return cached JSON value or None if missing / expired."""
        assert table in self.TABLES, f"Unknown table: {table}"
        key = _make_key(table, *key_parts)

        if self.backend == "supabase":
            try:
                now_iso = datetime.now(timezone.utc).isoformat()
                resp = (
                    self._get_supabase()
                    .table("cache_entries")
                    .select("value, expires_at")
                    .eq("cache_key", key)
                    .limit(1)
                    .execute()
                )
                if not resp.data:
                    return None
                row = resp.data[0]
                if row.get("expires_at") and row["expires_at"] < now_iso:
                    self._get_supabase().table("cache_entries").delete().eq("cache_key", key).execute()
                    return None
                return row.get("value")
            except Exception as exc:
                logger.warning("Supabase cache get failed (%s); treating as miss", exc)
                return None

        conn = self._get_conn()
        row = conn.execute(
            f"SELECT value, ts FROM {table} WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return None
        value_str, ts = row
        if time.time() - ts > self.ttl_seconds:
            conn.execute(f"DELETE FROM {table} WHERE key = ?", (key,))
            conn.commit()
            return None
        return json.loads(value_str)

    def set(self, table: str, value: Any, *key_parts: str) -> None:
        """Store a JSON-serializable value."""
        assert table in self.TABLES, f"Unknown table: {table}"
        key = _make_key(table, *key_parts)

        if self.backend == "supabase":
            try:
                expires_at = (
                    datetime.now(timezone.utc) + timedelta(seconds=self.ttl_seconds)
                ).isoformat()
                payload = json.loads(json.dumps(value, default=str))
                self._get_supabase().table("cache_entries").upsert(
                    {
                        "cache_key": key,
                        "namespace": table,
                        "value": payload,
                        "expires_at": expires_at,
                    },
                    on_conflict="cache_key",
                ).execute()
            except Exception as exc:
                logger.warning("Supabase cache set failed (%s); continuing uncached", exc)
            return

        conn = self._get_conn()
        conn.execute(
            f"INSERT OR REPLACE INTO {table} (key, value, ts) VALUES (?, ?, ?)",
            (key, json.dumps(value, default=str), time.time()),
        )
        conn.commit()

    def clear_expired(self) -> int:
        """Delete all expired rows. Returns count deleted."""
        if self.backend == "supabase":
            try:
                now_iso = datetime.now(timezone.utc).isoformat()
                resp = (
                    self._get_supabase()
                    .table("cache_entries")
                    .delete()
                    .lt("expires_at", now_iso)
                    .execute()
                )
                return len(resp.data or [])
            except Exception as exc:
                logger.warning("Supabase cache cleanup failed (%s)", exc)
                return 0

        cutoff = time.time() - self.ttl_seconds
        conn = self._get_conn()
        total = 0
        for table in self.TABLES:
            cur = conn.execute(f"DELETE FROM {table} WHERE ts < ?", (cutoff,))
            total += cur.rowcount
        conn.commit()
        return total


# Module-level singleton
cache = Cache()
