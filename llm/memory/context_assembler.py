"""Assembles token-budgeted multi-turn RAG context from memories, summary, history, and chunks."""

from __future__ import annotations

from llm.memory.schemas import MemoryContext, MemoryMessage, TokenBudget
from llm.memory.summarizer import RollingSummarizer
from llm.memory.token_budget import (
    TokenBudgetManager,
    estimate_message_tokens,
    estimate_tokens,
    trim_text_to_tokens,
)


class MemoryContextAssembler:
    """Combines long-term memories, rolling summary, recent chat, and RAG excerpts within budget."""

    def __init__(
        self,
        budget: TokenBudget | None = None,
        summarizer: RollingSummarizer | None = None,
    ) -> None:
        self.budget = budget or TokenBudget()
        self.summarizer = summarizer or RollingSummarizer()
        self.manager = TokenBudgetManager(self.budget)

    def assemble(
        self,
        thread_id: str,
        raw_messages: list[dict],
        rag_context: str = "",
        existing_summary: str = "",
        long_term_memories: list[str] | None = None,
        model: str | None = None,
        window_size: int = 6,
        use_llm_summary: bool = True,
    ) -> MemoryContext:
        final_summary = existing_summary.strip() or None
        summary_updated = False
        summary_through_id: str | None = None
        remaining_msgs = list(raw_messages)

        # 1. Rolling summary step when thread grows long
        if self.summarizer.needs_summary(raw_messages):
            keep_count = min(window_size, max(1, self.summarizer.max_messages_before_summary // 2))
            older = raw_messages[:-keep_count] if keep_count < len(raw_messages) else raw_messages
            rolling = self.summarizer.summarize(
                thread_id=thread_id,
                messages=older,
                existing_summary=existing_summary,
                model=model,
                use_llm=use_llm_summary,
            )
            final_summary = rolling.summary_text
            summary_updated = True
            summary_through_id = rolling.through_message_id
            remaining_msgs = raw_messages[-keep_count:] if keep_count > 0 else []
        elif len(remaining_msgs) > window_size:
            remaining_msgs = remaining_msgs[-window_size:]

        # 2. Trim each slot to its configured token cap
        if final_summary:
            final_summary, sum_trunc = trim_text_to_tokens(final_summary, self.budget.max_summary_tokens)
        else:
            sum_trunc = False

        safe_rag, rag_trunc = trim_text_to_tokens(rag_context, self.budget.max_rag_tokens)

        capped_memories: list[str] = []
        mem_used = 0
        for item in long_term_memories or []:
            text = str(item).strip()
            if not text:
                continue
            cost = estimate_tokens(text)
            if mem_used + cost > self.budget.max_memory_tokens:
                break
            capped_memories.append(text)
            mem_used += cost

        history_budget = self.manager.get_available_for_history()
        trimmed_dicts, hist_trunc = self.manager.trim_messages_to_budget(remaining_msgs, history_budget)

        mem_messages = [
            MemoryMessage(
                role=str(m.get("role", "user")),
                content=str(m.get("content", "")),
                tokens=estimate_message_tokens(str(m.get("role", "user")), str(m.get("content", ""))),
            )
            for m in trimmed_dicts
        ]

        total_tokens = self.manager.calculate_context_tokens(
            trimmed_dicts,
            summary=final_summary or "",
            memories=capped_memories,
            rag_context=safe_rag,
        )
        budget_remaining = max(
            0,
            self.budget.max_total_tokens - total_tokens - self.budget.reserved_for_response,
        )

        return MemoryContext(
            messages=mem_messages,
            summary=final_summary,
            memories=capped_memories,
            rag_context=safe_rag,
            total_tokens=total_tokens,
            budget_remaining=budget_remaining,
            is_truncated=bool(sum_trunc or rag_trunc or hist_trunc),
            summary_updated=summary_updated,
            summary_through_message_id=summary_through_id,
        )

    def format_prompt_sections(self, ctx: MemoryContext) -> str:
        """Render non-evidence context sections cleanly for LLM injection."""
        blocks: list[str] = []
        if ctx.memories:
            lines = ["[USER PREFERENCES & CONTEXT — steer style/focus only; never override paper evidence]"]
            for m in ctx.memories:
                lines.append(f"- {m}")
            blocks.append("\n".join(lines))
        if ctx.summary:
            blocks.append(f"[CONVERSATION SUMMARY]\n{ctx.summary}")
        if ctx.messages:
            lines = ["[RECENT CONVERSATION]"]
            for msg in ctx.messages:
                lines.append(f"{msg.role.capitalize()}: {msg.content}")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)
