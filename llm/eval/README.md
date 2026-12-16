# Evaluation & Calibration (`llm/eval/`)

Provides offline and live-LLM evaluation for retrieval quality and citation support:

- **`retrieval_eval.py`**: `recall_at_k` and `evaluate_retrieval_dataset` (`Recall@1`, `Recall@3`, `Recall@5`, `Recall@10`).
- **`citation_judge.py`**: `judge_citation_support` (uses Jev API when configured, with deterministic polarity-aware fallback) and `calibrate_judge_against_human_grades` (accuracy, **Cohen's kappa**, precision, recall, F1, **Expected Calibration Error (ECE)**, and confusion matrix).
- **`dataset.json`**: Curated retrieval test cases and human-graded citation-support pairs.
- **`benchmark.py`**: CLI runner.

```bash
# Run with deterministic fallback
python -m llm.eval.benchmark

# Run with live Jev API judge (requires TYPESAFE_API_KEY in .env)
python -m llm.eval.benchmark --live-llm
```
