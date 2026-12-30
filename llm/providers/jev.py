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

    @property
    def is_decisions_api(self) -> bool:
        return self.base_url.rstrip("/").endswith("/decisions")

    def _post_json(self, url: str, payload: dict[str, Any], max_retries: int = 2) -> dict[str, Any]:
        """POST JSON with bounded retries and timeout."""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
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
                return resp.json()
            except Exception as exc:
                last_exc = exc
                if attempt < max_retries:
                    time.sleep(1.0 * (2 ** attempt))
        raise RuntimeError(f"Jev decision call failed: {last_exc}") from last_exc

    def _call_typed_decisions(
        self,
        state: str | dict[str, Any],
        questions: dict[str, dict[str, Any]],
        max_retries: int = 2,
    ) -> dict[str, Any]:
        """Call OpenRouter/TypeSafe Decisions API (`state` + typed `questions`)."""
        if not self.is_configured:
            raise RuntimeError("Jev API key (TYPESAFE_API_KEY) is not configured")
        payload = {
            "model": self.model,
            "state": state,
            "questions": questions,
        }
        return self._post_json(self.base_url, payload, max_retries=max_retries)

    def _call_decision(self, system_prompt: str, user_prompt: str, max_retries: int = 2) -> str:
        """Execute a bounded HTTP decision call against an OpenAI-compatible endpoint."""
        if not self.is_configured:
            raise RuntimeError("Jev API key (TYPESAFE_API_KEY) is not configured")

        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        data = self._post_json(url, payload, max_retries=max_retries)
        return data["choices"][0]["message"]["content"]

    def probe(self) -> dict[str, Any]:
        """Verify Jev endpoint, model, and JSON schema response in staging."""
        if not self.is_configured:
            return {"ok": False, "reason": "TYPESAFE_API_KEY not configured"}
        try:
            if self.is_decisions_api:
                data = self._call_typed_decisions(
                    state="Health check probe for research assistant.",
                    questions={
                        "healthy": {
                            "type": "choice",
                            "instructions": "Respond with ok to confirm connectivity.",
                            "criteria": {
                                "ok": "Health check probe received.",
                                "error": "Service error.",
                            },
                        }
                    },
                    max_retries=0,
                )
                ans = (data.get("answers") or {}).get("healthy") or {}
                return {
                    "ok": bool(ans.get("choice") == "ok"),
                    "provider": data.get("provider"),
                    "model": data.get("model"),
                    "response": ans,
                }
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
        """Use Jev to generate or broaden search queries.
        Decisions API returns typed judgments rather than free-form strings, so
        returns None in Decisions-API mode (orchestrator falls back to Groq).
        """
        if not self.is_configured or self.is_decisions_api:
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
            if self.is_decisions_api:
                questions = {
                    f"p_{idx}": {
                        "type": "score",
                        "instructions": f"Rate how directly candidate paper p_{idx} addresses the research topic.",
                        "criteria": [
                            "Irrelevant or unrelated to the topic",
                            "Tangentially related background work",
                            "Directly relevant to the topic",
                        ],
                    }
                    for idx in range(len(candidates))
                }
                data = self._call_typed_decisions(
                    state={"topic": topic, "candidates": candidates},
                    questions=questions,
                )
                answers = data.get("answers") or {}
                scored: list[tuple[float, int, dict]] = []
                for idx, paper in enumerate(papers):
                    score = float((answers.get(f"p_{idx}") or {}).get("score", 0.0)) if idx < len(candidates) else -1.0
                    scored.append((score, -idx, paper))
                scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
                return [item[2] for item in scored[:max_papers]]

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
            if self.is_decisions_api:
                data = self._call_typed_decisions(
                    state={"topic": topic, "paper_count": paper_count},
                    questions={
                        "broaden": {
                            "type": "choice",
                            "instructions": "Should the search queries be broadened to retrieve more papers?",
                            "criteria": {
                                "yes": "Too few papers were found for a solid synthesis; broaden queries.",
                                "no": "Sufficient papers were found; proceed without broadening.",
                            },
                        }
                    },
                    max_retries=1,
                )
                choice = ((data.get("answers") or {}).get("broaden") or {}).get("choice", "no")
                return choice == "yes"

            raw = self._call_decision(system_prompt, user_prompt, max_retries=1)
            data = _extract_json(raw)
            return bool(data.get("broaden", False))
        except Exception as exc:
            logger.warning("Jev should_broaden fallback triggered: %s", exc)
            return False

    def verify_claim_support(
        self,
        claim: str,
        excerpt: str,
        source_coverage_status: str = "abstract_only",
    ) -> dict[str, Any] | None:
        """Verify whether an excerpt supports, qualifies, or contradicts a claim.
        Returns None when unconfigured or unavailable so callers use deterministic fallback.
        """
        if not self.is_configured:
            return None

        allowed_statuses = {
            "supported",
            "partially_supported",
            "contradicted",
            "insufficient_evidence",
            "needs_review",
        }
        allowed_relations = {
            "supports",
            "partially_supports",
            "contradicts",
            "contextualizes",
        }
        system_prompt = (
            "You are a strict academic claim verifier. Given a claim, an evidence excerpt, and "
            "source_coverage_status (abstract_only | partial_full_text | full_text), return ONLY JSON: "
            "{\"verification_status\": \"supported\"|\"partially_supported\"|\"contradicted\"|\"insufficient_evidence\"|\"needs_review\", "
            "\"support_relation\": \"supports\"|\"partially_supports\"|\"contradicts\"|\"contextualizes\", "
            "\"confidence\": 0.0..1.0, \"rationale\": \"...\"}."
        )
        user_prompt = json.dumps({
            "claim": claim,
            "excerpt": excerpt,
            "source_coverage_status": source_coverage_status,
        })
        try:
            if self.is_decisions_api:
                data = self._call_typed_decisions(
                    state={
                        "claim": claim,
                        "excerpt": excerpt,
                        "source_coverage_status": source_coverage_status,
                    },
                    questions={
                        "verification": {
                            "type": "choice",
                            "instructions": "Does the excerpt support, partially support, contradict, or fail to support the claim?",
                            "criteria": {
                                "supported": "The excerpt directly and accurately supports the claim within its scope.",
                                "partially_supported": "The excerpt supports part of the claim or requires qualification.",
                                "contradicted": "The excerpt directly contradicts or negates the claim.",
                                "insufficient_evidence": "The excerpt does not contain enough information to verify the claim.",
                                "needs_review": "Ambiguous attribution or scope (e.g., overgeneralizing from an abstract).",
                            },
                        }
                    },
                    max_retries=1,
                )
                ans = (data.get("answers") or {}).get("verification") or {}
                status = str(ans.get("choice", "needs_review")).strip()
                if status not in allowed_statuses:
                    status = "needs_review"
                rel_map = {
                    "supported": "supports",
                    "partially_supported": "partially_supports",
                    "contradicted": "contradicts",
                    "insufficient_evidence": "contextualizes",
                    "needs_review": "contextualizes",
                }
                confidence = max(0.0, min(1.0, float(ans.get("confidence", 0.5))))
                probs = ans.get("probabilities") or {}
                top_prob = probs.get(status)
                rationale = f"Jev typed decision: {status}" + (f" (p={float(top_prob):.2f})" if top_prob is not None else "")
                return {
                    "verification_status": status,
                    "support_relation": rel_map[status],
                    "confidence": round(confidence, 4),
                    "rationale": rationale,
                    "provider": "jev",
                }

            raw = self._call_decision(system_prompt, user_prompt, max_retries=1)
            data = _extract_json(raw)
            status = str(data.get("verification_status", "needs_review")).strip()
            relation = str(data.get("support_relation", "contextualizes")).strip()
            if status not in allowed_statuses:
                status = "needs_review"
            if relation not in allowed_relations:
                relation = "contextualizes"
            confidence = max(0.0, min(1.0, float(data.get("confidence", 0.5))))
            return {
                "verification_status": status,
                "support_relation": relation,
                "confidence": round(confidence, 4),
                "rationale": str(data.get("rationale", "")).strip(),
                "provider": "jev",
            }
        except Exception as exc:
            logger.warning("Jev claim verification fallback triggered: %s", exc)
            return None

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
            if self.is_decisions_api:
                data = self._call_typed_decisions(
                    state={"topic": topic, "question": question},
                    questions={
                        "intent": {
                            "type": "choice",
                            "instructions": "Is this follow-up question grounded in the researched topic or out of scope?",
                            "criteria": {
                                "rag_lookup": "Question asks about methods, results, citations, or concepts related to the topic.",
                                "out_of_scope": "Question is completely unrelated to the researched papers or topic.",
                            },
                        }
                    },
                    max_retries=1,
                )
                intent = ((data.get("answers") or {}).get("intent") or {}).get("choice", "rag_lookup")
                if intent not in ("rag_lookup", "out_of_scope"):
                    intent = "rag_lookup"
                return {"intent": intent, "rewritten_query": question}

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

    def score_memory_importance(
        self,
        content: str,
        kind: str,
        topic: str = "",
    ) -> float | None:
        """Gate whether a candidate long-term memory is durable and worth saving.

        Returns a score in [0.0, 1.0], or None when Jev is unconfigured/unavailable
        so the caller can fall back to the extractor's own importance score.
        """
        if not self.is_configured or not content.strip():
            return None

        system_prompt = (
            "You decide if a candidate note belongs in a user's durable long-term research memory. "
            "Approve ONLY lasting user preferences, explicit research decisions, or durable project facts. "
            "Reject greetings, one-off paper questions, generic facts, and unverified claims. "
            "Return ONLY JSON: {\"importance\": 0.0..1.0, \"keep\": true|false}."
        )
        user_prompt = json.dumps({"kind": kind, "content": content, "topic": topic})
        try:
            if self.is_decisions_api:
                data = self._call_typed_decisions(
                    state={"kind": kind, "content": content, "topic": topic},
                    questions={
                        "save_memory": {
                            "type": "choice",
                            "instructions": "Should this candidate be saved permanently to the user's long-term research memory?",
                            "criteria": {
                                "save": "Durable user preference, explicit research scope/decision, or lasting project context useful in future sessions.",
                                "discard": "Transient question, greeting, generic fact, assistant guess, or one-off detail not worth remembering.",
                            },
                        }
                    },
                    max_retries=1,
                )
                ans = (data.get("answers") or {}).get("save_memory") or {}
                probs = ans.get("probabilities") or {}
                if "save" in probs:
                    return round(max(0.0, min(1.0, float(probs["save"]))), 4)
                choice = str(ans.get("choice", "discard")).strip()
                conf = max(0.0, min(1.0, float(ans.get("confidence", 0.5))))
                return round(conf if choice == "save" else min(0.4, 1.0 - conf), 4)

            raw = self._call_decision(system_prompt, user_prompt, max_retries=1)
            data = _extract_json(raw)
            score = max(0.0, min(1.0, float(data.get("importance", 0.0))))
            if data.get("keep") is False:
                score = min(score, 0.49)
            return round(score, 4)
        except Exception as exc:
            logger.warning("Jev memory importance gate fallback triggered: %s", exc)
            return None

    def assess_topic_breadth(self, topic: str) -> dict[str, Any]:
        """Classify whether a research topic is broad/vague or already focused.

        Uses Jev typed Decisions API (or legacy JSON endpoint) with a deterministic
        word/qualifier heuristic fallback.
        """
        cleaned = (topic or "").strip()
        words = [w for w in re.split(r"\s+", cleaned) if w]
        qualifier_hints = (
            " vs ", " versus ", " comparison ", " compare ", " benchmark ",
            " evaluation ", " survey ", " for ", " in ", " on ", " using ",
            " with ", " efficiency ", " latency ", " hallucination ", " memory ",
        )
        padded = f" {cleaned.lower()} "
        has_qualifier = any(q in padded for q in qualifier_hints) or bool(re.search(r"\b20\d{2}\b", cleaned))
        heuristic_broad = len(words) <= 2 or (len(words) <= 4 and not has_qualifier)
        heuristic_reason = (
            "Short or general topic without specific task, method, or comparison qualifiers."
            if heuristic_broad
            else "Topic includes specific focus qualifiers."
        )
        fallback = {
            "is_broad": heuristic_broad,
            "reason": heuristic_reason,
            "provider": "heuristic",
        }
        if not self.is_configured or not cleaned:
            return fallback

        try:
            if self.is_decisions_api:
                data = self._call_typed_decisions(
                    state={"topic": cleaned, "word_count": len(words)},
                    questions={
                        "breadth": {
                            "type": "choice",
                            "instructions": "Is this academic research topic too broad/vague for a narrow 4-paper review, or already focused?",
                            "criteria": {
                                "broad": "An umbrella field or single concept (e.g., 'transformers', 'RAG', 'machine learning', 'diffusion') where beginners and experts would need very different sub-topics.",
                                "focused": "A specific question, method comparison, task, or domain-scoped study ready to search directly.",
                            },
                        }
                    },
                    max_retries=1,
                )
                ans = (data.get("answers") or {}).get("breadth") or {}
                choice = str(ans.get("choice", "")).strip()
                if choice in ("broad", "focused"):
                    return {
                        "is_broad": choice == "broad",
                        "reason": (
                            "This topic spans a wide area — picking a sub-topic or focus direction will produce much sharper results."
                            if choice == "broad"
                            else "Topic is well-scoped for targeted paper retrieval."
                        ),
                        "provider": "jev",
                    }
                return fallback

            raw = self._call_decision(
                "Classify if a research topic is broad/vague or focused. Return ONLY JSON: {\"is_broad\": true|false, \"reason\": \"...\"}.",
                json.dumps({"topic": cleaned}),
                max_retries=1,
            )
            data = _extract_json(raw)
            return {
                "is_broad": bool(data.get("is_broad", heuristic_broad)),
                "reason": str(data.get("reason") or heuristic_reason).strip()[:200],
                "provider": "jev",
            }
        except Exception as exc:
            logger.warning("Jev topic breadth check fallback triggered: %s", exc)
            return fallback


def get_jev_client() -> JevDecisionClient:
    """Return a JevDecisionClient configured from current settings."""
    return JevDecisionClient()
