"""Targeted regression tests for repository-audit.md & additional findings."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

from fastapi import Request
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.core.config import backend_config
from backend.core.rate_limit import _client_ip, clear_rate_limit_buckets
from backend.jobs.scheduler import run_scheduler_tick
from backend.jobs.worker import process_run
from backend.services.auth_service import InMemoryAuthService
from backend.services.knowledge_service import InMemoryKnowledgeService
from backend.services.store import InMemoryStore


class FakeQueue:
    def __init__(self) -> None:
        self.jobs: list[dict] = []

    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        self.jobs.append(payload)


class TestBackendAuditFixes(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limit_buckets()
        self.store = InMemoryStore()
        self.auth = InMemoryAuthService()
        self.ks = InMemoryKnowledgeService()
        self.queue = FakeQueue()
        self.app = create_app(
            store=self.store,
            queue=self.queue,
            auth_service=self.auth,
            knowledge_service=self.ks,
        )
        self.user = AuthenticatedUser(id="u1", email="u1@example.com", email_verified=True)
        self.app.dependency_overrides[get_current_user] = lambda: self.user
        self.client = TestClient(self.app)

    def test_idempotent_run_allowed_at_quota(self) -> None:
        first = self.client.post("/runs", json={"topic": "Transformers", "idempotency_key": "idem-1"})
        self.assertEqual(first.status_code, 202)
        run_id = first.json()["id"]

        with patch.object(backend_config, "max_runs_per_user_hour", 1):
            retry = self.client.post("/runs", json={"topic": "Transformers", "idempotency_key": "idem-1"})
            self.assertEqual(retry.status_code, 202)
            self.assertEqual(retry.json()["id"], run_id)

            distinct = self.client.post("/runs", json={"topic": "Other", "idempotency_key": "idem-2"})
            self.assertEqual(distinct.status_code, 429)

    def test_retry_run_rejects_running_or_succeeded(self) -> None:
        run, _ = self.store.create_run_with_outbox("u1", "Topic", {}, None)
        self.assertIsNone(self.store.retry_run(run["id"], "u1"))
        run["status"] = "running"
        self.assertIsNone(self.store.retry_run(run["id"], "u1"))
        run["status"] = "succeeded"
        self.assertIsNone(self.store.retry_run(run["id"], "u1"))
        run["status"] = "failed"
        retried = self.store.retry_run(run["id"], "u1")
        self.assertIsNotNone(retried)
        self.assertEqual(retried["status"], "queued")

    def test_rate_limit_ignores_spoofed_xff_by_default(self) -> None:
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/auth/signin",
            "headers": [(b"x-forwarded-for", b"203.0.113.99")],
            "client": ("10.0.0.5", 12345),
        }
        req = Request(scope)
        with patch.object(backend_config, "trust_proxy_headers", False):
            self.assertEqual(_client_ip(req), "10.0.0.5")
        with patch.object(backend_config, "trust_proxy_headers", True):
            self.assertEqual(_client_ip(req), "203.0.113.99")

    def test_admin_settings_persisted_in_store_and_used_by_scheduler(self) -> None:
        self.store.update_app_settings(default_max_papers=2, max_papers_limit=2)
        obj = self.ks.create_objective(
            user_id="u1",
            data={
                "title": "Test",
                "question": "Latest RAG advances",
                "cadence": "daily",
                "max_papers": 10,
            },
        )
        # Force due
        self.ks.objectives[obj["id"]]["next_run_at"] = "2020-01-01T00:00:00+00:00"
        scheduled = run_scheduler_tick(self.store, self.ks, self.queue, holder_id="w1")
        self.assertEqual(len(scheduled), 1)
        run = self.store.get_run(scheduled[0])
        self.assertEqual(run["options"]["max_papers"], 2)

    def test_worker_releases_attempt_when_run_missing(self) -> None:
        run, _ = self.store.create_run_with_outbox("u1", "Vanishing", {}, None)
        orig_get = self.store.get_run

        def _vanish(run_id: str, user_id: str | None = None):
            # Let claim_attempt see the run once, then simulate deletion
            if len(self.store.attempts) == 0:
                return orig_get(run_id, user_id)
            return None

        with patch.object(self.store, "get_run", side_effect=_vanish):
            process_run(run["id"], self.store, worker_id="w1")
        self.assertEqual(len(self.store.attempts), 1)
        attempt = next(iter(self.store.attempts.values()))
        self.assertEqual(attempt["status"], "failed")

    def test_email_verified_prefers_db_profile_over_jwt_flag(self) -> None:
        def _fake_unverified_profile_user(request: Request):
            request.state.profile = {"id": "u1", "role": "user", "email_verified": False, "suspended_at": None}
            return AuthenticatedUser(id="u1", email="u1@example.com", email_verified=True)

        self.app.dependency_overrides[get_current_user] = _fake_unverified_profile_user
        with patch.object(backend_config, "require_verified_email", True):
            res = self.client.post("/runs", json={"topic": "Blocked unverified"})
            self.assertEqual(res.status_code, 403)

    def test_atomic_jobs_migration_defines_rpcs_and_app_settings(self) -> None:
        sql_path = (
            Path(__file__).resolve().parents[2]
            / "supabase"
            / "migrations"
            / "20261231000003_atomic_jobs_and_settings.sql"
        )
        sql = sql_path.read_text(encoding="utf-8")
        for needle in (
            "create table if not exists public.app_settings",
            "create or replace function public.create_run_with_outbox_tx",
            "create or replace function public.retry_run_tx",
            "create or replace function public.claim_attempt_tx",
            "create or replace function public.reclaim_stalled_attempts_tx",
            "to service_role;",
        ):
            self.assertIn(needle, sql)

    def test_upload_paper_not_exposed_in_run_detail_options(self) -> None:
        paper = {"paper_id": "upload:xyz", "title": "Secret PDF", "full_text": "HUGE TEXT BODY " * 1000}
        run, _ = self.store.create_run_with_outbox(
            "u1",
            "PDF Topic",
            {"source": "user_upload", "uploaded_paper": paper},
            None,
            upload_paper=paper,
        )
        self.assertNotIn("uploaded_paper", run["options"])
        self.assertEqual(self.store.get_upload_payload(run["id"])["paper_id"], "upload:xyz")
        res = self.client.get(f"/runs/{run['id']}")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("uploaded_paper", res.json()["options"])

    def test_concurrent_quota_enforced_atomically(self) -> None:
        with patch.object(backend_config, "max_runs_per_user_hour", 2):
            def _post(idx: int) -> int:
                return self.client.post("/runs", json={"topic": f"Topic {idx}"}).status_code

            with ThreadPoolExecutor(max_workers=6) as pool:
                codes = list(pool.map(_post, range(6)))
            self.assertEqual(codes.count(202), 2)
            self.assertEqual(codes.count(429), 4)

    def test_in_memory_knowledge_never_touches_external_network(self) -> None:
        with patch.object(backend_config, "enable_gmail_alerts", True), patch.object(
            backend_config, "gmail_sender_email", "a@example.com"
        ), patch.object(backend_config, "gmail_client_id", "cid"), patch.object(
            backend_config, "gmail_client_secret", "csec"
        ), patch.object(backend_config, "gmail_refresh_token", "rtok"), patch(
            "backend.services.notifications.requests.post", side_effect=AssertionError("HTTP forbidden")
        ), patch(
            "backend.services.notifications._get_supabase_client", side_effect=AssertionError("Supabase forbidden")
        ):
            ks = InMemoryKnowledgeService()
            sent = ks.dispatcher.dispatch("u1", {"id": "up1", "should_notify": True, "summary": "Test"})
            self.assertEqual(sent, ["in_app"])


if __name__ == "__main__":
    unittest.main()
