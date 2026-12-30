"""Unit tests for Module 1B: strict quote locators, combined summary+claims, claim verifier, and structured synthesis."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from llm.agents.claim_verifier import verify_claims, verify_single_claim
from llm.agents.formatter import format_output
from llm.agents.quote_extractor import _locate_quote_in_source, _verify_quote
from llm.agents.summarizer import _generate_synthesis, _summarize_single_paper, _update_coverage_chars_analyzed
from llm.pipeline.graph import build_graph
from llm.providers.jev import JevDecisionClient


class TestClaimVerificationModule1B(unittest.TestCase):
    def test_quote_locator_rejects_altered_suffix_and_returns_exact_offsets(self) -> None:
        source = (
            "We propose a novel retrieval-augmented architecture that outperforms BM25 "
            "by 12 points on open-domain question answering benchmarks."
        )
        good_quote = (
            "novel retrieval-augmented architecture that outperforms BM25 "
            "by 12 points on open-domain question answering benchmarks"
        )
        # Altered suffix after >60 chars must FAIL (old prefix-only loophole is closed)
        tampered = (
            "novel retrieval-augmented architecture that outperforms BM25 "
            "by 99 points on image classification tasks"
        )

        loc = _locate_quote_in_source(good_quote, source)
        self.assertIsNotNone(loc)
        self.assertEqual(loc["match_type"], "exact")
        self.assertEqual(source[loc["char_start"] : loc["char_end"]], good_quote)
        self.assertTrue(_verify_quote(good_quote, source))
        self.assertFalse(_verify_quote(tampered, source))

    def test_quote_locator_normalizes_ligatures_and_whitespace(self) -> None:
        source = "An ef\ufb01cient   method\nfor retrieval."
        self.assertTrue(_verify_quote("An efficient method for retrieval.", source))

    def test_coverage_marks_truncated_full_text_as_partial(self) -> None:
        paper = {
            "abstract_only": False,
            "source_coverage": {"status": "full_text", "chars_extracted": 12000, "truncated": False},
        }
        status = _update_coverage_chars_analyzed(paper, analyzed_len=3500, full_text_len=12000)
        self.assertEqual(status, "partial_full_text")
        self.assertTrue(paper["source_coverage"]["truncated"])
        self.assertEqual(paper["source_coverage"]["chars_analyzed"], 3500)

    def test_combined_summarizer_extracts_claims_and_falls_back_on_bad_claims(self) -> None:
        paper = {
            "paper_id": "p1",
            "title": "RAG Study",
            "abstract": "RAG combines retrieval and generation.",
            "full_text": "RAG combines retrieval and generation.",
            "abstract_only": True,
            "source_coverage": {"status": "abstract_only"},
        }
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = SimpleNamespace(
            content=json.dumps({
                "tldr": "RAG combines retrieval with LLMs.",
                "problem": "Hallucinations.",
                "method": "Dense retrieval + seq2seq.",
                "findings": "Improves QA accuracy.",
                "limitations": "Abstract only.",
                "claims": [
                    {
                        "claim_text": "RAG combines dense retrieval with seq2seq generation.",
                        "claim_type": "method",
                        "scope": "abstract-only",
                        "section_hint": "Abstract",
                    }
                ],
            })
        )
        with (
            patch("llm.agents.summarizer._get_llm", return_value=mock_llm),
            patch("llm.agents.summarizer.time.sleep", return_value=None),
        ):
            summary, claims, ok = _summarize_single_paper(paper, model="llama-3.1-8b-instant")
        self.assertTrue(ok)
        self.assertEqual(summary["tldr"], "RAG combines retrieval with LLMs.")
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["claim_type"], "method")

        # Malformed claims fall back cleanly to summary-only
        mock_llm.invoke.return_value = SimpleNamespace(
            content=json.dumps({
                "tldr": "Summary only.",
                "problem": "P",
                "method": "M",
                "findings": "F",
                "limitations": "L",
                "claims": "not-a-list",
            })
        )
        with (
            patch("llm.agents.summarizer._get_llm", return_value=mock_llm),
            patch("llm.agents.summarizer.time.sleep", return_value=None),
        ):
            summary2, claims2, ok2 = _summarize_single_paper(paper)
        self.assertTrue(ok2)
        self.assertEqual(summary2["tldr"], "Summary only.")
        self.assertEqual(claims2, [])

    def test_structured_synthesis_parses_json_and_falls_back_to_plain_text(self) -> None:
        papers = [
            {
                "title": "Paper A",
                "abstract_only": True,
                "source_coverage": {"status": "abstract_only"},
                "summary": {"tldr": "A", "method": "M1", "findings": "F1", "limitations": "L1"},
            }
        ]
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = SimpleNamespace(
            content=json.dumps({
                "summary_paragraph": "Overall synthesis.",
                "evidence_summary": "Abstract-only evidence.",
                "key_findings": [{"finding": "F1", "paper_indices": [1], "basis": "abstract_only"}],
                "interpretation": "Possible direction.",
                "disagreements": ["Paper A uses M1 while baselines vary."],
                "limitations": ["Abstract-only review."],
                "research_gaps": ["Not found within this search scope: long-horizon evaluation."],
                "search_scope_note": "Based on 1 abstract-only paper.",
            })
        )
        with patch("llm.agents.summarizer._get_llm", return_value=mock_llm):
            synth, structured, ok = _generate_synthesis(papers, "RAG")
        self.assertTrue(ok)
        self.assertEqual(synth, "Overall synthesis.")
        self.assertEqual(len(structured["disagreements"]), 1)
        self.assertIn("Not found within this search scope", structured["research_gaps"][0])

    def test_claim_verifier_dataset_cases_and_contradiction_retention(self) -> None:
        dataset = json.loads(Path("llm/eval/dataset.json").read_text(encoding="utf-8"))
        unconfigured_jev = JevDecisionClient(api_key="")
        for case in dataset["claim_verification_cases"]:
            paper = {
                "paper_id": case["name"],
                "title": case["name"],
                "abstract_only": case["source_coverage_status"] == "abstract_only",
                "source_coverage": {"status": case["source_coverage_status"]},
                "evidence_spans": [
                    {
                        "span_id": "ev_1",
                        "section": "Results",
                        "text": case["excerpt"],
                    }
                ],
                "full_text": case["excerpt"],
            }
            res = verify_single_claim(
                {"claim_text": case["claim_text"], "claim_type": "factual"},
                paper,
                jev_client=unconfigured_jev,
            )
            self.assertEqual(res["verification_status"], case["expected_status"], msg=case["name"])

    def test_verify_claims_node_uses_summary_fallback_and_formatter_renders_sections(self) -> None:
        state = {
            "papers_completed": [
                {
                    "paper_id": "p1",
                    "title": "RAG Paper",
                    "authors": ["Alice Smith"],
                    "year": 2025,
                    "source": "arxiv",
                    "abstract_only": False,
                    "source_coverage": {"status": "full_text"},
                    "full_text": "RAG improves open-domain question answering accuracy using dense retrieval.",
                    "summary": {
                        "tldr": "RAG helps QA.",
                        "findings": "RAG improves open-domain question answering accuracy using dense retrieval.",
                        "method": "Dense retrieval.",
                        "limitations": "N/A",
                    },
                    "evidence_spans": [
                        {
                            "span_id": "ev_abc",
                            "section": "Results",
                            "text": "RAG improves open-domain question answering accuracy using dense retrieval.",
                        }
                    ],
                    "quotes": [
                        {
                            "quote": "RAG improves open-domain question answering accuracy using dense retrieval.",
                            "section": "Results",
                        }
                    ],
                    "claims": [],
                }
            ]
        }
        with patch("llm.agents.claim_verifier.get_jev_client", return_value=JevDecisionClient(api_key="")):
            verified = verify_claims(state)
        self.assertEqual(verified["branch_statuses"]["claim_verifier"], "completed")
        self.assertGreaterEqual(verified["claim_verification_summary"]["supported"], 1)

        out = format_output(
            {
                "topic": "RAG",
                "papers_completed": verified["papers_completed"],
                "synthesis": "Overall synth.",
                "structured_synthesis": {
                    "summary_paragraph": "Overall synth.",
                    "evidence_summary": "Full-text evidence.",
                    "interpretation": "Promising approach.",
                    "disagreements": ["Conflict between dense and sparse results."],
                    "limitations": ["Small sample."],
                    "research_gaps": ["Not found within this search scope: multilingual eval."],
                    "search_scope_note": "1 full text paper.",
                },
                "claim_verification_summary": verified["claim_verification_summary"],
                "branch_statuses": {"claim_verifier": "completed", "rag_indexing": "skipped"},
                "errors": [],
            }
        )
        md = out["formatted_output"]
        self.assertIn("Source coverage:", md)
        self.assertIn("Interpretation", md)
        self.assertIn("Disagreements & Contradictions", md)
        self.assertIn("Verified Claims", md)
        self.assertIn("rag_indexing=skipped", md)

    def test_graph_includes_verify_claims_node(self) -> None:
        compiled = build_graph()
        self.assertIn("verify_claims", compiled.nodes)

    def test_graph_waits_for_both_parallel_branches_before_formatting(self) -> None:
        execution_order: list[str] = []

        def fake_gen(state):
            execution_order.append("generate_queries")
            return {"search_queries": ["rag"], "status": "queries_generated"}

        def fake_retrieve(state):
            execution_order.append("retrieve_papers")
            return {"papers": [{"paper_id": "p1", "title": "Paper 1"}], "status": "papers_retrieved"}

        def fake_fulltext(state):
            execution_order.append("fetch_fulltext")
            return {"papers_with_text": [{"paper_id": "p1", "title": "Paper 1", "abstract": "A"}], "status": "fulltext_fetched"}

        def fake_sum(state):
            execution_order.append("summarize_papers")
            return {"papers_completed": [{"paper_id": "p1", "title": "Paper 1", "summary": {"tldr": "T"}}], "synthesis": "S", "status": "summarized"}

        def fake_quotes(state):
            execution_order.append("extract_quotes")
            return {"papers_completed": [{"paper_id": "p1", "title": "Paper 1", "summary": {"tldr": "T"}, "quotes": []}], "status": "quotes_extracted"}

        def fake_verify(state):
            execution_order.append("verify_claims")
            return {"papers_completed": [{"paper_id": "p1", "title": "Paper 1", "summary": {"tldr": "T"}, "quotes": [], "claims": [{"claim_text": "C"}]}], "status": "claims_verified"}

        def fake_rag(state):
            execution_order.append("index_papers_rag")
            return {"rag_indexed": True, "rag_status": "indexed", "rag_chunk_count": 3, "branch_statuses": {"rag_indexing": "completed"}, "status": "rag_indexed"}

        def fake_format(state):
            execution_order.append("format_output")
            return {"papers_completed": state["papers_completed"], "formatted_output": "# Done", "status": "complete"}

        with (
            patch("llm.pipeline.graph.generate_queries", side_effect=fake_gen),
            patch("llm.pipeline.graph.retrieve_papers", side_effect=fake_retrieve),
            patch("llm.pipeline.graph.fetch_fulltext", side_effect=fake_fulltext),
            patch("llm.pipeline.graph.summarize_papers", side_effect=fake_sum),
            patch("llm.pipeline.graph.extract_quotes", side_effect=fake_quotes),
            patch("llm.pipeline.graph.verify_claims", side_effect=fake_verify),
            patch("llm.pipeline.graph.index_papers_for_rag", side_effect=fake_rag),
            patch("llm.pipeline.graph.format_output", side_effect=fake_format),
            patch("llm.pipeline.graph._should_retry_retrieval", return_value="continue"),
        ):
            compiled = build_graph()
            final = compiled.invoke({"topic": "RAG", "retry_count": 0, "errors": [], "branch_statuses": {}})

        self.assertEqual(execution_order.count("format_output"), 1)
        self.assertLess(execution_order.index("verify_claims"), execution_order.index("format_output"))
        self.assertLess(execution_order.index("index_papers_rag"), execution_order.index("format_output"))
        self.assertEqual(final["papers_completed"][0]["claims"][0]["claim_text"], "C")
        self.assertEqual(final["rag_status"], "indexed")


if __name__ == "__main__":
    unittest.main()
