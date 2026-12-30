"""Unit tests for llm/eval/ (Recall@k and citation-support judge calibration)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from llm.eval.benchmark import run_benchmark
from llm.eval.citation_judge import calibrate_judge_against_human_grades, judge_citation_support
from llm.eval.retrieval_eval import evaluate_retrieval_dataset, recall_at_k


class TestLlmEval(unittest.TestCase):
    def test_recall_at_k_basic_and_dedup(self) -> None:
        retrieved = ["a", "a", "b", "c", "d"]
        relevant = {"b", "d"}
        self.assertEqual(recall_at_k(retrieved, relevant, k=1), 0.0)
        self.assertEqual(recall_at_k(retrieved, relevant, k=2), 0.5)
        self.assertEqual(recall_at_k(retrieved, relevant, k=4), 1.0)
        self.assertEqual(recall_at_k(retrieved, set(), k=3), 1.0)
        self.assertEqual(recall_at_k(retrieved, relevant, k=0), 0.0)

    def test_evaluate_retrieval_dataset(self) -> None:
        cases = [
            {"query": "q1", "relevant_ids": ["p1", "p2"], "retrieved_ids": ["p1", "p3", "p2"]},
            {"query": "q2", "relevant_ids": ["p4"], "retrieved_ids": ["p4"]},
        ]
        res = evaluate_retrieval_dataset(cases, ks=(1, 3))
        self.assertEqual(res["num_cases"], 2)
        self.assertEqual(res["mean_recall_at_k"]["recall@1"], 0.75)
        self.assertEqual(res["mean_recall_at_k"]["recall@3"], 1.0)

    def test_citation_judge_and_calibration_metrics(self) -> None:
        examples = [
            {"claim": "RAG uses dense retrieval.", "excerpt": "RAG uses a dense retrieval index.", "human_grade": 1},
            {"claim": "RAG does not use retrieval.", "excerpt": "RAG uses a dense retrieval index.", "human_grade": 0},
        ]
        cal = calibrate_judge_against_human_grades(examples, use_live_llm=False)
        self.assertEqual(cal["num_examples"], 2)
        self.assertEqual(cal["accuracy"], 1.0)
        self.assertEqual(cal["cohens_kappa"], 1.0)
        self.assertEqual(cal["f1"], 1.0)

    def test_citation_judge_live_llm_path_and_fallback(self) -> None:
        with patch("llm.eval.citation_judge.get_jev_client") as mock_get:
            mock_get.return_value.is_configured = True
            mock_get.return_value.is_decisions_api = False
            mock_get.return_value._call_decision.return_value = (
                '{"supported": 1, "confidence": 0.92, "rationale": "Direct match"}'
            )
            res = judge_citation_support("Claim", "Excerpt", use_live_llm=True)
            self.assertEqual(res["provider"], "jev")
            self.assertEqual(res["supported"], 1)
            self.assertEqual(res["confidence"], 0.92)

    def test_bundled_benchmark_runs_cleanly(self) -> None:
        report = run_benchmark(use_live_llm=False)
        self.assertEqual(report["retrieval"]["num_cases"], 3)
        self.assertGreaterEqual(report["retrieval"]["mean_recall_at_k"]["recall@5"], 0.9)
        self.assertGreaterEqual(report["citation_judge_calibration"]["accuracy"], 0.8)
        self.assertGreaterEqual(report["citation_judge_calibration"]["cohens_kappa"], 0.6)


if __name__ == "__main__":
    unittest.main()
