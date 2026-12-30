# AGENTS.md — Master Guide

Multi-user, multi-agent academic research assistant. Read the relevant module's `AGENTS.md` before editing inside it:
- [backend/AGENTS.md](backend/AGENTS.md) · [llm/AGENTS.md](llm/AGENTS.md) · [frontend/AGENTS.md](frontend/AGENTS.md) · [supabase/AGENTS.md](supabase/AGENTS.md)

## Non-Obvious Design Decisions (Do Not Reverse)

1. **No Celery / Celery Beat**: Scheduling reuses the existing Redis queue, `run_attempts` leases, `job_outbox`, and Postgres-locked `backend/jobs/scheduler.py`. Do not introduce Celery.
2. **MCP Client Only (`llm/tools/`)**: Never expose this app as an MCP server. External MCP servers (GitHub read-only; Manim optional isolated renderer) are consumed exclusively through `MCPClientManager` + `ToolPolicyRegistry`.
3. **Pure HttpOnly Cookie Auth**: Never store JWTs or backend secrets in `frontend/`, `localStorage`, or `sessionStorage`.
4. **Supabase `pgvector` + Cloudflare Workers AI**: `pgvector` (384-dim HNSW) is the primary vector store and Cloudflare (`@cf/baai/bge-small-en-v1.5`) is the primary embedder; Chroma and HuggingFace are fallbacks only.
5. **Direct Gmail API (not Gmail MCP)** for automated email alerts (`backend/services/notifications.py`).
6. **Jev vs Groq Split**: Jev (`llm/providers/jev.py`) handles decisions with deterministic fallbacks; Groq (`ChatGroq`) handles generation. Never swap deterministic guardrails (`_is_safe_public_url`, `_verify_quote`, retry caps, RBAC) for LLM calls.
7. **Admin-Controlled `max_papers`**: Server enforces `max_papers_limit` (default `4`). Regular users cannot override it; only `PATCH /admin/settings` changes it.
8. **Admin Privacy Exclusion**: Admins are excluded from reading/modifying/exporting private `agent_memories` (`is_admin_caller` in Python + `public.is_admin_user()` RLS).
9. **Deferred Tracks (On Hold)**: REA knowledge exchange remains intentionally deferred unless explicitly requested. Manim Code & Video Explainer (`llm/explainer/` + optional `ENABLE_MCP_MANIM` rendering) is implemented — never execute LLM-generated Manim Python inside FastAPI or the Redis worker.

## Repo-Wide Invariants

- **Per-run isolation**: Pass `run_id`, `max_papers`, `max_queries`, `max_retries`, `model`, `expertise_level`, `direction`, `rag_collection` via `ResearchState` — never mutate global `settings`.
- **Decoupled report & RAG**: Persist reports even when RAG is `skipped`/`failed`; `/chat` returns `409` unless `rag_status == "indexed"`.
- **Schema parity**: Update `InMemory*` services, `Supabase*` services, Pydantic schemas, and tests together.
- **Secrets**: Never print, echo, or commit `.env` values. `backend/.env` and `llm/.env` stay strictly separated from `frontend/.env`.

## Required Checks Before Marking Done

```bash
.venv/bin/python -m unittest discover -s backend/tests -v
.venv/bin/python -m unittest discover -s llm/tests -v
.venv/bin/python -m llm.eval.benchmark
cd frontend && npm test && npm run build
```

All tests must pass offline (mock live LLM/Supabase/Redis calls; pass `InMemoryStore` + `InMemoryAuthService` in backend tests so tests never touch live `.env` services).
