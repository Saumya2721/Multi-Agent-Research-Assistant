# Evaluation & Calibration (`llm/eval/`)

Offline and live-LLM evaluation suites covering retrieval, citation/claim support, and objective change detection:

- **`retrieval_eval.py`**: `recall_at_k` and `evaluate_retrieval_dataset` (`Recall@1`, `Recall@3`, `Recall@5`, `Recall@10`).
- **`citation_judge.py`**: `judge_citation_support` (Jev API with deterministic polarity-aware fallback) and `calibrate_judge_against_human_grades` (accuracy, Cohen's kappa, precision, recall, F1, ECE, confusion matrix).
- **`objective_eval.py`** + **`objective_dataset.json`**: Measures duplicate suppression, novelty precision/recall, missed updates, and notification noise rate with `model`, `prompt_version`, `workflow_version`, and `dataset_version` metadata.
- **`dataset.json`**: Retrieval cases, citation-support pairs, and claim verification fixtures.
- **`benchmark.py`**: CLI runner executing all three suites.

```bash
# Deterministic offline benchmark
.venv/bin/python -m llm.eval.benchmark

# Live Jev API judge (requires TYPESAFE_API_KEY in llm/.env)
.venv/bin/python -m llm.eval.benchmark --live-llm
```
