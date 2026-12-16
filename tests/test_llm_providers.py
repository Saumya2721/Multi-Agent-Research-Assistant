"""Unit tests for llm/providers/jev.py."""

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

from llm.providers.jev import JevDecisionClient, _extract_json


class TestJevProvider(unittest.TestCase):
    def test_extract_json_handles_fences_and_think_tags(self) -> None:
        raw = "<think>reasoning</think>\n```json\n{\"queries\": [\"rag llm\"]}\n```"
        self.assertEqual(_extract_json(raw), {"queries": ["rag llm"]})

    def test_unconfigured_client_uses_fallbacks(self) -> None:
        client = JevDecisionClient(api_key="", base_url="https://api.jev.ai/v1")
        self.assertFalse(client.is_configured)
        self.assertIsNone(client.generate_queries("RAG", max_queries=3))
        papers = [{"title": "A"}, {"title": "B"}, {"title": "C"}]
        self.assertEqual(len(client.rerank_papers("RAG", papers, max_papers=2)), 2)
        self.assertTrue(client.should_broaden("RAG", paper_count=1, retry_count=0, max_retries=1))
        self.assertFalse(client.should_broaden("RAG", paper_count=1, retry_count=1, max_retries=1))
        self.assertEqual(client.route_followup_intent("Explain", "RAG")["intent"], "rag_lookup")

    @patch("llm.providers.jev.requests.post")
    def test_configured_client_parses_queries_and_rerank(self, mock_post: MagicMock) -> None:
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "choices": [{"message": {"content": json.dumps({"queries": ["q1", "q2"]})}}]
        }
        mock_post.return_value = resp

        client = JevDecisionClient(api_key="test-key", base_url="https://api.jev.ai/v1")
        self.assertEqual(client.generate_queries("RAG", max_queries=3), ["q1", "q2"])

        resp.json.return_value = {
            "choices": [{"message": {"content": json.dumps({"ranked_indices": [1, 0]})}}]
        }
        reranked = client.rerank_papers("RAG", [{"title": "First"}, {"title": "Second"}], max_papers=2)
        self.assertEqual([p["title"] for p in reranked], ["Second", "First"])

    @patch("llm.providers.jev.requests.post", side_effect=RuntimeError("timeout"))
    def test_configured_client_falls_back_on_error(self, _mock_post: MagicMock) -> None:
        client = JevDecisionClient(api_key="test-key", base_url="https://api.jev.ai/v1")
        self.assertIsNone(client.generate_queries("RAG", max_queries=3))
        self.assertFalse(client.probe()["ok"])


if __name__ == "__main__":
    unittest.main()
