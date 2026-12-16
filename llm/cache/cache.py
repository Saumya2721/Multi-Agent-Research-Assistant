"""
SQLite caching layer for API responses, parsed texts, summaries, and fully-processed papers.
Avoids re-fetching on repeated topics / paper IDs.
"""

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from llm.core.config import settings


def _make_key(*parts: str) -> str:
    """Create a deterministic cache key from one or more string parts."""
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode()).hexdigest()


class Cache:
    """Simple SQLite-backed key→JSON cache with TTL expiry."""

    TABLES = ("api_responses", "parsed_texts", "summaries", "papers")

    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or settings.cache_db_path
        self.ttl_seconds = settings.cache_ttl_hours * 3600
        self._conn: sqlite3.Connection | None = None
        self._init_db()

    # ── lifecycle ─────────────────────────────────────────────────────────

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

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    # ── public API ────────────────────────────────────────────────────────

    def get(self, table: str, *key_parts: str) -> Any | None:
        """Return cached JSON value or None if missing / expired."""
        assert table in self.TABLES, f"Unknown table: {table}"
        key = _make_key(*key_parts)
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
        key = _make_key(*key_parts)
        conn = self._get_conn()
        conn.execute(
            f"INSERT OR REPLACE INTO {table} (key, value, ts) VALUES (?, ?, ?)",
            (key, json.dumps(value, default=str), time.time()),
        )
        conn.commit()

    def clear_expired(self) -> int:
        """Delete all expired rows across all tables. Returns count deleted."""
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
