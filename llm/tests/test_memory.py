"""Unit tests for llm.memory token budgeting, rolling summarization, and context assembly."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from llm.memory import (
    MemoryContextAssembler,
    RollingSummarizer,
    TokenBudget,
    TokenBudgetManager,
    estimate_message_tokens,
    estimate_tokens,
    trim_text_to_tokens,
)


class TestMemoryAndTokenBudget(unittest.TestCase):
    def test_estimate_and_trim_tokens(self) -> None:
        self.assertEqual(estimate_tokens(""), 0)
        self.assertGreater(estimate_tokens("hello world test"), 0)
        self.assertGreater(estimate_message_tokens("user", "hi"), estimate_tokens("hi"))

        trimmed, truncated = trim_text_to_tokens("a" * 200, max_tokens=10)
        self.assertTrue(truncated)
        self.assertLessEqual(len(trimmed), 40)

        untouched, truncated2 = trim_text_to_tokens("short", max_tokens=10)
        self.assertFalse(truncated2)
        self.assertEqual(untouched, "short")

    def test_trim_messages_oldest_first(self) -> None:
        mgr = TokenBudgetManager(TokenBudget())
        msgs = [
            {"id": f"m{i}", "role": "user" if i % 2 == 0 else "assistant", "content": "x" * 120}
            for i in range(6)
        ]
        # Each message is ~35 tokens -> budget of 80 keeps the newest 2
        trimmed, truncated = mgr.trim_messages_to_budget(msgs, available_tokens=80)
        self.assertTrue(truncated)
        self.assertEqual(len(trimmed), 2)
        self.assertEqual([m["id"] for m in trimmed], ["m4", "m5"])

    def test_rolling_summarizer_triggers_and_falls_back(self) -> None:
        summarizer = RollingSummarizer(max_messages_before_summary=4, summary_max_tokens=120)
        short = [{"id": "1", "role": "user", "content": "Hi"}]
        self.assertFalse(summarizer.needs_summary(short))

        long_msgs = [
            {"id": f"m{i}", "role": "user" if i % 2 == 0 else "assistant", "content": f"Turn {i} about RAG"}
            for i in range(5)
        ]
        self.assertTrue(summarizer.needs_summary(long_msgs))

        rolling = summarizer.summarize(
            thread_id="t1",
            messages=long_msgs,
            existing_summary="Prior summary",
            use_llm=False,
        )
        self.assertIn("Prior summary", rolling.summary_text)
        self.assertEqual(rolling.through_message_id, "m4")

        with patch("llm.memory.summarizer.settings.groq_api_key", "fake-key"), patch(
            "llm.memory.summarizer.ChatGroq"
        ) as mock_groq:
            mock_groq.return_value.invoke.side_effect = RuntimeError("timeout")
            fallback = summarizer.summarize("t1", long_msgs, use_llm=True)
            self.assertIn("Topics discussed:", fallback.summary_text)

    def test_context_assembler_caps_slots_and_formats_sections(self) -> None:
        budget = TokenBudget(
            max_total_tokens=2000,
            reserved_for_response=400,
            max_rag_tokens=100,
            max_memory_tokens=30,
            max_summary_tokens=60,
            max_history_tokens=200,
        )
        summarizer = RollingSummarizer(max_messages_before_summary=6)
        assembler = MemoryContextAssembler(budget=budget, summarizer=summarizer)
        msgs = [
            {"id": f"m{i}", "role": "user" if i % 2 == 0 else "assistant", "content": f"Question {i} on citations"}
            for i in range(8)
        ]
        ctx = assembler.assemble(
            thread_id="t-1",
            raw_messages=msgs,
            rag_context="r" * 1000,
            long_term_memories=["Prefer concise bullet answers.", "x" * 400],
            use_llm_summary=False,
        )
        self.assertTrue(ctx.summary_updated)
        self.assertIsNotNone(ctx.summary_through_message_id)
        self.assertTrue(ctx.is_truncated)
        self.assertLessEqual(len(ctx.rag_context), 400)
        self.assertEqual(len(ctx.memories), 1)
        prompt = assembler.format_prompt_sections(ctx)
        self.assertIn("[USER PREFERENCES & CONTEXT", prompt)
        self.assertIn("[CONVERSATION SUMMARY]", prompt)
        self.assertIn("[RECENT CONVERSATION]", prompt)


if __name__ == "__main__":
    unittest.main()
