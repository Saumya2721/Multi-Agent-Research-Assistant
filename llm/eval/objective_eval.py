"""Offline objective-level evaluation suite measuring change-detection & alert quality."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from llm.agents.change_detector import detect_objective_changes
from llm.core.config import settings

DEFAULT_OBJECTIVE_DATASET = Path(__file__).resolve().parent / "objective_dataset.json"
PROMPT_VERSION = "v2.0"


def evaluate_objective_snapshots(
    dataset: dict[str, Any],
    model: str | None = None,
) -> dict[str, Any]:
    cases = dataset.get("cases") or []
    tp_novel = fp_novel = fn_novel = 0
    dup_expected_suppressed = dup_actually_suppressed = 0
    missed_updates = 0
    false_alerts = 0
    expected_changes = 0
    expected_no_changes = 0

    per_case: list[dict[str, Any]] = []
    for idx, case in enumerate(cases):
        prev_keys = set(case.get("previous_paper_keys") or [])
        result = detect_objective_changes(
            objective_id=case.get("objective_id", f"obj-{idx}"),
            run_id=f"eval-run-{idx}",
            previous_paper_keys=prev_keys,
            current_papers=case.get("current_papers") or [],
            revised_findings=case.get("revised_findings") or [],
            disagreements=case.get("disagreements") or [],
            notification_policy=case.get("notification_policy") or {},
        )
        predicted_new = {p["canonical_key"] for p in result["new_papers"]}
        expected_new = set(case.get("expected_new_paper_keys") or [])
        tp_novel += len(predicted_new & expected_new)
        fp_novel += len(predicted_new - expected_new)
        fn_novel += len(expected_new - predicted_new)

        seen_in_current = {
            p["canonical_key"]
            for p in (case.get("current_papers") or [])
            if p.get("canonical_key") in prev_keys
        }
        dup_expected_suppressed += len(seen_in_current)
        dup_actually_suppressed += len(seen_in_current - predicted_new)

        if case.get("expected_should_notify"):
            expected_changes += 1
            if not result["should_notify"]:
                missed_updates += 1
        else:
            expected_no_changes += 1
            if result["should_notify"]:
                false_alerts += 1

        per_case.append({
            "name": case.get("name", f"case_{idx}"),
            "predicted_material_change": result["material_change"],
            "expected_material_change": case.get("expected_material_change"),
            "predicted_should_notify": result["should_notify"],
            "expected_should_notify": case.get("expected_should_notify"),
        })

    precision = tp_novel / (tp_novel + fp_novel) if (tp_novel + fp_novel) else 1.0
    recall = tp_novel / (tp_novel + fn_novel) if (tp_novel + fn_novel) else 1.0
    dup_rate = dup_actually_suppressed / dup_expected_suppressed if dup_expected_suppressed else 1.0
    missed_rate = missed_updates / expected_changes if expected_changes else 0.0
    noise_rate = false_alerts / expected_no_changes if expected_no_changes else 0.0

    return {
        "metadata": {
            "model": model or settings.model,
            "prompt_version": PROMPT_VERSION,
            "workflow_version": settings.workflow_version,
            "dataset_version": dataset.get("dataset_version", "unknown"),
        },
        "num_cases": len(cases),
        "duplicate_suppression_rate": round(dup_rate, 4),
        "novelty_precision": round(precision, 4),
        "novelty_recall": round(recall, 4),
        "missed_update_rate": round(missed_rate, 4),
        "notification_noise_rate": round(noise_rate, 4),
        "per_case": per_case,
    }


def run_objective_eval(dataset_path: Path = DEFAULT_OBJECTIVE_DATASET) -> dict[str, Any]:
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    return evaluate_objective_snapshots(data)
