# Backend (`backend/`)

FastAPI API server, HttpOnly cookie JWT authentication & RBAC, Upstash/Redis background worker, Postgres-locked objective scheduler, persistence services, PDF upload pipeline, and notification delivery.

> For contributor rules & invariants see [AGENTS.md](AGENTS.md). For endpoint contracts & sequence diagrams see [api/API.md](api/API.md).

## Directory Structure

```text
backend/
├── api/
│   ├── app.py                # FastAPI factory, health, config limits, runs, topic refinement, simplify
│   ├── auth_routes.py        # Signup, signin, cookies, refresh, reset, PKCE & Google OAuth
│   ├── admin_routes.py       # RBAC user management, max_papers settings, MCP status, /internal/ping
│   ├── chat_routes.py        # Multi-chat threads, undo/edit turn, memory status, compat aliases
│   ├── memory_routes.py      # Long-term memories CRUD & GDPR export (admins excluded)
│   ├── objectives_routes.py  # Persistent objectives, findings search/versions/revoke, updates feed
│   ├── documents_routes.py   # User PDF uploads (/runs/from-document, /objectives/{id}/documents)
│   ├── explainer_routes.py   # Manim storyboard, AST-validated .py script, optional MCP MP4 render
│   ├── schemas.py            # Pydantic v2 request/response models
│   └── API.md                # Full HTTP contract & flow diagrams
├── core/
│   ├── config.py             # BackendConfig loaded from backend/.env
│   ├── auth.py               # Bearer JWT / HttpOnly cookie verification + Origin CSRF guard
│   ├── dependencies.py       # require_role, require_admin_role, require_internal_service
│   └── rate_limit.py         # Sliding-window auth limiter (Redis w/ in-memory fallback)
├── jobs/
│   ├── queue.py              # Upstash TLS-safe Redis list queue (LPUSH/BRPOP)
│   ├── worker.py             # Leases, heartbeats, outbox sweeper, LangGraph runner, post-run hook
│   └── scheduler.py          # Postgres-lease-locked objective scheduler tick (no Celery)
├── services/
│   ├── store.py              # ResearchStore protocol + InMemoryStore + SupabaseStore
│   ├── auth_service.py       # SupabaseAuthService + InMemoryAuthService + 30s profile cache
│   ├── memory_service.py     # Jaccard dedup, per-user cap, background extraction hook
│   ├── knowledge_service.py  # Canonical papers, versioned findings, objectives, updates, leases
│   ├── documents.py          # PDF validation, sanitized filenames, single-doc pipeline runner
│   ├── notifications.py      # NotificationChannel (InApp + optional Gmail API OAuth sender)
│   └── research.py           # Thin wrapper importing llm/ entry points
└── tests/                    # Offline hermetic unit tests (14 test files)
```

## Architecture & How It Works

```mermaid
flowchart TB
    Req["HTTP Request"] --> Auth["core/auth.py (Cookie or Bearer JWT)"]
    Auth --> Profile["Profile Cache (30s TTL) + Suspended Check"]
    Profile --> Router["FastAPI Routers (api/)"]
    Router --> Store["SupabaseStore / InMemoryStore"]
    Router --> Outbox["job_outbox row"]
    Outbox --> Redis["Redis Queue (jobs/queue.py)"]
    Redis --> Worker["Worker (jobs/worker.py)"]
    Maint["Maintenance Thread<br/>(Reclaim leases · Sweep outbox · Scheduler tick)"] --> Redis
    Worker --> Pipeline["LangGraph (llm/)"]
    Worker --> KS["KnowledgeService<br/>(papers, findings, changes)"]
    KS --> Notify["NotificationDispatcher<br/>(In-App + Gmail API)"]
```

