"""Token estimation and per-slot budget enforcement for multi-turn RAG chat."""

from __future__ import annotations

from llm.memory.schemas import TokenBudget


def estimate_tokens(text: str) -> int:
    """Rough GPT/Llama token estimate: ~4 characters per token."""
    if not text:
        return 0
    return max(1, len(text) // 4)


def estimate_message_tokens(role: str, content: str) -> int:
    """Estimate tokens for one message including role/format overhead."""
    return 4 + estimate_tokens(role) + estimate_tokens(content)


def trim_text_to_tokens(text: str, max_tokens: int) -> tuple[str, bool]:
    """Clip a text block cleanly to max_tokens. Returns (text, was_truncated)."""
    if max_tokens <= 0 or not text:
        return "", bool(text)
    max_chars = max_tokens * 4
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars].rstrip(), True


class TokenBudgetManager:
    """Enforces bounded token budgets across RAG, memories, summary, and history."""

    def __init__(self, budget: TokenBudget | None = None) -> None:
        self.budget = budget or TokenBudget()

    def get_available_for_history(self) -> int:
        ceiling = (
            self.budget.max_total_tokens
            - self.budget.reserved_for_response
            - self.budget.max_summary_tokens
            - self.budget.max_memory_tokens
        )
        return max(0, min(self.budget.max_history_tokens, ceiling))

    def trim_messages_to_budget(
        self,
        messages: list[dict],
        available_tokens: int,
    ) -> tuple[list[dict], bool]:
        """Trim oldest messages until remaining messages fit within available_tokens."""
        trimmed = list(messages)
        was_truncated = False
        while trimmed:
            used = sum(
                estimate_message_tokens(m.get("role", ""), m.get("content", ""))
                for m in trimmed
            )
            if used <= available_tokens:
                break
            trimmed.pop(0)
            was_truncated = True
        return trimmed, was_truncated

    def calculate_context_tokens(
        self,
        messages: list[dict],
        summary: str = "",
        memories: list[str] | None = None,
        rag_context: str = "",
    ) -> int:
        total = sum(
            estimate_message_tokens(m.get("role", ""), m.get("content", ""))
            for m in messages
        )
        if summary:
            total += estimate_tokens(summary)
        if memories:
            total += sum(estimate_tokens(m) for m in memories)
        if rag_context:
            total += estimate_tokens(rag_context)
        return total
