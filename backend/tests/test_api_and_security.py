"""Automated tests for FastAPI, multi-user isolation, worker, SSRF guard, and Jev fallbacks."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.jobs.worker import process_run, reclaim_stalled_once, sweep_outbox_once
from backend.services.auth_service import InMemoryAuthService
from backend.services.store import InMemoryStore
from llm.agents.fulltext import _is_safe_public_url
from llm.providers.jev import JevDecisionClient
from llm.rag.indexer import build_collection_name


class FakeQueue:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        self.items.append(payload)


class TestBackendAndSecurity(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryStore()
        self.queue = FakeQueue()
        self.app = create_app(store=self.store, queue=self.queue, auth_service=InMemoryAuthService())
        self.current_user = AuthenticatedUser(id="user-a", email="a@example.com")
        self.app.dependency_overrides[get_current_user] = lambda: self.current_user
        self.client = TestClient(self.app)

    def test_health_and_ready(self) -> None:
        self.assertEqual(self.client.get("/healthz").status_code, 200)
        self.assertEqual(self.client.get("/readyz").status_code, 200)

    def test_create_run_idempotency_and_user_isolation(self) -> None:
        res1 = self.client.post(
            "/runs",
            json={"topic": "Graph Neural Networks", "max_papers": 5, "idempotency_key": "k1"},
        )
        self.assertEqual(res1.status_code, 202)
        run_id = res1.json()["id"]
        self.assertEqual(len(self.queue.items), 1)

        # Duplicate idempotency key does not enqueue a second job
        res2 = self.client.post(
            "/runs",
            json={"topic": "Graph Neural Networks", "max_papers": 5, "idempotency_key": "k1"},
        )
        self.assertEqual(res2.status_code, 202)
        self.assertEqual(res2.json()["id"], run_id)
        self.assertEqual(len(self.queue.items), 1)

        # Switch to User B with same topic: cannot see User A's run
        self.current_user = AuthenticatedUser(id="user-b", email="b@example.com")
        self.assertEqual(self.client.get(f"/runs/{run_id}").status_code, 404)
        self.assertEqual(self.client.get(f"/runs/{run_id}/report").status_code, 404)
        self.assertEqual(self.client.get(f"/runs/{run_id}/messages").status_code, 404)
        self.assertEqual(self.client.delete(f"/runs/{run_id}").status_code, 404)

    def test_worker_persists_report_when_rag_skipped_and_chat_gated(self) -> None:
        res = self.client.post("/runs", json={"topic": "RAG Systems", "max_papers": 4})
        run_id = res.json()["id"]

        fake_steps = [
            {"generate_queries": {"status": "queries_generated", "search_queries": ["RAG Systems"]}},
            {
                "index_papers_rag": {
                    "status": "rag_skipped",
                    "rag_indexed": False,
                    "rag_status": "skipped",
                    "rag_skip_reason": "HF_API_KEY not set.",
                    "rag_chunk_count": 0,
                    "branch_statuses": {"rag_indexing": "skipped"},
                }
            },
            {
                "format_output": {
                    "status": "complete",
                    "synthesis": "Cross-paper synthesis.",
                    "formatted_output": "# RAG Systems\n\nSynthesis.",
                    "papers_completed": [
                        {
                            "paper_id": "p1",
                            "title": "Paper One",
                            "authors": ["Alice"],
                            "year": 2024,
                            "source": "arxiv",
                            "abstract_only": False,
                            "summary": {"tldr": "Summary"},
                            "quotes": [{"quote": "Exact quote", "section": "Intro"}],
                            "citation_string": "Alice (2024). Paper One.",
                        }
                    ],
                }
            },
        ]

        with patch("backend.jobs.worker.stream_research", return_value=iter(fake_steps)):
            process_run(run_id, self.store, worker_id="test-worker")

        run = self.client.get(f"/runs/{run_id}").json()
        self.assertEqual(run["status"], "succeeded")
        self.assertEqual(run["rag_status"], "skipped")

        # Report and Markdown download still succeed
        rep = self.client.get(f"/runs/{run_id}/report")
        self.assertEqual(rep.status_code, 200)
        self.assertEqual(rep.json()["synthesis"], "Cross-paper synthesis.")
        md = self.client.get(f"/runs/{run_id}/report?format=markdown")
        self.assertEqual(md.status_code, 200)
        self.assertIn("# RAG Systems", md.text)

        # Chat returns 409 because RAG is not indexed
        chat_res = self.client.post(f"/runs/{run_id}/chat", json={"question": "What did Paper One find?"})
        self.assertEqual(chat_res.status_code, 409)

    def test_worker_marks_rag_failed_on_real_error_while_preserving_report(self) -> None:
        res = self.client.post("/runs", json={"topic": "Diffusion Models", "max_papers": 4})
        run_id = res.json()["id"]

        fake_steps = [
            {
                "index_papers_rag": {
                    "status": "rag_error",
                    "rag_indexed": False,
                    "rag_status": "failed",
                    "rag_chunk_count": 0,
                    "branch_statuses": {"rag_indexing": "failed"},
                    "errors": ["RAG indexing failed: HF timeout"],
                }
            },
            {
                "format_output": {
                    "status": "complete",
                    "synthesis": "Diffusion synthesis.",
                    "formatted_output": "# Diffusion Models",
                    "papers_completed": [],
                }
            },
        ]

        with patch("backend.jobs.worker.stream_research", return_value=iter(fake_steps)):
            process_run(run_id, self.store, worker_id="test-worker")

        run = self.client.get(f"/runs/{run_id}").json()
        self.assertEqual(run["status"], "succeeded")
        self.assertEqual(run["rag_status"], "failed")
        self.assertEqual(self.client.get(f"/runs/{run_id}/report").status_code, 200)
        self.assertEqual(
            self.client.post(f"/runs/{run_id}/chat", json={"question": "Tell me more"}).status_code,
            409,
        )

    def test_ssrf_guard_and_collection_scoping_and_jev_fallback(self) -> None:
        self.assertFalse(_is_safe_public_url("http://127.0.0.1/secret.pdf"))
        self.assertFalse(_is_safe_public_url("http://169.254.169.254/latest/meta-data"))
        self.assertFalse(_is_safe_public_url("file:///etc/passwd"))
        self.assertEqual(build_collection_name("Same Topic", run_id="abc-123"), "run_abc-123")

        jev = JevDecisionClient(api_key="")
        self.assertIsNone(jev.generate_queries("RAG", 3))
        self.assertFalse(jev.should_broaden("RAG", paper_count=3, retry_count=0, max_retries=1))
        self.assertTrue(jev.should_broaden("RAG", paper_count=1, retry_count=0, max_retries=1))
        self.assertEqual(jev.route_followup_intent("Why?", "RAG")["intent"], "rag_lookup")

    def test_claim_attempt_blocks_duplicate_delivery_with_active_lease(self) -> None:
        res = self.client.post("/runs", json={"topic": "Lease Test", "max_papers": 4})
        run_id = res.json()["id"]

        first = self.store.claim_attempt(run_id, worker_id="w1", lease_seconds=300)
        self.assertIsNotNone(first)
        duplicate = self.store.claim_attempt(run_id, worker_id="w2", lease_seconds=300)
        self.assertIsNone(duplicate)

    def test_reclaim_stalled_attempts_and_outbox_sweeper(self) -> None:
        res = self.client.post("/runs", json={"topic": "Recovery Test", "max_papers": 4})
        run_id = res.json()["id"]
        attempt = self.store.claim_attempt(run_id, worker_id="w1", lease_seconds=300)
        # Force lease expiration in the past
        self.store.attempts[attempt["id"]]["lease_expires_at"] = "2000-01-01T00:00:00+00:00"

        requeued = reclaim_stalled_once(self.store, self.queue)
        self.assertEqual(requeued, [run_id])
        self.assertEqual(self.store.runs[run_id]["status"], "queued")
        self.assertEqual(self.store.attempts[attempt["id"]]["status"], "stalled")
        self.assertEqual(len(self.queue.items), 2)

        # Sweeping again does not re-dispatch already dispatched items
        self.assertEqual(sweep_outbox_once(self.store, self.queue), 0)

    def test_retry_run_enforces_max_attempts_and_uses_outbox(self) -> None:
        res = self.client.post("/runs", json={"topic": "Retry Cap", "max_papers": 4})
        run_id = res.json()["id"]
        att = self.store.claim_attempt(run_id, worker_id="w1", lease_seconds=300)
        self.store.fail_attempt(run_id, att["id"], "boom")

        ok_retry = self.client.post(f"/runs/{run_id}/retry")
        self.assertEqual(ok_retry.status_code, 202)
        self.assertEqual(len(self.queue.items), 2)

        # Exhaust attempts
        self.store.runs[run_id]["status"] = "failed"
        self.store.runs[run_id]["attempt_count"] = 3
        blocked = self.client.post(f"/runs/{run_id}/retry")
        self.assertEqual(blocked.status_code, 409)

    def test_worker_persists_coverage_claims_and_telemetry(self) -> None:
        res = self.client.post("/runs", json={"topic": "Claims Persist", "max_papers": 4})
        run_id = res.json()["id"]
        fake_steps = [
            {
                "verify_claims": {
                    "status": "claims_verified",
                    "claim_verification_summary": {"total": 1, "supported": 1},
                    "branch_statuses": {"claim_verifier": "completed"},
                }
            },
            {
                "index_papers_rag": {
                    "status": "rag_skipped",
                    "rag_status": "skipped",
                    "rag_skip_reason": "Keys missing",
                    "rag_indexed": False,
                    "branch_statuses": {"rag_indexing": "skipped"},
                }
            },
            {
                "format_output": {
                    "status": "complete",
                    "synthesis": "Synth.",
                    "structured_synthesis": {
                        "summary_paragraph": "Synth.",
                        "disagreements": ["Divergent results."],
                    },
                    "formatted_output": "# Claims Persist",
                    "papers_completed": [
                        {
                            "paper_id": "p1",
                            "title": "Paper",
                            "source": "arxiv",
                            "abstract_only": False,
                            "source_coverage": {"status": "partial_full_text", "truncated": True},
                            "claims": [{"claim_id": "cl_1", "claim_text": "Claim one", "verification_status": "supported"}],
                            "evidence_spans": [{"span_id": "ev_1", "text": "Quote"}],
                        }
                    ],
                }
            },
        ]
        with patch("backend.jobs.worker.stream_research", return_value=iter(fake_steps)):
            process_run(run_id, self.store, worker_id="test-worker")

        run_data = self.client.get(f"/runs/{run_id}").json()
        self.assertEqual(run_data["rag_status"], "skipped")
        self.assertEqual(run_data["rag_skip_reason"], "Keys missing")
        self.assertIn("total_duration_ms", run_data["telemetry"])

        rep_data = self.client.get(f"/runs/{run_id}/report").json()
        self.assertEqual(rep_data["structured_synthesis"]["disagreements"], ["Divergent results."])
        self.assertEqual(rep_data["claim_verification_summary"]["supported"], 1)
        self.assertEqual(rep_data["papers"][0]["source_coverage"]["status"], "partial_full_text")
        self.assertEqual(rep_data["papers"][0]["claims"][0]["claim_id"], "cl_1")


if __name__ == "__main__":
    unittest.main()
