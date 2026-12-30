"""Unit tests for automatic long-term memory extraction and Jev importance gating."""

from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

from llm.memory import extract_memories_from_turn
from llm.providers.jev import JevDecisionClient


class TestMemoryExtractorAndJevGate(unittest.TestCase):
    def test_skips_trivial_turns_and_missing_key(self) -> None:
        self.assertEqual(extract_memories_from_turn("thanks!"), [])
        with patch("llm.memory.extractor.settings.groq_api_key", ""):
            self.assertEqual(
                extract_memories_from_turn("Always prefer peer-reviewed papers after 2022."),
                [],
            )

    def test_filters_secrets_invalid_kinds_and_applies_jev_gate(self) -> None:
        groq_payload = {
            "candidates": [
                {
                    "kind": "preference",
                    "content": "Prefer comparison tables and APA citations in literature syntheses.",
                    "importance": 0.85,
                    "rationale": "Explicit formatting preference.",
                },
                {
                    "kind": "fact",
                    "content": "One-off detail about table 2 score.",
                    "importance": 0.72,
                    "rationale": "Low durability.",
                },
                {
                    "kind": "fact",
                    "content": "Use API key sk-1234567890abcdefghijklmnop for future runs.",
                    "importance": 0.95,
                    "rationale": "Should be blocked by secret filter.",
                },
                {
                    "kind": "unknown_kind",
                    "content": "Some unsupported classification kind item.",
                    "importance": 0.95,
                },
            ]
        }
        fake_jev = MagicMock()
        # First candidate passes gate (0.88), second fails gate (0.35)
        fake_jev.score_memory_importance.side_effect = [0.88, 0.35]

        with patch("llm.memory.extractor.settings.groq_api_key", "fake-groq"), patch(
            "llm.memory.extractor.ChatGroq"
        ) as mock_groq:
            mock_groq.return_value.invoke.return_value = MagicMock(content=json.dumps(groq_payload))
            accepted = extract_memories_from_turn(
                user_message="Going forward, please use comparison tables and APA citations.",
                assistant_message="Understood.",
                topic="RAG Evaluation",
                importance_threshold=0.7,
                jev_client=fake_jev,
            )

        self.assertEqual(len(accepted), 1)
        self.assertEqual(accepted[0].kind, "preference")
        self.assertEqual(accepted[0].gated_by, "jev")
        self.assertAlmostEqual(accepted[0].importance, 0.88)

    def test_falls_back_to_groq_importance_when_jev_unavailable(self) -> None:
        groq_payload = {
            "candidates": [
                {
                    "kind": "decision",
                    "content": "Exclude synthetic-only benchmarks from the review.",
                    "importance": 0.82,
                    "rationale": "Explicit scoping decision.",
                },
                {
                    "kind": "fact",
                    "content": "User asked briefly about BM25.",
                    "importance": 0.62,
                    "rationale": "Transient.",
                },
            ]
        }
        fake_jev = MagicMock()
        fake_jev.score_memory_importance.return_value = None

        with patch("llm.memory.extractor.settings.groq_api_key", "fake-groq"), patch(
            "llm.memory.extractor.ChatGroq"
        ) as mock_groq:
            mock_groq.return_value.invoke.return_value = MagicMock(content=json.dumps(groq_payload))
            accepted = extract_memories_from_turn(
                user_message="Let's exclude synthetic-only benchmarks going forward.",
                jev_client=fake_jev,
            )

        self.assertEqual(len(accepted), 1)
        self.assertEqual(accepted[0].gated_by, "groq_fallback")
        self.assertAlmostEqual(accepted[0].importance, 0.82)

    def test_jev_score_memory_importance_decisions_and_legacy_modes(self) -> None:
        # Decisions API mode
        jev_decisions = JevDecisionClient(
            api_key="k",
            base_url="https://openrouter.ai/api/alpha/decisions",
            model="typesafe/jev-1.14",
        )
        with patch.object(
            jev_decisions,
            "_call_typed_decisions",
            return_value={
                "answers": {
                    "save_memory": {
                        "choice": "save",
                        "probabilities": {"save": 0.91, "discard": 0.09},
                    }
                }
            },
        ):
            score = jev_decisions.score_memory_importance("Prefer APA citations", "preference")
            self.assertAlmostEqual(score, 0.91)

        # Legacy chat mode
        jev_legacy = JevDecisionClient(
            api_key="k",
            base_url="https://example.com/v1",
            model="jev-legacy",
        )
        with patch.object(
            jev_legacy,
            "_call_decision",
            return_value=json.dumps({"importance": 0.8, "keep": False}),
        ):
            capped = jev_legacy.score_memory_importance("Just saying hello", "fact")
            self.assertLess(capped, 0.5)


if __name__ == "__main__":
    unittest.main()
