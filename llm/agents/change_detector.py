"""Change detection for persistent research objectives (no-change runs never notify)."""

from __future__ import annotations

from typing import Any


def detect_objective_changes(
    objective_id: str,
    run_id: str,
    previous_paper_keys: set[str],
    current_papers: list[dict[str, Any]],
    revised_findings: list[dict[str, Any]] | None = None,
    new_claims: list[dict[str, Any]] | None = None,
    disagreements: list[str] | None = None,
    notification_policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Diff the latest objective run against previously seen papers and findings.

    Produces a structured update dict suitable for `public.research_updates`.
    """
    policy = notification_policy or {}
    on_new_paper = bool(policy.get("on_new_paper", True))
    on_contradiction = bool(policy.get("on_contradiction", True))
    min_relevance = float(policy.get("min_relevance", 0.0) or 0.0)

    new_papers: list[dict[str, Any]] = []
    for p in current_papers:
        key = str(p.get("canonical_key") or p.get("paper_id") or "")
        if not key or key in previous_paper_keys:
            continue
        rel = p.get("relevance_score")
        rel_val = float(rel) if isinstance(rel, (int, float)) else 1.0
        if rel_val < min_relevance:
            continue
        new_papers.append(
            {
                "canonical_key": key,
                "paper_id": p.get("id") or p.get("paper_id"),
                "title": p.get("title", "Untitled"),
                "year": p.get("year"),
                "doi": p.get("doi"),
                "relevance_score": rel,
            }
        )

    revised = list(revised_findings or [])
    challenged = [f for f in revised if f.get("status") in ("challenged", "superseded")]
    clean_disagreements = [str(d).strip() for d in (disagreements or []) if str(d).strip()]
    clean_new_claims = list(new_claims or [])

    material_change = bool(new_papers or challenged or revised or clean_disagreements)

    should_notify = False
    if on_new_paper and new_papers:
        should_notify = True
    if on_contradiction and (challenged or clean_disagreements):
        should_notify = True
    if not material_change:
        should_notify = False

    parts: list[str] = []
    if new_papers:
        parts.append(f"{len(new_papers)} new paper(s)")
    if revised:
        parts.append(f"{len(revised)} revised finding(s)")
    if challenged:
        parts.append(f"{len(challenged)} challenged/superseded")
    if clean_disagreements:
        parts.append(f"{len(clean_disagreements)} disagreement(s)")

    if parts:
        summary = "Update detected: " + ", ".join(parts) + "."
    else:
        summary = "No material changes detected since the last run."

    return {
        "objective_id": objective_id,
        "run_id": run_id,
        "idempotency_key": f"update:{objective_id}:{run_id}",
        "summary": summary,
        "material_change": material_change,
        "new_papers": new_papers,
        "new_claims": clean_new_claims[:20],
        "revised_findings": revised[:20],
        "disagreements": clean_disagreements[:10],
        "should_notify": should_notify,
    }
