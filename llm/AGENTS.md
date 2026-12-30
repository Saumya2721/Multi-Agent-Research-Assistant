# llm/AGENTS.md

Rules and non-obvious invariants for `llm/` (LangGraph pipeline, agents, Jev, scholarly adapters, memory, RAG, MCP client, evals).

## Key Design Decisions

- **LangGraph fan-in join edge**: `pipeline/graph.py` must keep the single join edge `add_edge(["verify_claims", "index_papers_rag"], "merge_parallel")`. Two separate `add_edge` calls trigger `InvalidUpdateError: At key 'papers_completed'`.
- **Combined summary + claims call**: `agents/summarizer.py` extracts `summary` + atomic `claims` in **one** Groq call (with summary-only fallback) to protect free-tier TPM/429 budgets. Do not split into separate calls per paper without explicit approval.
- **No zero-vector embeddings**: `rag/embeddings.py` raises on API failure or dimension mismatch (384). Never return `[0.0] * dim` — a failed index must truthfully report `rag_status="failed"`.
- **Truthful `rag_status`**: Emit explicit `"indexed" | "skipped" | "failed"`. Missing keys or 0 papers = `"skipped"`, real errors = `"failed"`.
- **Jev Decisions API mode**: `https://openrouter.ai/api/alpha/decisions` uses typed `state` + `questions` (`choice`/`score`), NOT `/chat/completions`. `generate_queries` intentionally returns `None` in Decisions API mode so the orchestrator uses Groq.
- **Full normalized quote match**: `_verify_quote` / `_locate_quote_in_source` in `agents/quote_extractor.py` must match the full normalized quote (never reinstate the old 60-char prefix loophole).
- **Honest `source_coverage`**: Always update `chars_analyzed` vs `chars_extracted`; if a full PDF was truncated to `_MAX_ANALYSIS_CHARS`, downgrade status to `partial_full_text`.
- **Versioned cache keys**: Never cache full reports globally by `topic`. Keep `cache_entries` (Supabase) primary and SQLite dev/test fallback.
- **Code link honesty**: `github_artifacts.py` must use sentence-bounded cue matching and always set `verified_reproducible: False` — repo existence is never proof of reproducibility.
- **MCP client safety**: Never inherit full `os.environ` into `stdio` MCP subprocesses (`build_sanitized_env`). Always register only `tool_allowlist` entries and wrap untrusted text outputs in `<<<UNTRUSTED_DATA>>>`. `ToolPolicyRegistry` uses a bounded shared pool with non-blocking semaphore admission so stuck handlers saturate fast instead of leaking unbounded threads.
- **Outbound SSRF & DNS rebinding**: `agents/fulltext.py` disables auto-redirects and validates every hop with `_is_safe_public_url`. For strict multi-tenant protection against DNS rebinding, pair with an egress proxy/firewall blocking private CIDR ranges at connection time.
- **Long-term memory gate**: `memory/extractor.py` must run the secret regex filter and Jev importance gate (`>= 0.7`, Groq fallback when Jev unavailable).

## What Not to Touch / Change

- Never mutate `llm.core.config.settings` at runtime per request.
- Never replace deterministic fallbacks (`citation_judge`, heuristic breadth check, extractive rolling summary, keyword findings search) — tests and outages depend on them.
- Keep REA exchange out of `llm/` until explicitly requested. Never execute generated Manim scripts in `llm/`, FastAPI, or the worker — keep `explainer/validator.py` strictly deterministic.
- Keep `llm/tests/` 100% offline (mock `ChatGroq`, `JevDecisionClient`, `requests`, and Supabase).

## Required Checks

- `.venv/bin/python -m unittest discover -s llm/tests -v`
- `.venv/bin/python -m llm.eval.benchmark` (must stay deterministic offline; verify retrieval, citation judge, and objective change metrics)
