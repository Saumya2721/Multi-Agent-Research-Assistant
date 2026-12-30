"""Unit tests for Sprint 2 LLM modules: canonical paper identity, findings versioning, and change detection."""

from __future__ import annotations

import unittest

from llm.agents.change_detector import detect_objective_changes
from llm.agents.knowledge_updater import (
    classify_finding_change,
    extract_arxiv_id,
    extract_findings_from_paper,
    normalize_doi,
    resolve_paper_identity,
)
from llm.rag.findings_index import keyword_rank_findings


class TestSprint2KnowledgeAndChangeDetection(unittest.TestCase):
    def test_paper_identity_resolution_and_ambiguity(self) -> None:
        self.assertEqual(normalize_doi("https://doi.org/10.1000/XYZ.1"), "10.1000/xyz.1")
        self.assertEqual(extract_arxiv_id({"url": "https://arxiv.org/abs/2401.12345v3"}), "2401.12345")

        existing = [
            {
                "id": "p-1",
                "canonical_key": "doi:10.1000/xyz.1",
                "doi": "10.1000/xyz.1",
                "arxiv_id": "2401.12345",
                "normalized_title": "retrieval augmented generation study",
            }
        ]
        # Same DOI resolves to existing canonical paper
        res_doi = resolve_paper_identity(
            {"title": "Retrieval-Augmented Generation Study", "doi": "doi:10.1000/XYZ.1"},
            existing_papers=existing,
        )
        self.assertEqual(res_doi["matched_paper_id"], "p-1")
        self.assertEqual(res_doi["resolution_status"], "resolved")

        # Same arXiv ID (different version) resolves to existing canonical paper
        res_arxiv = resolve_paper_identity(
            {"title": "RAG Study v2", "url": "https://arxiv.org/abs/2401.12345v2"},
            existing_papers=existing,
        )
        self.assertEqual(res_arxiv["matched_paper_id"], "p-1")

        # Same title, no DOI/arXiv match -> flagged needs_review instead of blind merge
        res_ambig = resolve_paper_identity(
            {"title": "Retrieval-Augmented Generation Study", "authors": ["Bob Smith"], "year": 2025},
            existing_papers=existing,
        )
        self.assertEqual(res_ambig["resolution_status"], "needs_review")
        self.assertIsNone(res_ambig["matched_paper_id"])

    def test_finding_extraction_and_change_classification(self) -> None:
        paper = {
            "title": "Biomedical RAG",
            "doi": "10.1000/bio.1",
            "abstract_only": True,
            "source_coverage": {"status": "abstract_only"},
            "claims": [
                {
                    "claim_id": "cl_1",
                    "claim_text": "RAG lowers hallucination rates on clinical QA.",
                    "verification_status": "supported",
                    "confidence": 0.85,
                }
            ],
            "evidence_spans": [{"span_id": "ev_1", "section": "Abstract", "text": "Lowered by 18%."}],
        }
        findings = extract_findings_from_paper(paper, canonical_paper_key="doi:10.1000/bio.1", run_id="r1")
        self.assertEqual(len(findings), 1)
        f0 = findings[0]

        # Contradiction -> challenged
        status1, _ = classify_finding_change(f0, {**f0, "verification_status": "contradicted"})
        self.assertEqual(status1, "challenged")

        # Abstract upgraded to full text -> superseded
        status2, _ = classify_finding_change(f0, {**f0, "scope": "full_text"})
        self.assertEqual(status2, "superseded")

        # Identical observation -> None (no change)
        status3, _ = classify_finding_change(f0, f0)
        self.assertIsNone(status3)

    def test_change_detector_suppresses_no_change_and_respects_policy(self) -> None:
        # No-change run never notifies
        upd_none = detect_objective_changes(
            objective_id="obj-1",
            run_id="r2",
            previous_paper_keys={"doi:10.1000/a"},
            current_papers=[{"canonical_key": "doi:10.1000/a", "title": "Paper A"}],
            notification_policy={"on_new_paper": True, "on_contradiction": True},
        )
        self.assertFalse(upd_none["material_change"])
        self.assertFalse(upd_none["should_notify"])

        # New paper above min_relevance notifies
        upd_new = detect_objective_changes(
            objective_id="obj-1",
            run_id="r3",
            previous_paper_keys={"doi:10.1000/a"},
            current_papers=[{"canonical_key": "doi:10.1000/b", "title": "Paper B", "relevance_score": 0.9}],
            notification_policy={"on_new_paper": True, "on_contradiction": False, "min_relevance": 0.6},
        )
        self.assertTrue(upd_new["material_change"])
        self.assertTrue(upd_new["should_notify"])
        self.assertEqual(len(upd_new["new_papers"]), 1)

        # Low-relevance new paper filtered out -> no notification
        upd_low = detect_objective_changes(
            objective_id="obj-1",
            run_id="r4",
            previous_paper_keys={"doi:10.1000/a"},
            current_papers=[{"canonical_key": "doi:10.1000/c", "title": "Paper C", "relevance_score": 0.2}],
            notification_policy={"on_new_paper": True, "min_relevance": 0.6},
        )
        self.assertFalse(upd_low["material_change"])
        self.assertFalse(upd_low["should_notify"])

    def test_keyword_rank_excludes_revoked(self) -> None:
        rows = [
            {"id": "1", "statement": "RAG reduces hallucinations", "status": "active", "confidence": 0.9},
            {"id": "2", "statement": "RAG reduces hallucinations old", "status": "revoked", "confidence": 0.99},
        ]
        ranked = keyword_rank_findings(rows, "RAG hallucinations")
        self.assertEqual([r["id"] for r in ranked], ["1"])


if __name__ == "__main__":
    unittest.main()
