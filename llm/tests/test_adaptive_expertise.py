"""Unit tests for adaptive expertise levels, topic breadth analysis, subtopics, and simplify_report."""

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

from llm.agents.retrieval import _rank_papers
from llm.agents.topic_refiner import (
    analyze_topic_scope,
    normalize_expertise_level,
    simplify_report,
    suggest_subtopics,
)
from llm.providers.jev import JevDecisionClient


class TestAdaptiveExpertise(unittest.TestCase):
    def test_topic_breadth_heuristic_and_jev_decisions(self) -> None:
        self.assertEqual(normalize_expertise_level("BEGINNER"), "beginner")
        self.assertEqual(normalize_expertise_level("unknown"), "intermediate")

        unconf = JevDecisionClient(api_key="")
        broad = analyze_topic_scope("transformers", jev_client=unconf)
        self.assertTrue(broad["is_broad"])
        self.assertEqual(broad["provider"], "heuristic")

        focused = analyze_topic_scope("LoRA vs QLoRA memory efficiency on 7B LLMs", jev_client=unconf)
        self.assertFalse(focused["is_broad"])

        jev_dec = JevDecisionClient(
            api_key="k",
            base_url="https://openrouter.ai/api/alpha/decisions",
            model="typesafe/jev-1.14",
        )
        with patch.object(
            jev_dec,
            "_call_typed_decisions",
            return_value={"answers": {"breadth": {"choice": "broad"}}},
        ):
            res = analyze_topic_scope("attention", jev_client=jev_dec)
            self.assertTrue(res["is_broad"])
            self.assertEqual(res["provider"], "jev")

    def test_suggest_subtopics_groq_and_fallback(self) -> None:
        with patch("llm.agents.topic_refiner.settings.groq_api_key", ""):
            fb = suggest_subtopics("transformers", expertise_level="beginner", count=4)
            self.assertEqual(fb["provider"], "fallback")
            self.assertEqual(len(fb["subtopics"]), 4)
            self.assertEqual(fb["expertise_level"], "beginner")

        payload = {
            "subtopics": [
                {"title": "Sparse attention for long context", "why": "Cuts quadratic attention cost."},
                {"title": "State-space models vs Transformers", "why": "Compares Mamba and attention."},
            ]
        }
        with patch("llm.agents.topic_refiner.settings.groq_api_key", "fake"), patch(
            "llm.agents.topic_refiner.ChatGroq"
        ) as mock_groq:
            mock_groq.return_value.invoke.return_value = MagicMock(content=json.dumps(payload))
            res = suggest_subtopics("transformers", expertise_level="advanced", count=4)
            self.assertEqual(res["provider"], "groq")
            self.assertEqual(len(res["subtopics"]), 2)

    def test_ranking_adapts_for_beginner_vs_advanced(self) -> None:
        papers = [
            {
                "title": "A Survey of Transformer Architectures",
                "abstract": "Comprehensive overview of transformers.",
                "year": 2021,
                "citation_count": 5000,
            },
            {
                "title": "Micro-Kernel Fused Attention",
                "abstract": "Fast attention kernel benchmarks.",
                "year": 2026,
                "citation_count": 5,
            },
        ]
        beg = _rank_papers([dict(p) for p in papers], "transformers", max_papers=2, expertise_level="beginner")
        self.assertIn("Survey", beg[0]["title"])

        adv = _rank_papers([dict(p) for p in papers], "attention kernel", max_papers=2, expertise_level="advanced")
        self.assertIn("Micro-Kernel", adv[0]["title"])

    def test_simplify_report_groq_and_fallback(self) -> None:
        papers = [{"title": "Paper A", "year": 2024, "summary": {"tldr": "Makes attention faster."}}]
        with patch("llm.agents.topic_refiner.settings.groq_api_key", ""):
            fb = simplify_report("attention", "Technical synthesis.", papers)
            self.assertEqual(fb["provider"], "fallback")
            self.assertIn("Paper A", fb["start_here"][0])

        mock_out = {
            "plain_summary": "Researchers found a faster way for AI models to read long text.",
            "analogies": ["Like scanning an index instead of re-reading every page."],
            "glossary": [{"term": "Attention", "definition": "How a model focuses on relevant words."}],
            "start_here": ["Paper A — simple intro to speedups."],
        }
        with patch("llm.agents.topic_refiner.settings.groq_api_key", "fake"), patch(
            "llm.agents.topic_refiner.ChatGroq"
        ) as mock_groq:
            mock_groq.return_value.invoke.return_value = MagicMock(content=json.dumps(mock_out))
            res = simplify_report("attention", "Technical synthesis.", papers)
            self.assertEqual(res["provider"], "groq")
            self.assertEqual(len(res["glossary"]), 1)


if __name__ == "__main__":
    unittest.main()
