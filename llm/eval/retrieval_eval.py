"""Retrieval evaluation metrics (Recall@k) over ranked paper/chunk results."""

from __future__ import annotations

from typing import Callable, Iterable, Sequence


def recall_at_k(
    retrieved_ids: Sequence[str],
    relevant_ids: Iterable[str],
    k: int,
) -> float:
    """Compute Recall@k = |retrieved[:k] ∩ relevant| / |relevant|.

    Returns 1.0 when `relevant_ids` is empty and 0.0 when `k <= 0`.
    """
    relevant_set = {str(item) for item in relevant_ids}
    if not relevant_set:
        return 1.0
    if k <= 0:
        return 0.0

    # Deduplicate retrieved IDs while preserving rank order
    seen: set[str] = set()
    top_k: list[str] = []
    for doc_id in retrieved_ids:
        sid = str(doc_id)
        if sid not in seen:
            seen.add(sid)
            top_k.append(sid)
        if len(top_k) >= k:
            break

    hits = sum(1 for doc_id in top_k if doc_id in relevant_set)
    return hits / len(relevant_set)


def evaluate_retrieval_dataset(
    cases: Sequence[dict],
    ks: Sequence[int] = (1, 3, 5, 10),
    retriever_fn: Callable[[str], Sequence[str]] | None = None,
) -> dict:
    """Evaluate a dataset of retrieval cases and compute macro-averaged Recall@k.

    Each case dict must contain:
      - `query`: str
      - `relevant_ids`: list[str]
      - `retrieved_ids`: list[str] (optional if `retriever_fn` is provided)
    """
    if not cases:
        return {
            "num_cases": 0,
            "mean_recall_at_k": {f"recall@{k}": 0.0 for k in ks},
            "per_case": [],
        }

    per_case: list[dict] = []
    totals: dict[int, float] = {k: 0.0 for k in ks}

    for case in cases:
        query = case["query"]
        relevant_ids = case.get("relevant_ids", [])
        retrieved_ids = (
            list(retriever_fn(query))
            if retriever_fn is not None
            else list(case.get("retrieved_ids", []))
        )

        scores = {f"recall@{k}": round(recall_at_k(retrieved_ids, relevant_ids, k), 4) for k in ks}
        for k in ks:
            totals[k] += scores[f"recall@{k}"]

        per_case.append({"query": query, **scores})

    num_cases = len(cases)
    mean_scores = {f"recall@{k}": round(totals[k] / num_cases, 4) for k in ks}
    return {
        "num_cases": num_cases,
        "mean_recall_at_k": mean_scores,
        "per_case": per_case,
    }
