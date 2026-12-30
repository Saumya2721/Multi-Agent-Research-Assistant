"""Unit tests for multi-chat threads, soft-delete/restore, undo turn, edit & regenerate."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.services.auth_service import InMemoryAuthService
from backend.services.store import InMemoryStore


class FakeQueue:
    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        return None


def _fake_query_response(answer: str = "Grounded reply.", summary_updated: bool = False, through_id: str | None = None):
    return {
        "answer": answer,
        "sources": [{"title": "Paper A", "section": "Results", "text": "Evidence.", "score": 0.9}],
        "error": None,
        "memory_meta": {
            "total_tokens": 250,
            "budget_remaining": 4850,
            "max_total_tokens": 6000,
            "is_truncated": False,
            "has_summary": bool(summary_updated),
            "summary": "Summary of earlier turns" if summary_updated else None,
            "summary_updated": summary_updated,
            "summary_through_message_id": through_id,
            "memories_used": 0,
        },
    }


class TestChatThreads(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryStore()
        self.app = create_app(store=self.store, queue=FakeQueue(), auth_service=InMemoryAuthService())
        self.current_user = AuthenticatedUser(id="user-1", email="u1@example.com")
        self.app.dependency_overrides[get_current_user] = lambda: self.current_user
        self.client = TestClient(self.app)
        self._mem_patcher = patch(
            "backend.services.memory_service.extract_memories_from_turn",
            return_value=[],
        )
        self._mem_patcher.start()
        self.addCleanup(self._mem_patcher.stop)

        created = self.client.post("/runs", json={"topic": "RAG Evaluation", "max_papers": 4}).json()
        self.run_id = created["id"]
        self.store.runs[self.run_id]["status"] = "succeeded"
        self.store.runs[self.run_id]["rag_status"] = "indexed"
        self.store.runs[self.run_id]["rag_collection"] = f"run_{self.run_id}"

    def test_thread_crud_soft_delete_restore_and_hard_delete(self) -> None:
        # Listing threads lazily creates the default General thread
        initial = self.client.get(f"/runs/{self.run_id}/threads")
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(len(initial.json()), 1)
        self.assertEqual(initial.json()[0]["title"], "General")

        created = self.client.post(f"/runs/{self.run_id}/threads", json={"title": "Methods"})
        self.assertEqual(created.status_code, 201)
        tid = created.json()["id"]

        renamed = self.client.patch(f"/runs/{self.run_id}/threads/{tid}", json={"title": "Ablations"})
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.json()["title"], "Ablations")

        # Soft-delete hides thread from list
        deleted = self.client.delete(f"/runs/{self.run_id}/threads/{tid}")
        self.assertEqual(deleted.status_code, 204)
        active_ids = [t["id"] for t in self.client.get(f"/runs/{self.run_id}/threads").json()]
        self.assertNotIn(tid, active_ids)

        # Restore brings it back
        restored = self.client.post(f"/runs/{self.run_id}/threads/{tid}/restore")
        self.assertEqual(restored.status_code, 200)
        active_ids = [t["id"] for t in self.client.get(f"/runs/{self.run_id}/threads").json()]
        self.assertIn(tid, active_ids)

        # Hard-delete removes permanently (cannot restore)
        hard = self.client.delete(f"/runs/{self.run_id}/threads/{tid}?permanent=true")
        self.assertEqual(hard.status_code, 204)
        self.assertEqual(self.client.post(f"/runs/{self.run_id}/threads/{tid}/restore").status_code, 404)

    def test_chat_undo_turn_and_summary_cursor_invalidation(self) -> None:
        tid = self.client.post(f"/runs/{self.run_id}/threads", json={"title": "New Chat"}).json()["id"]

        with patch("backend.api.chat_routes.query_papers", return_value=_fake_query_response("Answer 1")):
            res1 = self.client.post(f"/runs/{self.run_id}/threads/{tid}/chat", json={"question": "First question"})
            self.assertEqual(res1.status_code, 200)
            self.assertEqual(res1.json()["content"], "Answer 1")

        # Thread auto-titled from first question
        threads = self.client.get(f"/runs/{self.run_id}/threads").json()
        t_obj = next(t for t in threads if t["id"] == tid)
        self.assertEqual(t_obj["title"], "First question")

        # Add a second turn that sets a rolling summary pointing to turn 2's assistant message
        msgs_before = self.client.get(f"/runs/{self.run_id}/threads/{tid}/messages").json()
        turn2_cursor_target = msgs_before[1]["id"]
        with patch(
            "backend.api.chat_routes.query_papers",
            return_value=_fake_query_response("Answer 2", summary_updated=True, through_id=turn2_cursor_target),
        ):
            res2 = self.client.post(f"/runs/{self.run_id}/threads/{tid}/chat", json={"question": "Second question"})
            self.assertEqual(res2.status_code, 200)

        # Move summary cursor onto the latest assistant message to verify invalidation on undo
        latest_id = res2.json()["id"]
        self.store.update_thread_summary(tid, "user-1", "Summary text", latest_id)

        mem_before = self.client.get(f"/runs/{self.run_id}/threads/{tid}/memory").json()
        self.assertTrue(mem_before["has_summary"])

        undone = self.client.delete(f"/runs/{self.run_id}/threads/{tid}/last-turn")
        self.assertEqual(undone.status_code, 200)
        self.assertEqual(undone.json()["restored_prompt"], "Second question")
        self.assertTrue(undone.json()["summary_cleared"])

        msgs_after = self.client.get(f"/runs/{self.run_id}/threads/{tid}/messages").json()
        self.assertEqual(len(msgs_after), 2)
        mem_after = self.client.get(f"/runs/{self.run_id}/threads/{tid}/memory").json()
        self.assertFalse(mem_after["has_summary"])

    def test_edit_message_truncates_and_regenerates(self) -> None:
        tid = self.client.post(f"/runs/{self.run_id}/threads", json={"title": "Branching"}).json()["id"]
        with patch("backend.api.chat_routes.query_papers", side_effect=[
            _fake_query_response("Old A1"),
            _fake_query_response("Old A2"),
            _fake_query_response("Fresh A1"),
        ]):
            self.client.post(f"/runs/{self.run_id}/threads/{tid}/chat", json={"question": "Q1 original"})
            self.client.post(f"/runs/{self.run_id}/threads/{tid}/chat", json={"question": "Q2 follow-up"})

            msgs = self.client.get(f"/runs/{self.run_id}/threads/{tid}/messages").json()
            q1_id = msgs[0]["id"]
            a1_id = msgs[1]["id"]

            # Reject editing assistant message
            bad = self.client.patch(
                f"/runs/{self.run_id}/threads/{tid}/messages/{a1_id}",
                json={"content": "Tampered reply"},
            )
            self.assertEqual(bad.status_code, 400)

            # Edit Q1 -> truncates A1, Q2, A2 (3 deleted) and generates Fresh A1
            edited = self.client.patch(
                f"/runs/{self.run_id}/threads/{tid}/messages/{q1_id}",
                json={"content": "Q1 revised"},
            )
            self.assertEqual(edited.status_code, 200)
            payload = edited.json()
            self.assertEqual(payload["deleted_count"], 3)
            self.assertEqual(payload["edited_message"]["content"], "Q1 revised")
            self.assertTrue(payload["edited_message"]["metadata"].get("edited"))
            self.assertEqual(payload["assistant_message"]["content"], "Fresh A1")

        final_msgs = self.client.get(f"/runs/{self.run_id}/threads/{tid}/messages").json()
        self.assertEqual(len(final_msgs), 2)

    def test_backward_compat_default_thread_and_user_isolation(self) -> None:
        with patch("backend.api.chat_routes.query_papers", return_value=_fake_query_response("Compat reply")):
            res = self.client.post(f"/runs/{self.run_id}/chat", json={"question": "Hello"})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["content"], "Compat reply")

        msgs = self.client.get(f"/runs/{self.run_id}/messages").json()
        self.assertEqual(len(msgs), 2)

        # User B cannot access User A's threads or messages
        self.current_user = AuthenticatedUser(id="user-2", email="u2@example.com")
        self.assertEqual(self.client.get(f"/runs/{self.run_id}/threads").status_code, 404)
        self.assertEqual(self.client.get(f"/runs/{self.run_id}/messages").status_code, 404)


if __name__ == "__main__":
    unittest.main()
