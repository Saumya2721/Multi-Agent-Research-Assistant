"""Unit tests validating the supabase/ Postgres migration structure."""

from __future__ import annotations

import unittest
from pathlib import Path


class TestSupabaseMigration(unittest.TestCase):
    def test_initial_schema_contains_required_tables_and_rls(self) -> None:
        sql_path = Path("supabase/migrations/20261216000001_initial_schema.sql")
        self.assertTrue(sql_path.exists(), "Migration file must exist")
        sql = sql_path.read_text(encoding="utf-8")

        expected_tables = [
            "public.research_runs",
            "public.run_attempts",
            "public.run_sources",
            "public.run_reports",
            "public.chat_messages",
            "public.job_outbox",
            "public.cache_entries",
        ]
        for table in expected_tables:
            self.assertIn(f"create table if not exists {table}", sql)
            self.assertIn(f"alter table {table} enable row level security", sql)

        self.assertIn("auth.uid() = user_id", sql)
        self.assertIn("idx_research_runs_user_idempotency", sql)


if __name__ == "__main__":
    unittest.main()
