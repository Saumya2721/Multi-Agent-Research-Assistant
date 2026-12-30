"""LLM judge for citation support and calibration against human grades."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Sequence

from llm.providers.jev import get_jev_client

logger = logging.getLogger(__name__)

_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "in", "to", "for", "with", "on", "by",
    "is", "are", "was", "were", "that", "this", "as", "it", "from", "be", "at",
}


def _content_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if len(w) > 2 and w not in _STOPWORDS}


def _heuristic_citation_support(claim: str, excerpt: str) -> dict[str, Any]:
    """Deterministic fallback scorer using token overlap when no live LLM is used."""
    claim_tokens = _content_tokens(claim)
    excerpt_tokens = _content_tokens(excerpt)
    if not claim_tokens or not excerpt_tokens:
        return {"supported": 0, "confidence": 0.9, "rationale": "Empty claim or excerpt.", "provider": "heuristic"}

    overlap = len(claim_tokens & excerpt_tokens) / len(claim_tokens)
    # Negation mismatch guard
    neg_words = {"not", "never", "no", "neither", "cannot", "without", "fails", "failed"}
    claim_neg = bool(set(re.findall(r"[a-z]+", claim.lower())) & neg_words)
    excerpt_neg = bool(set(re.findall(r"[a-z]+", excerpt.lower())) & neg_words)
    if claim_neg != excerpt_neg and overlap >= 0.4:
        return {
            "supported": 0,
            "confidence": 0.8,
            "rationale": "Polarity/negation mismatch between claim and excerpt.",
            "provider": "heuristic",
        }

    supported = 1 if overlap >= 0.5 else 0
    confidence = round(min(0.95, 0.5 + abs(overlap - 0.5)), 4)
    return {
        "supported": supported,
        "confidence": confidence,
        "rationale": f"Content-token overlap={overlap:.2f}",
        "provider": "heuristic",
    }


def judge_citation_support(
    claim: str,
    excerpt: str,
    use_live_llm: bool = True,
) -> dict[str, Any]:
    """Judge whether `excerpt` directly supports `claim`.

    Returns:
      {"supported": 0 | 1, "confidence": float in [0, 1], "rationale": str, "provider": str}
    """
    if use_live_llm:
        client = get_jev_client()
        if client.is_configured:
            if client.is_decisions_api:
                verdict = client.verify_claim_support(claim, excerpt)
                if verdict is not None:
                    supported = 1 if verdict["verification_status"] == "supported" else 0
                    return {
                        "supported": supported,
                        "confidence": verdict["confidence"],
                        "rationale": verdict["rationale"],
                        "provider": "jev",
                    }
            else:
                system_prompt = (
                    "You are a strict citation-support judge. Given a claim and an academic excerpt, "
                    "return ONLY JSON: {\"supported\": 0 | 1, \"confidence\": 0.0..1.0, \"rationale\": \"...\"}."
                )
                user_prompt = json.dumps({"claim": claim, "excerpt": excerpt})
                try:
                    raw = client._call_decision(system_prompt, user_prompt, max_retries=1)
                    parsed = json.loads(raw)
                    supported = 1 if int(parsed.get("supported", 0)) == 1 else 0
                    confidence = max(0.0, min(1.0, float(parsed.get("confidence", 0.5))))
                    return {
                        "supported": supported,
                        "confidence": round(confidence, 4),
                        "rationale": str(parsed.get("rationale", "")),
                        "provider": "jev",
                    }
                except Exception as exc:
                    logger.warning("Citation judge LLM call failed, using deterministic fallback: %s", exc)

    return _heuristic_citation_support(claim, excerpt)


def _cohens_kappa(y_true: Sequence[int], y_pred: Sequence[int]) -> float:
    n = len(y_true)
    if n == 0:
        return 0.0
    tp = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 1)
    tn = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 0)
    fp = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 1)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 0)

    po = (tp + tn) / n
    p_yes = ((tp + fp) / n) * ((tp + fn) / n)
    p_no = ((tn + fn) / n) * ((tn + fp) / n)
    pe = p_yes + p_no
    if pe >= 1.0:
        return 1.0 if po == 1.0 else 0.0
    return (po - pe) / (1.0 - pe)


def _expected_calibration_error(
    y_true: Sequence[int],
    y_pred: Sequence[int],
    confidences: Sequence[float],
    n_bins: int = 5,
) -> float:
    n = len(y_true)
    if n == 0:
        return 0.0

    ece = 0.0
    for b in range(n_bins):
        low = b / n_bins
        high = (b + 1) / n_bins
        indices = [
            i
            for i, c in enumerate(confidences)
            if (low <= c < high) or (b == n_bins - 1 and c == 1.0)
        ]
        if not indices:
            continue
        acc = sum(1 for i in indices if y_true[i] == y_pred[i]) / len(indices)
        avg_conf = sum(confidences[i] for i in indices) / len(indices)
        ece += (len(indices) / n) * abs(acc - avg_conf)
    return round(ece, 4)


def calibrate_judge_against_human_grades(
    examples: Sequence[dict],
    judge_fn: Callable[[str, str], dict[str, Any]] | None = None,
    use_live_llm: bool = False,
) -> dict[str, Any]:
    """Calibrate citation-support judge predictions against human-graded examples.

    Each example dict must contain:
      - `claim`: str
      - `excerpt`: str
      - `human_grade`: 0 | 1
    """
    scorer = judge_fn or (lambda c, e: judge_citation_support(c, e, use_live_llm=use_live_llm))

    y_true: list[int] = []
    y_pred: list[int] = []
    confidences: list[float] = []

    for ex in examples:
        pred = scorer(ex["claim"], ex["excerpt"])
        y_true.append(1 if int(ex["human_grade"]) == 1 else 0)
        y_pred.append(1 if int(pred.get("supported", 0)) == 1 else 0)
        confidences.append(float(pred.get("confidence", 0.5)))

    n = len(y_true)
    tp = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 1)
    tn = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 0)
    fp = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 1)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 0)

    accuracy = (tp + tn) / n if n else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

    return {
        "num_examples": n,
        "accuracy": round(accuracy, 4),
        "cohens_kappa": round(_cohens_kappa(y_true, y_pred), 4),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "ece": _expected_calibration_error(y_true, y_pred, confidences),
        "confusion_matrix": {"tp": tp, "tn": tn, "fp": fp, "fn": fn},
    }
