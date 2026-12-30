"""Unit tests for Module M1 dashboard API: search, filters, pin/archive/tags, and rerun."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.services.auth_service import InMemoryAuthService
from backend.services.store import InMemoryStore


class FakeQueue:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        self.items.append(payload)


class TestDashboardApis(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryStore()
        self.queue = FakeQueue()
        self.app = create_app(store=self.store, queue=self.queue, auth_service=InMemoryAuthService())
        self.user = AuthenticatedUser(id="user-1", email="u1@example.com", email_verified=True)
        self.app.dependency_overrides[get_current_user] = lambda: self.user
        self.client = TestClient(self.app)

    def test_search_filter_pin_archive_and_tags(self) -> None:
        r1 = self.client.post("/runs", json={"topic": "Graph Neural Networks", "max_papers": 4}).json()["id"]
        r2 = self.client.post("/runs", json={"topic": "Retrieval Augmented Generation", "max_papers": 5}).json()["id"]

        # Pin r1 & add deduplicated tags
        p = self.client.patch(f"/runs/{r1}", json={"is_pinned": True, "tags": ["Thesis", "thesis", "GNN"]})
        self.assertEqual(p.status_code, 200)
        self.assertTrue(p.json()["is_pinned"])
        self.assertEqual(p.json()["tags"], ["Thesis", "GNN"])

        # Pinned run sorts first
        listed = self.client.get("/runs").json()
        self.assertEqual([r["id"] for r in listed], [r1, r2])

        # Search query filters by topic
        searched = self.client.get("/runs?q=retrieval").json()
        self.assertEqual([r["id"] for r in searched], [r2])

        # Tag filter works case-insensitively
        tagged = self.client.get("/runs?tag=gnn").json()
        self.assertEqual([r["id"] for r in tagged], [r1])

        # Archive hides run from default list and shows under archived=true
        self.client.patch(f"/runs/{r2}", json={"is_archived": True})
        self.assertEqual([r["id"] for r in self.client.get("/runs").json()], [r1])
        self.assertEqual([r["id"] for r in self.client.get("/runs?archived=true").json()], [r2])
        self.assertEqual(len(self.client.get("/runs?archived=all").json()), 2)

    def test_rerun_creates_new_run_and_respects_user_isolation(self) -> None:
        r1 = self.client.post("/runs", json={"topic": "Transformer Scaling", "max_papers": 5}).json()["id"]
        self.client.patch(f"/runs/{r1}", json={"tags": ["LLM"]})

        rerun = self.client.post(f"/runs/{r1}/rerun", json={"max_papers": 10})
        self.assertEqual(rerun.status_code, 202)
        new_id = rerun.json()["id"]
        self.assertNotEqual(new_id, r1)
        self.assertEqual(rerun.json()["topic"], "Transformer Scaling")
        self.assertEqual(rerun.json()["options"]["max_papers"], 4)
        self.assertEqual(self.store.runs[new_id]["tags"], ["LLM"])

        # Another user cannot rerun user-1's run
        self.user = AuthenticatedUser(id="user-2", email="u2@example.com", email_verified=True)
        self.assertEqual(self.client.post(f"/runs/{r1}/rerun", json={}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
