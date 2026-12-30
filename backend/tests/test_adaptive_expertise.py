"""Unit tests for topic analysis, subtopic suggestions, report simplification, and custom re-run."""

from __future__ import annotations

import unittest
from unittest.mock import patch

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


class TestAdaptiveExpertiseApis(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryStore()
        self.queue = FakeQueue()
        self.app = create_app(store=self.store, queue=self.queue, auth_service=InMemoryAuthService())
        self.current_user = AuthenticatedUser(id="user-1", email="u1@example.com")
        self.app.dependency_overrides[get_current_user] = lambda: self.current_user
        self.client = TestClient(self.app)

    def test_analyze_topic_and_suggest_subtopics(self) -> None:
        with patch(
            "backend.api.app.analyze_topic_scope",
            return_value={"is_broad": True, "reason": "Broad umbrella topic.", "provider": "jev"},
        ):
            res = self.client.post("/runs/analyze-topic", json={"topic": "transformers"})
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.json()["is_broad"])

        with patch(
            "backend.api.app.suggest_subtopics",
            return_value={
                "topic": "transformers",
                "expertise_level": "beginner",
                "subtopics": [{"title": "Attention intuition", "why": "Visual overview"}],
                "provider": "groq",
            },
        ):
            sub = self.client.post(
                "/runs/suggest-subtopics",
                json={"topic": "transformers", "expertise_level": "beginner", "count": 4},
            )
            self.assertEqual(sub.status_code, 200)
            self.assertEqual(sub.json()["subtopics"][0]["title"], "Attention intuition")

    def test_simplify_report_caches_enforces_status_and_user_isolation(self) -> None:
        run_id = self.client.post(
            "/runs",
            json={"topic": "Sparse Attention", "expertise_level": "advanced", "direction": "memory usage"},
        ).json()["id"]

        # 409 while still queued
        self.assertEqual(self.client.post(f"/runs/{run_id}/simplify").status_code, 409)

        # Complete run
        self.store.runs[run_id]["status"] = "succeeded"
        self.store.reports[run_id] = {
            "run_id": run_id,
            "synthesis": "Dense technical synthesis.",
            "structured_synthesis": {},
            "formatted_markdown": "# Sparse Attention",
            "errors": [],
        }

        fake_simple = {
            "plain_summary": "Simple explanation.",
            "analogies": ["Like skipping blank pages."],
            "glossary": [{"term": "Sparsity", "definition": "Ignoring unimportant words."}],
            "start_here": ["Start with Paper 1."],
            "provider": "groq",
        }
        with patch("backend.api.app.simplify_report", return_value=fake_simple) as mock_simp:
            first = self.client.post(f"/runs/{run_id}/simplify")
            self.assertEqual(first.status_code, 200)
            self.assertFalse(first.json()["cached"])
            self.assertEqual(first.json()["plain_summary"], "Simple explanation.")
            self.assertEqual(mock_simp.call_count, 1)

            # Second call hits cached copy
            second = self.client.post(f"/runs/{run_id}/simplify")
            self.assertEqual(second.status_code, 200)
            self.assertTrue(second.json()["cached"])
            self.assertEqual(mock_simp.call_count, 1)

        # User isolation
        self.current_user = AuthenticatedUser(id="user-2", email="u2@example.com")
        self.assertEqual(self.client.post(f"/runs/{run_id}/simplify").status_code, 404)

    def test_custom_rerun_overrides_topic_level_direction_and_clamps_max_papers(self) -> None:
        orig = self.client.post(
            "/runs",
            json={"topic": "Transformers", "expertise_level": "intermediate", "max_papers": 10},
        ).json()
        self.assertEqual(orig["options"]["max_papers"], 4)
        self.assertEqual(orig["options"]["expertise_level"], "intermediate")

        rerun = self.client.post(
            f"/runs/{orig['id']}/rerun",
            json={
                "topic": "Efficient Sparse Attention",
                "expertise_level": "beginner",
                "direction": "explain intuition with examples",
                "max_papers": 12,
            },
        )
        self.assertEqual(rerun.status_code, 202)
        body = rerun.json()
        self.assertEqual(body["topic"], "Efficient Sparse Attention")
        self.assertEqual(body["options"]["expertise_level"], "beginner")
        self.assertEqual(body["options"]["direction"], "explain intuition with examples")
        self.assertEqual(body["options"]["max_papers"], 4)


if __name__ == "__main__":
    unittest.main()
