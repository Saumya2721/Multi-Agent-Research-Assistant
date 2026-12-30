"""Offline unit tests for Manim Explainer API routes, AST re-validation, isolation & worker hook."""

from __future__ import annotations

from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.jobs.worker import process_explainer_render
from backend.services.auth_service import InMemoryAuthService
from backend.services.store import InMemoryStore


class FakeQueue:
    def __init__(self) -> None:
        self.jobs: list[dict] = []

    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        self.jobs.append(payload)


class TestExplainerApis(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryStore()
        self.queue = FakeQueue()
        self.app = create_app(
            store=self.store,
            queue=self.queue,
            auth_service=InMemoryAuthService(),
        )
        self.user = AuthenticatedUser(id="u1", email="u1@example.com", email_verified=True)
        self.app.dependency_overrides[get_current_user] = lambda: self.user
        self.client = TestClient(self.app)

    def _seed_succeeded_run(self) -> str:
        run, _ = self.store.create_run_with_outbox("u1", "Graph RAG", {}, None)
        att = self.store.claim_attempt(run["id"], "w1", 300)
        self.store.save_run_results(
            run_id=run["id"],
            attempt_id=att["id"],
            papers=[
                {
                    "paper_id": "p1",
                    "title": "Graph RAG Study",
                    "abstract": "Graph retrieval architecture improves multi-hop accuracy by 22%.",
                    "summary": {"tldr": "Graph structure boosts multi-hop QA.", "method": "Knowledge graph + vector search."},
                    "claims": [{"claim_id": "c1", "claim_text": "Multi-hop accuracy improved 22%.", "verification_status": "supported"}],
                }
            ],
            synthesis="Graph RAG combines graphs and vectors.",
            formatted_markdown="# Graph RAG",
            errors=[],
            rag_status="skipped",
            rag_collection=run["rag_collection"],
            rag_chunk_count=0,
            embedding_model="test",
        )
        return run["id"]

    def test_explainer_lifecycle_download_validation_and_isolation(self) -> None:
        queued_run, _ = self.store.create_run_with_outbox("u1", "Not Done", {}, None)
        self.assertEqual(self.client.post(f"/runs/{queued_run['id']}/explainers", json={}).status_code, 409)

        run_id = self._seed_succeeded_run()
        with patch("llm.explainer.curator.settings.groq_api_key", ""), patch(
            "llm.explainer.storyboard.settings.groq_api_key", ""
        ), patch("llm.explainer.codegen.settings.groq_api_key", ""):
            created = self.client.post(f"/runs/{run_id}/explainers", json={"expertise_level": "beginner"})
            self.assertEqual(created.status_code, 201)
            ex = created.json()
            eid = ex["id"]
            self.assertEqual(ex["validation_status"], "valid")
            self.assertIn("class PaperExplainer(Scene):", ex["manim_code"])

            # Script download returns .py attachment
            dl = self.client.get(f"/runs/{run_id}/explainers/{eid}/script")
            self.assertEqual(dl.status_code, 200)
            self.assertIn("attachment; filename=", dl.headers["content-disposition"])
            self.assertIn("from manim import *", dl.text)

            # PATCH with unsafe code marks AST invalid and blocks render
            bad = self.client.patch(
                f"/runs/{run_id}/explainers/{eid}",
                json={"manim_code": "import os\nfrom manim import *\nclass PaperExplainer(Scene):\n def construct(self): pass"},
            )
            self.assertEqual(bad.status_code, 200)
            self.assertEqual(bad.json()["validation_status"], "invalid")
            self.assertEqual(self.client.post(f"/runs/{run_id}/explainers/{eid}/render", json={}).status_code, 400)

            # Regenerate valid code from storyboard
            regen = self.client.patch(
                f"/runs/{run_id}/explainers/{eid}",
                json={"regenerate_code": True},
            )
            self.assertEqual(regen.status_code, 200)
            self.assertEqual(regen.json()["validation_status"], "valid")

            # Disabled Manim MCP returns 503 with helpful guidance
            with patch("backend.api.explainer_routes.is_manim_mcp_enabled", return_value=False):
                off = self.client.post(f"/runs/{run_id}/explainers/{eid}/render", json={})
                self.assertEqual(off.status_code, 503)

            # Enabled Manim MCP queues render job (202)
            with patch("backend.api.explainer_routes.is_manim_mcp_enabled", return_value=True):
                enq = self.client.post(f"/runs/{run_id}/explainers/{eid}/render", json={"quality": "low"})
                self.assertEqual(enq.status_code, 202)
                self.assertEqual(enq.json()["render_status"], "queued")
                self.assertEqual(self.queue.jobs[-1]["event_type"], "explainer.render")

            # Worker updates render_status cleanly on ready result
            with patch(
                "llm.tools.manim_mcp.render_via_manim_mcp",
                return_value={"status": "ready", "video_bytes": None, "video_url": "https://example.com/v.mp4"},
            ):
                process_explainer_render(run_id=run_id, explainer_id=eid, user_id="u1", quality="low", store=self.store)
            self.assertEqual(self.store.get_explainer(run_id, eid, "u1")["render_status"], "ready")

            # Isolation: user 2 cannot see or delete user 1's explainer
            self.user = AuthenticatedUser(id="u2", email="u2@example.com", email_verified=True)
            self.assertEqual(self.client.get(f"/runs/{run_id}/explainers").status_code, 404)
            self.assertEqual(self.client.delete(f"/runs/{run_id}/explainers/{eid}").status_code, 404)

    def test_explainer_migration_defines_table_and_rls(self) -> None:
        sql_path = (
            Path(__file__).resolve().parents[2]
            / "supabase"
            / "migrations"
            / "20261231000005_explainer_artifacts.sql"
        )
        sql = sql_path.read_text(encoding="utf-8")
        self.assertIn("create table if not exists public.run_explainers", sql)
        self.assertIn("alter table public.run_explainers enable row level security", sql)


if __name__ == "__main__":
    unittest.main()
