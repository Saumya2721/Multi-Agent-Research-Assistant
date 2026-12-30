"""Unit tests for Sprint 2 objectives, canonical papers, versioned findings, scheduler, updates, and isolation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import unittest

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.jobs.scheduler import run_scheduler_tick
from backend.services.auth_service import InMemoryAuthService
from backend.services.knowledge_service import InMemoryKnowledgeService
from backend.services.store import InMemoryStore


class FakeQueue:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        self.items.append(payload)


class TestSprint2ObjectivesAndKnowledge(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryStore()
        self.queue = FakeQueue()
        self.auth_service = InMemoryAuthService()
        self.ks = InMemoryKnowledgeService()
        self.app = create_app(
            store=self.store,
            queue=self.queue,
            auth_service=self.auth_service,
            knowledge_service=self.ks,
        )
        self.current_user = AuthenticatedUser(id="user-1", email="u1@example.com")
        self.app.dependency_overrides[get_current_user] = lambda: self.current_user
        self.client = TestClient(self.app)

    def test_canonical_dedup_finding_versions_and_no_change_suppression(self) -> None:
        obj = self.client.post(
            "/objectives",
            json={
                "title": "Clinical RAG",
                "question": "Clinical RAG hallucination mitigation",
                "cadence": "weekly",
            },
        ).json()
        oid = obj["id"]

        paper_v1 = {
            "paper_id": "arxiv:2401.11111",
            "source": "arxiv",
            "title": "Clinical RAG Benchmarks",
            "doi": "10.1000/clinical.1",
            "authors": ["Alice"],
            "year": 2024,
            "abstract_only": True,
            "source_coverage": {"status": "abstract_only"},
            "claims": [
                {
                    "claim_id": "c1",
                    "claim_text": "RAG cuts clinical error rate by 20 percent.",
                    "verification_status": "supported",
                    "confidence": 0.8,
                }
            ],
        }

        # Run 1: new paper + initial finding -> notifies
        res1 = self.ks.ingest_run_knowledge("user-1", "run-1", [paper_v1], objective_id=oid)
        self.assertEqual(res1["paper_count"], 1)
        self.assertEqual(res1["new_findings"], 1)
        self.assertTrue(res1["update"]["should_notify"])

        # Run 2: exact same DOI via Semantic Scholar, no claim change -> 1 canonical paper, NO notification
        paper_same = {**paper_v1, "paper_id": "s2:999", "source": "semantic_scholar"}
        res2 = self.ks.ingest_run_knowledge("user-1", "run-2", [paper_same], objective_id=oid)
        self.assertEqual(len(self.ks.papers), 1)
        self.assertEqual(res2["revised_findings"], 0)
        self.assertFalse(res2["update"]["material_change"])
        self.assertFalse(res2["update"]["should_notify"])

        # Run 3: same finding re-verified from full_text -> superseded v2 + notification
        paper_full = {
            **paper_v1,
            "abstract_only": False,
            "source_coverage": {"status": "full_text"},
        }
        res3 = self.ks.ingest_run_knowledge("user-1", "run-3", [paper_full], objective_id=oid)
        self.assertEqual(res3["revised_findings"], 1)
        self.assertTrue(res3["update"]["should_notify"])

        findings = self.client.get("/findings").json()
        self.assertEqual(len(findings), 1)
        fid = findings[0]["id"]
        self.assertEqual(findings[0]["status"], "superseded")
        self.assertEqual(findings[0]["current_version"], 2)

        versions = self.client.get(f"/findings/{fid}/versions").json()
        self.assertEqual(len(versions), 2)

        # Search finds it, then revoking hides it
        self.assertEqual(len(self.client.get("/findings/search?q=clinical").json()), 1)
        self.assertEqual(self.client.post(f"/findings/{fid}/revoke").status_code, 200)
        self.assertEqual(len(self.client.get("/findings").json()), 0)
        self.assertEqual(len(self.client.get("/findings/search?q=clinical").json()), 0)

        # Updates feed & mark-read
        unread = self.client.get("/updates?unread_only=true").json()
        self.assertEqual(len(unread), 2)
        self.assertEqual(self.client.post(f"/updates/{unread[0]['id']}/read").status_code, 200)
        self.assertEqual(len(self.client.get("/updates?unread_only=true").json()), 1)
        self.assertEqual(self.client.post("/updates/read-all").json()["marked_read"], 2)

    def test_objective_lifecycle_scheduler_lease_idempotency_and_autopause(self) -> None:
        past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        obj = self.ks.create_objective(
            user_id="user-1",
            data={
                "title": "Agent Evals",
                "question": "LLM agent evaluation benchmarks",
                "cadence": "daily",
                "next_run_at": past,
            },
        )
        oid = obj["id"]

        # Patch bumps immutable version
        patched = self.client.patch(f"/objectives/{oid}", json={"max_papers": 10}).json()
        self.assertEqual(patched["version"], 2)
        self.assertEqual(len(self.ks.objective_versions[oid]), 2)

        # Force due again for scheduler tick
        self.ks.objectives[oid]["next_run_at"] = past
        now = datetime.now(timezone.utc)

        # Second worker blocked by active scheduler lease
        self.assertTrue(self.ks.acquire_scheduler_lease("objective_scheduler", "worker-a", lease_seconds=60))
        self.assertFalse(self.ks.acquire_scheduler_lease("objective_scheduler", "worker-b", lease_seconds=60))

        # Worker-a runs tick -> queues exactly 1 run
        scheduled = run_scheduler_tick(self.store, self.ks, self.queue, holder_id="worker-a", now=now)
        self.assertEqual(len(scheduled), 1)
        self.assertEqual(len(self.queue.items), 1)

        # Even if next_run_at were reset in the same day bucket, deterministic idempotency prevents duplicate
        self.store.runs[scheduled[0]]["status"] = "succeeded"
        self.ks.objectives[oid]["next_run_at"] = past
        scheduled_dup = run_scheduler_tick(self.store, self.ks, self.queue, holder_id="worker-a", now=now)
        self.assertEqual(scheduled_dup, [])

        # Auto-pause after 3 consecutive failures
        for i in range(3):
            self.ks.record_objective_run_outcome(oid, f"fail-{i}", succeeded=False, error_message="API timeout")
        self.assertEqual(self.ks.get_objective(oid)["status"], "paused")

        # Pause/Resume/Archive & User Isolation
        self.assertEqual(self.client.post(f"/objectives/{oid}/resume").json()["status"], "active")
        self.assertEqual(self.client.post(f"/objectives/{oid}/archive").json()["status"], "archived")

        self.current_user = AuthenticatedUser(id="user-2", email="u2@example.com")
        self.assertEqual(self.client.get(f"/objectives/{oid}").status_code, 404)
        self.assertEqual(self.client.get("/objectives").json(), [])


if __name__ == "__main__":
    unittest.main()
