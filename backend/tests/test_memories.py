"""Unit tests for long-term agent memories API, dedup, GDPR export, admin exclusion, and chat auto-extraction."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.services.auth_service import InMemoryAuthService
from backend.services.memory_service import InMemoryMemoryService, jaccard_similarity
from backend.services.store import InMemoryStore
from llm.memory.extractor import MemoryCandidate


class FakeQueue:
    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        return None


class TestMemoriesAndAutoExtraction(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryStore()
        self.auth_service = InMemoryAuthService()
        self.memory_service = InMemoryMemoryService(per_user_limit=3)
        self.app = create_app(
            store=self.store,
            queue=FakeQueue(),
            auth_service=self.auth_service,
            memory_service=self.memory_service,
        )
        u1 = self.auth_service.signup("mem_user_one", "u1@example.com", "Password123!")
        u2 = self.auth_service.signup("mem_user_two", "u2@example.com", "Password123!")
        ad = self.auth_service.signup("mem_admin_one", "admin@example.com", "Password123!")
        self.auth_service.mark_verified("u1@example.com")
        self.auth_service.mark_verified("u2@example.com")
        self.auth_service.mark_verified("admin@example.com")
        self.user1_id = u1["user"]["id"]
        self.user2_id = u2["user"]["id"]
        self.admin_id = ad["user"]["id"]
        self.auth_service.set_role(self.admin_id, "admin")
        self.current_user = AuthenticatedUser(id=self.user1_id, email="u1@example.com")
        self.app.dependency_overrides[get_current_user] = lambda: self.current_user
        self.client = TestClient(self.app)

    def test_memory_crud_dedup_limit_and_export(self) -> None:
        self.assertGreaterEqual(
            jaccard_similarity("Prefer APA citations in summaries", "Prefer APA citations in summaries!"),
            0.8,
        )

        # Create
        res = self.client.post(
            "/memories",
            json={
                "kind": "preference",
                "content": "Prefer APA citations and peer reviewed papers after 2022",
                "importance": 0.9,
            },
        )
        self.assertEqual(res.status_code, 201)
        mid = res.json()["id"]
        self.assertEqual(res.json()["metadata"]["source"], "manual")

        # Near-duplicate blocked by Jaccard dedup
        dup = self.client.post(
            "/memories",
            json={
                "kind": "preference",
                "content": "Prefer APA citations and peer reviewed papers after 2022 please",
                "importance": 0.85,
            },
        )
        self.assertEqual(dup.status_code, 409)

        # Edit & disable
        upd = self.client.patch(f"/memories/{mid}", json={"is_active": False, "content": "Prefer APA citations always"})
        self.assertEqual(upd.status_code, 200)
        self.assertFalse(upd.json()["is_active"])
        self.assertIsNotNone(upd.json()["disabled_at"])

        # include_disabled=false excludes it
        active_only = self.client.get("/memories?include_disabled=false").json()
        self.assertEqual(len(active_only), 0)

        # Re-enable
        self.client.patch(f"/memories/{mid}", json={"is_active": True})
        self.assertEqual(len(self.client.get("/memories?include_disabled=false").json()), 1)

        # Fill per-user limit (3) then reject 4th
        self.client.post("/memories", json={"kind": "decision", "content": "Exclude synthetic-only benchmarks"})
        self.client.post("/memories", json={"kind": "fact", "content": "Working on biomedical RAG thesis"})
        over = self.client.post("/memories", json={"kind": "fact", "content": "Fourth distinct memory entry here"})
        self.assertEqual(over.status_code, 409)

        # GDPR export returns JSON download
        exp = self.client.get("/memories/export")
        self.assertEqual(exp.status_code, 200)
        self.assertIn("attachment", exp.headers.get("content-disposition", ""))
        payload = json.loads(exp.text)
        self.assertEqual(payload["count"], 3)

        # User isolation: User 2 cannot see or delete User 1's memory
        self.current_user = AuthenticatedUser(id=self.user2_id, email="u2@example.com")
        self.assertEqual(self.client.get("/memories").json(), [])
        self.assertEqual(self.client.delete(f"/memories/{mid}").status_code, 404)

        # Owner can delete
        self.current_user = AuthenticatedUser(id=self.user1_id, email="u1@example.com")
        self.assertEqual(self.client.delete(f"/memories/{mid}").status_code, 204)

    def test_admin_excluded_from_private_memories(self) -> None:
        self.current_user = AuthenticatedUser(id=self.admin_id, email="admin@example.com")
        self.assertEqual(self.client.get("/memories").status_code, 403)
        self.assertEqual(
            self.client.post("/memories", json={"kind": "preference", "content": "Admin note should fail"}).status_code,
            403,
        )
        self.assertEqual(self.client.get("/memories/export").status_code, 403)

    def test_chat_auto_extracts_and_injects_active_memories(self) -> None:
        run_id = self.client.post("/runs", json={"topic": "Hybrid Retrieval", "max_papers": 4}).json()["id"]
        self.store.runs[run_id]["status"] = "succeeded"
        self.store.runs[run_id]["rag_status"] = "indexed"
        self.store.runs[run_id]["rag_collection"] = f"run_{run_id}"
        tid = self.client.post(f"/runs/{run_id}/threads", json={"title": "General"}).json()["id"]

        candidate = MemoryCandidate(
            kind="preference",
            content="Always compare dense vs sparse retrieval in a markdown table.",
            importance=0.91,
            rationale="Explicit user formatting preference.",
            gated_by="jev",
            metadata={"gated_by": "jev", "rationale": "Explicit user formatting preference."},
        )

        captured_memories: list = []

        def fake_query(**kwargs):
            captured_memories.append(kwargs.get("long_term_memories"))
            return {
                "answer": "Grounded answer.",
                "sources": [],
                "error": None,
                "memory_meta": {"total_tokens": 120, "max_total_tokens": 6000},
            }

        with patch("backend.api.chat_routes.query_papers", side_effect=fake_query), patch(
            "backend.services.memory_service.extract_memories_from_turn",
            return_value=[candidate],
        ):
            r1 = self.client.post(
                f"/runs/{run_id}/threads/{tid}/chat",
                json={"question": "Always compare dense vs sparse retrieval in a markdown table."},
            )
            self.assertEqual(r1.status_code, 200)

            # Second turn should receive the newly auto-extracted memory
            r2 = self.client.post(
                f"/runs/{run_id}/threads/{tid}/chat",
                json={"question": "How does BM25 compare on recall?"},
            )
            self.assertEqual(r2.status_code, 200)

        saved = self.client.get("/memories").json()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["metadata"]["source"], "auto_extracted")
        self.assertEqual(saved[0]["metadata"]["source_thread_id"], tid)
        self.assertEqual(captured_memories[0], [])
        self.assertEqual(captured_memories[1], ["Always compare dense vs sparse retrieval in a markdown table."])


if __name__ == "__main__":
    unittest.main()
