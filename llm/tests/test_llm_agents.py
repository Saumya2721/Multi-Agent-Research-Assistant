"""Unit tests for llm/agents/ (orchestrator, retrieval, fulltext, quote_extractor, formatter)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from llm.agents.formatter import _format_authors_apa, _generate_apa_citation, format_output
from llm.agents.fulltext import _extract_sections, _is_garbled, _is_safe_public_url, fetch_fulltext
from llm.agents.orchestrator import generate_queries
from llm.agents.quote_extractor import _get_llm as _quote_get_llm, _verify_quote
from llm.agents.retrieval import _deduplicate, _rank_papers, retrieve_papers
from llm.agents.summarizer import _get_llm as _sum_get_llm
from llm.core.state import _merge_dicts, _merge_lists


class TestLlmAgents(unittest.TestCase):
    def test_orchestrator_uses_jev_queries_when_available(self) -> None:
        with patch("llm.agents.orchestrator.get_jev_client") as mock_get:
            mock_get.return_value.generate_queries.return_value = ["query one", "query two"]
            out = generate_queries({"topic": "RAG", "retry_count": 0, "max_queries": 2})
            self.assertEqual(out["search_queries"], ["query one", "query two"])
            self.assertEqual(out["status"], "queries_generated")

    def test_retrieval_deduplicate_and_rank(self) -> None:
        papers = [
            {"title": "Retrieval Augmented Generation", "doi": "10.1/a", "year": 2024, "citation_count": 50, "abstract": "RAG"},
            {"title": "Retrieval Augmented Generation!", "doi": "10.1/a", "year": 2024, "citation_count": 50, "abstract": "RAG"},
            {"title": "Graph Neural Networks", "doi": "10.1/b", "year": 2020, "citation_count": 10, "abstract": "GNN"},
        ]
        unique = _deduplicate(papers)
        self.assertEqual(len(unique), 2)
        ranked = _rank_papers(unique, "Retrieval Augmented Generation", max_papers=2)
        self.assertEqual(ranked[0]["doi"], "10.1/a")

    def test_fulltext_helpers_and_ssrf(self) -> None:
        self.assertFalse(_is_safe_public_url("http://127.0.0.1/a.pdf"))
        self.assertFalse(_is_safe_public_url("ftp://example.com/a.pdf"))
        self.assertTrue(_is_garbled(""))
        self.assertFalse(_is_garbled("This is clean academic English text."))
        sections = _extract_sections("1. Introduction\nHello world.\n2. Conclusion\nDone.")
        self.assertIn("1. Introduction", sections)
        self.assertIn("2. Conclusion", sections)

    def test_quote_verification(self) -> None:
        source = "We propose a novel retrieval-augmented architecture for open-domain QA."
        self.assertTrue(_verify_quote("novel retrieval-augmented architecture", source))
        self.assertFalse(_verify_quote("hallucinated claim not in paper", source))

    def test_formatter_apa_and_markdown_output(self) -> None:
        self.assertEqual(_format_authors_apa(["Alice Smith", "Bob Jones"]), "Smith, A., & Jones, B.")
        citation = _generate_apa_citation(
            {"authors": ["Alice Smith"], "year": 2024, "title": "Paper", "venue": "NeurIPS", "doi": "10.1/x"}
        )
        self.assertIn("Smith, A. (2024). Paper. *NeurIPS*. https://doi.org/10.1/x", citation)

        result = format_output(
            {
                "topic": "Test Topic",
                "papers_completed": [
                    {
                        "title": "Paper",
                        "authors": ["Alice Smith"],
                        "year": 2024,
                        "source": "arxiv",
                        "abstract_only": False,
                        "summary": {"tldr": "TLDR"},
                        "quotes": [{"quote": "Exact", "section": "Intro"}],
                    }
                ],
                "synthesis": "Overall synthesis.",
                "errors": [],
            }
        )
        self.assertEqual(result["status"], "complete")
        self.assertIn("## Topic: Test Topic", result["formatted_output"])
        self.assertIn("Overall synthesis.", result["formatted_output"])

    def test_state_reducers_dedup_by_value_and_merge_dicts(self) -> None:
        left = [{"doi": "10.1/a", "title": "Paper A"}]
        right = [{"doi": "10.1/a", "title": "Paper A copy"}, {"paper_id": "p2", "source": "arxiv", "title": "Paper B"}]
        merged = _merge_lists(left, right)
        self.assertEqual(len(merged), 2)
        self.assertEqual(_merge_dicts({"summarizer": "completed"}, {"rag_indexing": "skipped"}), {
            "summarizer": "completed",
            "rag_indexing": "skipped",
        })

    def test_fetch_fulltext_populates_source_coverage_and_ssrf_reason(self) -> None:
        out = fetch_fulltext(
            {
                "papers": [
                    {"paper_id": "p-no-pdf", "title": "No PDF", "abstract": "Short abstract.", "pdf_url": None},
                    {"paper_id": "p-ssrf", "title": "Unsafe", "abstract": "Abs.", "pdf_url": "http://127.0.0.1/x.pdf"},
                ]
            }
        )
        p1, p2 = out["papers_with_text"]
        self.assertEqual(p1["source_coverage"]["status"], "abstract_only")
        self.assertEqual(p1["source_coverage"]["acquisition_error"], "no_pdf_url")
        self.assertEqual(p2["source_coverage"]["acquisition_error"], "unsafe_url_blocked")
        self.assertEqual(out["branch_statuses"]["fulltext"], "partial")

    def test_retrieve_papers_tracks_provider_errors_vs_empty(self) -> None:
        with (
            patch("llm.agents.retrieval._fetch_arxiv", return_value=([{"paper_id": "a1", "title": "RAG Paper", "abstract": "RAG", "year": 2025, "source": "arxiv"}], None)),
            patch("llm.agents.retrieval._fetch_semantic_scholar", return_value=([], "HTTP 503")),
            patch("llm.agents.retrieval._fetch_crossref", return_value=([], None)),
        ):
            out = retrieve_papers({"topic": "RAG", "search_queries": ["RAG"], "max_papers": 5})
        self.assertEqual(out["retrieval_diagnostics"]["arxiv"]["status"], "ok")
        self.assertEqual(out["retrieval_diagnostics"]["semantic_scholar"]["status"], "error")
        self.assertEqual(out["retrieval_diagnostics"]["crossref"]["status"], "ok")
        self.assertEqual(out["branch_statuses"]["retrieval"], "partial")

    def test_per_run_model_isolation_in_summarizer_and_quote_extractor(self) -> None:
        with (
            patch("llm.agents.summarizer.ChatGroq") as mock_sum_llm,
            patch("llm.agents.quote_extractor.ChatGroq") as mock_quote_llm,
        ):
            _sum_get_llm("llama-3.1-8b-instant")
            _quote_get_llm("llama-3.3-70b-versatile")
            self.assertEqual(mock_sum_llm.call_args.kwargs["model"], "llama-3.1-8b-instant")
            self.assertEqual(mock_quote_llm.call_args.kwargs["model"], "llama-3.3-70b-versatile")

    def test_formatter_renders_partial_full_text_disclosure(self) -> None:
        result = format_output(
            {
                "topic": "Coverage Test",
                "papers_completed": [
                    {
                        "title": "Long PDF",
                        "authors": ["Alice Smith"],
                        "year": 2025,
                        "source": "arxiv",
                        "abstract_only": False,
                        "source_coverage": {"status": "partial_full_text"},
                        "summary": {"tldr": "Partial."},
                        "quotes": [],
                    }
                ],
                "synthesis": "Synth.",
                "errors": [],
            }
        )
        self.assertIn("*(partial full text)*", result["formatted_output"])


if __name__ == "__main__":
    unittest.main()
