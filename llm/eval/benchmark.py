"""CLI benchmark runner for retrieval Recall@k and citation judge calibration."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from llm.eval.citation_judge import calibrate_judge_against_human_grades
from llm.eval.objective_eval import run_objective_eval
from llm.eval.retrieval_eval import evaluate_retrieval_dataset

DEFAULT_DATASET_PATH = Path(__file__).resolve().parent / "dataset.json"


def run_benchmark(
    dataset_path: Path = DEFAULT_DATASET_PATH,
    use_live_llm: bool = False,
) -> dict:
    """Run retrieval Recall@k, citation-judge calibration, and objective change eval."""
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    retrieval_report = evaluate_retrieval_dataset(
        data.get("retrieval_cases", []),
        ks=(1, 3, 5),
    )
    calibration_report = calibrate_judge_against_human_grades(
        data.get("citation_support_examples", []),
        use_live_llm=use_live_llm,
    )
    objective_report = run_objective_eval()
    return {
        "retrieval": retrieval_report,
        "citation_judge_calibration": calibration_report,
        "objective_change_eval": objective_report,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run retrieval Recall@k and citation judge calibration")
    parser.add_argument("--live-llm", action="store_true", help="Use live Jev API judge when configured")
    args = parser.parse_args()

    results = run_benchmark(use_live_llm=args.live_llm)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
