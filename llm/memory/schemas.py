"""Schemas for short-term rolling memory, long-term preferences, and token budgeting."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TokenBudget:
    """Per-slot token limits tuned for Groq free/paid chat context windows."""
    max_total_tokens: int = 6000
    reserved_for_response: int = 900
    max_rag_tokens: int = 2600
    max_memory_tokens: int = 400
    max_summary_tokens: int = 400
    max_history_tokens: int = 1400


@dataclass
class MemoryMessage:
    role: str
    content: str
    tokens: int = 0


@dataclass
class RollingSummary:
    thread_id: str
    summary_text: str
    message_count: int
    through_message_id: str | None = None


@dataclass
class MemoryContext:
    messages: list[MemoryMessage] = field(default_factory=list)
    summary: str | None = None
    memories: list[str] = field(default_factory=list)
    rag_context: str = ""
    total_tokens: int = 0
    budget_remaining: int = 0
    is_truncated: bool = False
    summary_updated: bool = False
    summary_through_message_id: str | None = None
