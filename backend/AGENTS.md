# backend/AGENTS.md

Rules and non-obvious invariants for `backend/` (FastAPI API, auth/RBAC, worker, scheduler, services).

## Key Design Decisions

- **Role checks use `request.state.profile`, NOT `AuthenticatedUser`**: `AuthenticatedUser` only holds `(id, email, email_verified)`. Always resolve roles via `require_role` / `require_admin_role` (`core/dependencies.py`) or `is_admin_caller` (`api/memory_routes.py`).
- **Two-tier auth**: Accept either HttpOnly `mara_access_token` cookie (with CSRF `Origin` allowlist on mutating methods) OR `Authorization: Bearer <jwt>`.
- **Strict password policy on signup/reset only**: Never enforce complexity rules on `/auth/signin` (existing users must always be able to sign in).
- **Test-safe `create_app` wiring**: Passing `InMemoryStore` automatically selects `InMemoryMemoryService` and `InMemoryKnowledgeService` (defaulting to `InAppNotificationChannel` only — never Gmail/Supabase). Always also pass `InMemoryAuthService` in unit tests. Module-level `app` is created lazily via `__getattr__("app")` so importing `create_app` never touches live `.env` services.
- **Atomic RPCs & persistent settings**: `SupabaseStore` uses Postgres RPCs (`create_run_with_outbox_tx` with per-user advisory lock quota check, `retry_run_tx`, `claim_attempt_tx`, `reclaim_stalled_attempts_tx`). `app_settings` persists `max_papers` caps across restarts and scheduler ticks.
- **Transient PDF payloads**: Uploaded PDFs are stream-capped (`413` early), raw bytes are never stored on local disk, and extracted text is isolated in `run_upload_payloads` (deleted by the worker after saving results — never placed in `research_runs.options`).
- **Proxy headers opt-in**: `core/rate_limit.py` ignores `X-Forwarded-For` unless `TRUST_PROXY_HEADERS=true`.
- **DB-backed `email_verified`**: Authorization checks prefer `request.state.profile["email_verified"]`; JWT parsing defaults missing `user_metadata.email_verified` to `False`.
- **Upstash Redis TLS timeouts**: `jobs/queue.py` sets `socket_timeout=35` > `brpop(timeout=20)` and catches `TimeoutError` → `None`. Never lower `socket_timeout` to match `brpop` timeout.
- **Outbox & leases**: `create_run_with_outbox`, `retry_run`, `claim_attempt`, and `reclaim_stalled_attempts` run transactionally via Postgres RPCs and enforce `max_retry_attempts` and `max_runs_per_user_hour`. `worker.py` must release/fail a claimed attempt if `get_run` returns `None`.
- **Auto-memory extraction runs in `BackgroundTasks`**: Never block `/chat` waiting for memory extraction, and skip both injection and extraction for admin callers.
- **Non-fatal post-run hooks**: Failures in `knowledge.ingest_run_knowledge` or `GmailNotificationChannel` must log warnings and never flip a succeeded report to `failed`.
- **Rerun model validation**: Only validate `body.model` against `ALLOWED_MODELS` when explicitly supplied by the caller (prevents blocking reruns when the default `.env` model differs from `ALLOWED_MODELS`).

## What Not to Touch / Change

- Do not add Celery or a second job broker; keep `jobs/scheduler.py` inside the worker's maintenance thread.
- Do not bypass `max_papers_config` clamping on `/runs`, `/runs/{id}/rerun`, `/objectives`, `/objectives/{id}/run-now`, or `scheduler.py`.
- Do not bypass `is_admin_caller` on `/memories*`.
- Do not drop backward-compatible `/runs/{id}/messages` and `/runs/{id}/chat` aliases (they delegate to the default `"General"` thread).
- Do not expose `SUPABASE_SERVICE_ROLE_KEY`, `INTERNAL_SERVICE_KEY`, or Gmail credentials in responses or logs.

## Required Checks

- Add/update matching `InMemory*` and `Supabase*` methods and Pydantic schemas together.
- Verify offline: `.venv/bin/python -m unittest discover -s backend/tests -v`
- For auth/RBAC/admin/memory changes, include tests verifying `403`/isolation across two users and an admin account.
