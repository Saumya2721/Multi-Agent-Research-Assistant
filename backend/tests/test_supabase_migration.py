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

    def test_sprint1_migration_adds_coverage_claims_and_atomic_rpc(self) -> None:
        sql_path = Path("supabase/migrations/20261229000001_sprint1_coverage_and_claims.sql")
        self.assertTrue(sql_path.exists(), "Sprint 1 migration file must exist")
        sql = sql_path.read_text(encoding="utf-8")

        for col in (
            "branch_statuses",
            "workflow_version",
            "telemetry",
            "rag_skip_reason",
            "source_coverage",
            "evidence_spans",
            "claims",
            "structured_synthesis",
            "claim_verification_summary",
            "search_scope",
        ):
            self.assertIn(col, sql)
        self.assertIn("create or replace function public.save_run_results_tx", sql)
        self.assertIn("grant execute on function public.save_run_results_tx", sql)

    def test_pgvector_rag_migration_creates_table_rls_and_rpc(self) -> None:
        sql_path = Path("supabase/migrations/20261229000002_pgvector_rag.sql")
        self.assertTrue(sql_path.exists(), "pgvector migration file must exist")
        sql = sql_path.read_text(encoding="utf-8")

        self.assertIn("create extension if not exists vector", sql)
        self.assertIn("create table if not exists public.rag_chunks", sql)
        self.assertIn("embedding vector(384)", sql)
        self.assertIn("alter table public.rag_chunks enable row level security", sql)
        self.assertIn("create or replace function public.match_rag_chunks", sql)
        self.assertIn("grant execute on function public.match_rag_chunks", sql)

    def test_auth_profiles_migration_creates_users_table_trigger_and_rls(self) -> None:
        sql_path = Path("supabase/migrations/20261229000003_auth_profiles.sql")
        self.assertTrue(sql_path.exists(), "Auth profiles migration file must exist")
        sql = sql_path.read_text(encoding="utf-8")

        self.assertIn("create table if not exists public.profiles", sql)
        self.assertIn("idx_profiles_username_lower", sql)
        self.assertIn("handle_auth_user_sync", sql)
        self.assertIn("on_auth_user_created", sql)
        self.assertIn("alter table public.profiles enable row level security", sql)
        self.assertIn("auth.uid() = id", sql)

    def test_auth_hardening_migration_adds_suspension_and_column_grants(self) -> None:
        sql_path = Path("supabase/migrations/20261229000004_auth_hardening.sql")
        self.assertTrue(sql_path.exists(), "Auth hardening migration file must exist")
        sql = sql_path.read_text(encoding="utf-8")

        self.assertIn("suspended_at timestamptz", sql)
        self.assertIn("revoke all on public.profiles from anon, authenticated", sql)
        self.assertIn("grant update (username, avatar_url) on public.profiles to authenticated", sql)

    def test_dashboard_threads_memory_migration(self) -> None:
        sql_path = Path("supabase/migrations/20261230000001_dashboard_threads_memory.sql")
        self.assertTrue(sql_path.exists(), "Dashboard/threads/memory migration must exist")
        sql = sql_path.read_text(encoding="utf-8")

        for expected in (
            "pg_trgm",
            "is_pinned",
            "is_archived",
            "paper_count",
            "create table if not exists public.chat_threads",
            "deleted_at timestamptz",
            "create table if not exists public.agent_memories",
            "agent_memories_gdpr_export",
            "is_admin_user()",
        ):
            self.assertIn(expected, sql)


if __name__ == "__main__":
    unittest.main()
