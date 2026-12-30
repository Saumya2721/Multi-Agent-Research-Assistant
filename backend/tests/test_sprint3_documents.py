"""Unit tests for Sprint 3C user PDF validation, streaming cap, async worker handoff & user isolation."""

from __future__ import annotations

import io
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.jobs.worker import process_run
from backend.services.auth_service import InMemoryAuthService
from backend.services.documents import (
    DocumentValidationError,
    run_single_document_pipeline,
    sanitize_filename,
    validate_and_extract_pdf,
)
from backend.services.knowledge_service import InMemoryKnowledgeService
from backend.services.store import InMemoryStore


class FakeQueue:
    def __init__(self) -> None:
        self.jobs: list[dict] = []

    def ping(self) -> bool:
        return True

    def enqueue(self, payload: dict) -> None:
        self.jobs.append(payload)


class TestSprint3DocumentIngestion(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryStore()
        self.ks = InMemoryKnowledgeService()
        self.queue = FakeQueue()
        self.app = create_app(
            store=self.store,
            queue=self.queue,
            auth_service=InMemoryAuthService(),
            knowledge_service=self.ks,
        )
        self.current_user = AuthenticatedUser(id="user-1", email="u1@example.com")
        self.app.dependency_overrides[get_current_user] = lambda: self.current_user
        self.client = TestClient(self.app)

    def test_pdf_validation_rejects_bad_files_and_sanitizes_names(self) -> None:
        self.assertEqual(sanitize_filename("../../evil file.exe"), "evil_file.exe.pdf")
        with self.assertRaises(DocumentValidationError):
            validate_and_extract_pdf(b"", "empty.pdf")
        with self.assertRaises(DocumentValidationError):
            validate_and_extract_pdf(b"%PDF-1.4...", "notes.txt")
        with self.assertRaises(DocumentValidationError):
            validate_and_extract_pdf(b"not a pdf", "fake.pdf")
        with self.assertRaises(DocumentValidationError):
            validate_and_extract_pdf(b"%PDF-1.4" + b"x" * 100, "huge.pdf", max_bytes=20)

    def test_streaming_upload_rejects_oversized_early(self) -> None:
        with patch("backend.api.documents_routes.llm_settings.max_pdf_bytes", 1024):
            res = self.client.post(
                "/runs/from-document",
                files={"file": ("huge.pdf", io.BytesIO(b"%PDF-1.4" + b"x" * 4096), "application/pdf")},
            )
            self.assertEqual(res.status_code, 413)
            self.assertEqual(len(self.queue.jobs), 0)

    def test_document_pipeline_imports_real_nodes(self) -> None:
        paper = {
            "paper_id": "upload:test",
            "title": "Test PDF",
            "authors": ["User Upload"],
            "abstract": "Abstract.",
            "full_text": "Full text.",
            "sections": {"Abstract": "Abstract."},
            "abstract_only": False,
            "source": "user_upload",
            "source_coverage": {"status": "full_text", "pages_fetched": 1, "total_pages": 1, "truncated": False},
        }
        with patch("llm.agents.summarizer.summarize_papers", return_value={"papers_summarized": [paper]}), patch(
            "llm.agents.quote_extractor.extract_quotes", return_value={"papers_completed": [paper]}
        ), patch(
            "llm.agents.claim_verifier.verify_claims", return_value={"papers_completed": [paper]}
        ), patch(
            "llm.rag.indexer.index_papers_for_rag",
            return_value={"rag_status": "skipped", "rag_skip_reason": "test", "branch_statuses": {"rag_indexing": "skipped"}},
        ), patch(
            "llm.agents.formatter.format_output", return_value={"formatted_output": "# Test PDF", "synthesis": "ok"}
        ):
            state = run_single_document_pipeline(
                paper=paper,
                topic="Test PDF",
                run_id="r1",
                user_id="user-1",
                rag_collection="run_r1",
            )
            self.assertEqual(state["formatted_output"], "# Test PDF")
            self.assertEqual(state["rag_status"], "skipped")

    def test_upload_document_enqueues_async_and_worker_completes(self) -> None:
        fake_paper = {
            "paper_id": "upload:abc123",
            "document_id": "doc-abc",
            "title": "My Custom Study",
            "authors": ["User Upload"],
            "year": None,
            "abstract": "Abstract text.",
            "venue": "User Uploaded PDF",
            "source": "user_upload",
            "abstract_only": False,
            "source_coverage": {"status": "full_text", "pages_fetched": 4, "total_pages": 4, "truncated": False},
            "full_text": "Full PDF text content.",
            "sections": {"Abstract": "Abstract text."},
            "code_links": [],
        }
        fake_final_state = {
            "papers_completed": [
                {
                    **fake_paper,
                    "summary": {"tldr": "User paper summary."},
                    "quotes": [],
                    "claims": [{"claim_id": "c1", "claim_text": "Method improves accuracy.", "verification_status": "supported"}],
                }
            ],
            "synthesis": "Uploaded paper synthesis.",
            "structured_synthesis": {"summary_paragraph": "Uploaded paper synthesis."},
            "formatted_output": "# My Custom Study",
            "rag_status": "skipped",
            "rag_skip_reason": "test",
            "branch_statuses": {"retrieval": "not_applicable", "fulltext": "completed", "rag_indexing": "skipped"},
            "errors": [],
        }

        with patch("backend.api.documents_routes.validate_and_extract_pdf", return_value=fake_paper):
            res = self.client.post(
                "/runs/from-document",
                files={"file": ("study.pdf", io.BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
                data={"expertise_level": "beginner"},
            )
            self.assertEqual(res.status_code, 202)
            run_id = res.json()["id"]
            self.assertEqual(res.json()["status"], "queued")
            self.assertEqual(res.json()["options"]["source"], "user_upload")
            self.assertEqual(len(self.queue.jobs), 1)
            self.assertEqual(self.queue.jobs[0]["run_id"], run_id)

        # Worker executes the queued upload job
        with patch("backend.services.documents.run_single_document_pipeline", return_value=fake_final_state):
            process_run(run_id, self.store, worker_id="test-worker", knowledge=self.ks)

        # Report accessible to owner
        rep = self.client.get(f"/runs/{run_id}/report")
        self.assertEqual(rep.status_code, 200)
        self.assertEqual(rep.json()["papers"][0]["source"], "user_upload")

        # Findings ingested automatically by worker
        self.assertEqual(len(self.client.get("/findings").json()), 1)

        # Objective upload isolated to owner
        obj = self.client.post("/objectives", json={"title": "Obj", "question": "Test objective"}).json()
        self.current_user = AuthenticatedUser(id="user-2", email="u2@example.com")
        self.assertEqual(self.client.get(f"/runs/{run_id}").status_code, 404)
        blocked = self.client.post(
            f"/objectives/{obj['id']}/documents",
            files={"file": ("study.pdf", io.BytesIO(b"%PDF-1.4 sample"), "application/pdf")},
        )
        self.assertEqual(blocked.status_code, 404)


if __name__ == "__main__":
    unittest.main()
