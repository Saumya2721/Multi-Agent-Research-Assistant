"""Rolling short-term conversation summarizer for multi-turn research chat."""

from __future__ import annotations

import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from llm.core.config import settings
from llm.memory.schemas import RollingSummary

logger = logging.getLogger(__name__)


class RollingSummarizer:
    """Compresses older chat turns into a compact rolling summary."""

    def __init__(
        self,
        max_messages_before_summary: int = 10,
        summary_max_tokens: int = 220,
    ) -> None:
        self.max_messages_before_summary = max_messages_before_summary
        self.summary_max_tokens = summary_max_tokens

    def needs_summary(self, messages: list[dict]) -> bool:
        return len(messages) >= self.max_messages_before_summary

    def build_summary_prompt(self, messages: list[dict], existing_summary: str = "") -> str:
        lines: list[str] = [
            "Summarize this academic research conversation in 3-4 concise sentences. "
            "Capture papers discussed, specific user questions, agreements/contradictions noted, "
            "and key decisions or preferences expressed.",
            "",
        ]
        if existing_summary:
            lines.extend(["[PREVIOUS SUMMARY]", existing_summary, ""])
        lines.append("[CONVERSATION]")
        for msg in messages:
            role = str(msg.get("role", "user")).capitalize()
            content = str(msg.get("content", ""))[:600]
            lines.append(f"{role}: {content}")
        lines.extend(["", "Return only the concise summary, no preamble."])
        return "\n".join(lines)

    def _fallback_summary(self, messages: list[dict], existing_summary: str = "") -> str:
        user_prompts = [
            str(m.get("content", "")).strip()[:160]
            for m in messages
            if str(m.get("role", "")).lower() == "user" and str(m.get("content", "")).strip()
        ]
        recent = "; ".join(user_prompts[-3:]) if user_prompts else "(no user questions)"
        if existing_summary:
            return f"{existing_summary} | Follow-ups: {recent}"[:900]
        return f"Topics discussed: {recent}"[:900]

    def summarize(
        self,
        thread_id: str,
        messages: list[dict],
        existing_summary: str = "",
        model: str | None = None,
        use_llm: bool = True,
    ) -> RollingSummary:
        through_id = str(messages[-1]["id"]) if messages and messages[-1].get("id") else None
        if not use_llm or not settings.groq_api_key:
            text = self._fallback_summary(messages, existing_summary)
            return RollingSummary(
                thread_id=thread_id,
                summary_text=text,
                message_count=len(messages),
                through_message_id=through_id,
            )

        try:
            llm = ChatGroq(
                model=model or settings.model,
                api_key=settings.groq_api_key,
                temperature=0.2,
                max_tokens=self.summary_max_tokens,
            )
            resp = llm.invoke([
                SystemMessage(content="You are a concise academic conversation summarizer."),
                HumanMessage(content=self.build_summary_prompt(messages, existing_summary)),
            ])
            text = str(resp.content).strip() or self._fallback_summary(messages, existing_summary)
        except Exception as exc:
            logger.warning("Rolling summarization LLM failed; using extractive fallback: %s", exc)
            text = self._fallback_summary(messages, existing_summary)

        return RollingSummary(
            thread_id=thread_id,
            summary_text=text,
            message_count=len(messages),
            through_message_id=through_id,
        )
