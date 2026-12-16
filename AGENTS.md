# AGENTS.md — Contributor & Coding Agent Guide

This repository implements a multi-user, multi-agent academic research assistant. Follow these architectural boundaries and invariants when modifying code.

## Repository Boundaries

- **`frontend/`**: React SPA in pure **JavaScript / JSX** (no TypeScript). Communicates with `backend/` over HTTPS using Supabase Auth Bearer JWTs. Never store backend secrets (`GROQ_API_KEY`, `TYPESAFE_API_KEY`, `HF_API_KEY`, `CHROMA_API_KEY`, `SUPABASE_SERVICE_ROLE_KEY`) in `frontend/`.
- **`backend/`**: FastAPI API (`backend/api/`), JWT auth & config (`backend/core/`), Redis queue & worker (`backend/jobs/`), and persistence/pipeline wrappers (`backend/services/`).
- **`llm/`**: Core LangGraph research engine (`core/`, `pipeline/`, `agents/`, `providers/`, `rag/`, `cache/`, `eval/`).
- **`supabase/`**: SQL migrations and RLS policies. Every user-owned table must enforce `auth.uid()` ownership.
- **`tests/`**: Unit tests covering `backend/`, `llm/`, and `supabase/`.

## Provider Split & Determinism

- **Jev API (`llm/providers/jev.py`)**: Used for LLM-based decision calls (query planning/rewriting, candidate paper reranking, search broadening, follow-up Q&A intent routing). Always provide bounded timeouts, retries, and a deterministic fallback when `TYPESAFE_API_KEY` is absent or unavailable.
- **Groq (`ChatGroq`)**: Used for text generation (paper summaries, cross-paper synthesis, follow-up Q&A answers).
- **Deterministic Guardrails**: Retry limits (`max_retries`), user ownership checks, SSRF URL validation (`_is_safe_public_url`), and verbatim quote substring verification (`_verify_quote`) must remain deterministic.

## Multi-User Invariants

1. **No mutable global config per request**: Pass per-run options (`run_id`, `max_papers`, `max_queries`, `citation_style`, `model`, `rag_collection`) via `ResearchState`, never by mutating `llm.core.config.settings`.
2. **Run-scoped vector collections**: Production RAG collections must be scoped by `run_id` (`run_<run_id>`), never shared by topic string across users.
3. **SSRF & PDF bounds**: `llm/agents/fulltext.py` must reject non-HTTP(S) schemes and private/loopback/link-local IPs, and bound PDF byte size and page count.
4. **Decoupled report & RAG status**: A run's report and sources are persisted even if RAG indexing is `skipped` or `failed`; `/runs/{id}/chat` must return `409` unless `rag_status == "indexed"`.

## Verification Commands

- Python unit tests: `python -m unittest discover -s tests -v`
- Evaluation benchmark: `python -m llm.eval.benchmark`
- Frontend tests & build: `cd frontend && npm test && npm run build`
