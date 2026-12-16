"""Unit tests for llm/agents/ (orchestrator, retrieval, fulltext, quote_extractor, formatter)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from llm.agents.formatter import _format_authors_apa, _generate_apa_citation, format_output
from llm.agents.fulltext import _extract_sections, _is_garbled, _is_safe_public_url
from llm.agents.orchestrator import generate_queries
from llm.agents.quote_extractor import _verify_quote
from llm.agents.retrieval import _deduplicate, _rank_papers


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


if __name__ == "__main__":
    unittest.main()
