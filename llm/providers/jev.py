"""
Jev API decision provider boundary.

Handles all LLM-based decision calls:
- Query generation & rewriting
- Candidate paper relevance scoring & reranking
- Search broadening decisions
- Follow-up Q&A intent routing & query rewriting

Uses TYPESAFE_API_KEY (or JEV_API_KEY) with bounded timeouts, exponential
backoff on transient errors, and deterministic fallbacks so the pipeline
remains resilient when credentials are absent or the provider is degraded.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import requests

from llm.core.config import settings

logger = logging.getLogger(__name__)


def _extract_json(raw: str) -> Any:
    """Parse JSON from an LLM response, stripping optional markdown fences."""
    cleaned = raw.strip()
    cleaned = re.sub(r"<[Tt]hink>.*?</[Tt]hink>", "", cleaned, flags=re.DOTALL).strip()
    if "```" in cleaned:
        match = re.search(r"```(?:json)?\s*([\[{].*?[\]}])\s*```", cleaned, re.DOTALL)
        if match:
            cleaned = match.group(1).strip()
        else:
            cleaned = re.sub(r"```[a-zA-Z]*", "", cleaned).replace("```", "").strip()
    return json.loads(cleaned)


class JevDecisionClient:
    """Typed client for Jev API decision calls with deterministic fallbacks."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else settings.typesafe_api_key
        self.base_url = (base_url or settings.jev_api_base_url).rstrip("/")
        self.model = model or settings.jev_model
        self.timeout = timeout or settings.jev_timeout_seconds

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.base_url)

    def _call_decision(self, system_prompt: str, user_prompt: str, max_retries: int = 2) -> str:
        """Execute a bounded HTTP decision call against the Jev OpenAI-compatible endpoint."""
        if not self.is_configured:
            raise RuntimeError("Jev API key (TYPESAFE_API_KEY) is not configured")

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        last_exc: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
                if resp.status_code in (429, 502, 503, 504) and attempt < max_retries:
                    wait = 1.5 * (2 ** attempt)
                    logger.warning("Jev API transient HTTP %s; retrying in %.1fs", resp.status_code, wait)
                    time.sleep(wait)
                    continue
                resp.raise_for_status()
                data = resp.json()
                return data["choices"][0]["message"]["content"]
            except Exception as exc:
                last_exc = exc
                if attempt < max_retries:
                    time.sleep(1.0 * (2 ** attempt))

        raise RuntimeError(f"Jev decision call failed: {last_exc}") from last_exc

    def probe(self) -> dict[str, Any]:
        """Verify Jev endpoint, model, and JSON schema response in staging."""
        if not self.is_configured:
            return {"ok": False, "reason": "TYPESAFE_API_KEY not configured"}
        try:
            raw = self._call_decision(
                "Return JSON: {\"ok\": true, \"service\": \"jev\"}",
                "Health probe",
                max_retries=0,
            )
            parsed = _extract_json(raw)
            return {"ok": bool(parsed.get("ok")), "response": parsed}
        except Exception as exc:
            return {"ok": False, "reason": str(exc)}

    def generate_queries(self, topic: str, max_queries: int, retry_count: int = 0) -> list[str] | None:
        """Use Jev to generate or broaden search queries. Returns None on fallback."""
        if not self.is_configured:
            return None

        system_prompt = (
            "You are a research query planner. Return ONLY a JSON object with key "
            "'queries' containing an array of 2-4 focused academic search query strings."
        )
        user_prompt = f"Topic: {topic}\nMax queries: {max_queries}"
        if retry_count > 0:
            user_prompt += "\nPrevious queries returned too few papers. Broaden the queries."

        try:
            raw = self._call_decision(system_prompt, user_prompt)
            data = _extract_json(raw)
            queries = data.get("queries") if isinstance(data, dict) else data
            if isinstance(queries, list) and all(isinstance(q, str) and q.strip() for q in queries):
                return [q.strip() for q in queries[:max_queries]]
        except Exception as exc:
            logger.warning("Jev query generation fallback triggered: %s", exc)
        return None

    def rerank_papers(self, topic: str, papers: list[dict], max_papers: int) -> list[dict]:
        """Rerank candidate papers via Jev relevance scoring with deterministic fallback."""
        if not papers or not self.is_configured:
            return papers[:max_papers]

        candidates = [
            {
                "index": idx,
                "title": p.get("title", ""),
                "year": p.get("year"),
                "abstract": (p.get("abstract") or "")[:400],
            }
            for idx, p in enumerate(papers[:25])
        ]
        system_prompt = (
            "You are an academic relevance reranker. Given a topic and candidate papers, "
            "return ONLY JSON: {\"ranked_indices\": [int, ...]} ordered from most to least relevant."
        )
        user_prompt = json.dumps({"topic": topic, "candidates": candidates})

        try:
            raw = self._call_decision(system_prompt, user_prompt)
            data = _extract_json(raw)
            indices = data.get("ranked_indices", [])
            if isinstance(indices, list):
                seen: set[int] = set()
                reranked: list[dict] = []
                for idx in indices:
                    if isinstance(idx, int) and 0 <= idx < len(papers) and idx not in seen:
                        seen.add(idx)
                        reranked.append(papers[idx])
                for idx, paper in enumerate(papers):
                    if idx not in seen:
                        reranked.append(paper)
                return reranked[:max_papers]
        except Exception as exc:
            logger.warning("Jev rerank fallback triggered: %s", exc)

        return papers[:max_papers]

    def should_broaden(self, topic: str, paper_count: int, retry_count: int, max_retries: int) -> bool:
        """Decide whether to broaden search. Limits are always enforced deterministically."""
        if retry_count >= max_retries:
            return False
        if paper_count < 2:
            return True
        if not self.is_configured or paper_count >= 4:
            return False

        system_prompt = (
            "Decide if search should be broadened given paper_count. "
            "Return ONLY JSON: {\"broaden\": true|false}."
        )
        user_prompt = json.dumps({"topic": topic, "paper_count": paper_count})
        try:
            raw = self._call_decision(system_prompt, user_prompt, max_retries=1)
            data = _extract_json(raw)
            return bool(data.get("broaden", False))
        except Exception as exc:
            logger.warning("Jev should_broaden fallback triggered: %s", exc)
            return False

    def route_followup_intent(self, question: str, topic: str) -> dict[str, Any]:
        """Classify follow-up intent and rewrite query for vector retrieval."""
        fallback = {"intent": "rag_lookup", "rewritten_query": question}
        if not self.is_configured:
            return fallback

        system_prompt = (
            "You route follow-up questions about academic papers. Return ONLY JSON: "
            "{\"intent\": \"rag_lookup\" | \"out_of_scope\", \"rewritten_query\": \"...\"}."
        )
        user_prompt = json.dumps({"topic": topic, "question": question})
        try:
            raw = self._call_decision(system_prompt, user_prompt, max_retries=1)
            data = _extract_json(raw)
            intent = data.get("intent", "rag_lookup")
            rewritten = data.get("rewritten_query") or question
            if intent not in ("rag_lookup", "out_of_scope"):
                intent = "rag_lookup"
            return {"intent": intent, "rewritten_query": str(rewritten).strip() or question}
        except Exception as exc:
            logger.warning("Jev follow-up routing fallback triggered: %s", exc)
            return fallback


def get_jev_client() -> JevDecisionClient:
    """Return a JevDecisionClient configured from current settings."""
    return JevDecisionClient()