### Key Workflows
1. **Run execution & crash recovery**: `POST /runs`, `/runs/from-document`, `/runs/{id}/rerun`, `/objectives/{id}/run-now`, and `scheduler.py` all call `create_run_with_outbox_tx` (atomic `research_runs` + `job_outbox` + per-user advisory-locked hourly quota + optional `run_upload_payloads`). The worker claims an attempt lease (`claim_attempt_tx`), sends heartbeats every 20s, runs LangGraph (or `run_single_document_pipeline` for PDF uploads), deletes transient upload payloads, and persists results atomically via `save_run_results_tx`. If Redis drops or a worker dies, the maintenance thread sweeps pending outbox rows and reclaims expired leases (`reclaim_stalled_attempts_tx`).
2. **Scheduled objectives (no Celery)**: Every `SCHEDULER_TICK_SECONDS` (default 60s), the worker acquires `acquire_scheduler_lease` in Postgres, queues due objectives with deterministic `obj:{id}:{window_bucket}` idempotency keys, enforces hourly quotas, and auto-pauses objectives after `3` consecutive failures.
3. **Authentication**: Supabase Auth issues JWTs; FastAPI stores them in `HttpOnly` cookies (`mara_access_token`, `mara_refresh_token`). Mutating cookie requests verify `Origin` against `CORS_ORIGINS` / `FRONTEND_URL`. Password complexity is enforced on signup/reset only.
4. **Notifications**: `InAppNotificationChannel` is always active for material updates. When `ENABLE_GMAIL_ALERTS=true` and all 4 Gmail OAuth vars are set, `GmailNotificationChannel` exchanges the refresh token for an access token and sends email via the Gmail API.

## Design Decisions & Rationale
- **Why no Celery?** Redis + `run_attempts` leases + `job_outbox` + a Postgres-locked tick already gives durable retries, idempotency, and multi-worker safety without running Celery Beat or a second broker.
- **Why `InMemory*` parity?** Every service supports an in-memory implementation so all `backend/tests` run deterministically offline in ~1s without touching Supabase or Redis.
- **Why admin-controlled `max_papers`?** Caps free-tier Groq/API consumption and latency; regular users see `4` (read-only), admins adjust via `PATCH /admin/settings`.
- **Why separate `backend/.env`?** Isolates Supabase service role, JWT secret, Redis URL, and Gmail/OAuth secrets from LLM provider keys and the frontend bundle.

## Configuration (`backend/.env`)

| Group | Variables |
| --- | --- |
| Supabase | `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_JWT_SECRET` |
| Redis | `REDIS_URL` (`rediss://` for Upstash TLS), `REDIS_QUEUE_KEY` |
| Auth & Cookies | `CORS_ORIGINS`, `FRONTEND_URL`, `COOKIE_SECURE`, `COOKIE_SAMESITE`, `REQUIRE_VERIFIED_EMAIL` |
| Google OAuth | `GOOGLE_OAUTH_ENABLED`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` |
| Gmail Alerts | `ENABLE_GMAIL_ALERTS`, `GMAIL_SENDER_EMAIL`, `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN` |
| RBAC & Quotas | `INTERNAL_SERVICE_KEY`, `TRUST_PROXY_HEADERS=false`, `AUTH_RATE_LIMIT_PER_MINUTE`, `DEFAULT_MAX_PAPERS=4`, `MAX_PAPERS_LIMIT=4`, `MAX_RUNS_PER_USER_HOUR=20`, `ALLOWED_MODELS` |
| Worker & Limits | `WORKER_LEASE_SECONDS`, `WORKER_HEARTBEAT_SECONDS`, `MAX_RETRY_ATTEMPTS`, `MEMORY_PER_USER_LIMIT`, `MEMORY_IMPORTANCE_THRESHOLD`, `MAX_OBJECTIVES_PER_USER`, `SCHEDULER_TICK_SECONDS` |

## Running & Testing

```bash
# API server
.venv/bin/uvicorn backend.api.app:app --reload --port 8000

# Background worker + objective scheduler
.venv/bin/python -m backend.jobs.worker

# Offline unit tests
.venv/bin/python -m unittest discover -s backend/tests -v
```
