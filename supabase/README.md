# Supabase Database (`supabase/`)

Postgres schema migrations, Row Level Security (RLS) policies, `pgvector` embeddings, and atomic RPC functions for the Multi-Agent Research Assistant.

> For contributor rules & CLI gotchas see [AGENTS.md](AGENTS.md). For RPC & view contracts see [API.md](API.md).

## Schema Overview

```mermaid
erDiagram
    AUTH_USERS ||--|| PROFILES : synced_by_trigger
    AUTH_USERS ||--o{ RESEARCH_RUNS : owns
    AUTH_USERS ||--o{ RESEARCH_OBJECTIVES : owns
    AUTH_USERS ||--o{ AGENT_MEMORIES : owns
    AUTH_USERS ||--o{ PAPERS : owns
    AUTH_USERS ||--o{ FINDINGS : owns
    RESEARCH_RUNS ||--o{ RUN_ATTEMPTS : leases
    RESEARCH_RUNS ||--o{ RUN_SOURCES : snapshots
    RESEARCH_RUNS ||--|| RUN_REPORTS : synthesis
    RESEARCH_RUNS ||--o{ RAG_CHUNKS : vectors_384d
    RESEARCH_RUNS ||--o{ CHAT_THREADS : threads
    CHAT_THREADS ||--o{ CHAT_MESSAGES : messages
    RESEARCH_OBJECTIVES ||--o{ RESEARCH_OBJECTIVE_VERSIONS : versions
    RESEARCH_OBJECTIVES ||--o{ OBJECTIVE_PAPERS : tracks
    RESEARCH_OBJECTIVES ||--o{ RESEARCH_UPDATES : alerts
    PAPERS ||--o{ PAPER_SOURCES : providers
    FINDINGS ||--o{ FINDING_VERSIONS : history
    FINDINGS ||--|| FINDING_EMBEDDINGS : vectors_384d
```

## Migration Order

| # | File | Purpose |
| --- | --- | --- |
| 1 | `20261216000001_initial_schema.sql` | `research_runs`, `run_attempts`, `run_sources`, `run_reports`, `chat_messages`, `job_outbox`, `cache_entries` |
| 2 | `20261229000001_sprint1_coverage_and_claims.sql` | Coverage, claim, telemetry, branch-status columns & `save_run_results_tx` RPC |
| 3 | `20261229000002_pgvector_rag.sql` | `vector` extension, `rag_chunks` (384-dim HNSW), `match_rag_chunks` RPC |
| 4 | `20261229000003_auth_profiles.sql` | `public.profiles`, `handle_auth_user_sync()` trigger, RLS |
| 5 | `20261229000004_auth_hardening.sql` | `suspended_at` column & column-level grants on `profiles` |
| 6 | `20261230000001_dashboard_threads_memory.sql` | `pg_trgm`, dashboard metadata & `paper_count` trigger, `chat_threads`, `agent_memories`, `is_admin_user()`, `agent_memories_gdpr_export` |
| 7 | `20261231000001_sprint2_knowledge_and_objectives.sql` | `papers`, `paper_sources`, `research_objectives`, versions, `objective_papers`, `findings`, `finding_versions`, `finding_embeddings`, `match_user_findings`, `research_updates`, `scheduler_leases`, `acquire_scheduler_lease` |
| 8 | `20261231000002_backfill_profiles.sql` | Backfills `public.profiles` for pre-trigger `auth.users` rows |
| 9 | `20261231000003_atomic_jobs_and_settings.sql` | `app_settings` singleton, `create_run_with_outbox_tx`, `retry_run_tx`, `claim_attempt_tx`, `reclaim_stalled_attempts_tx` |
| 10 | `20261231000004_atomic_quota_and_uploads.sql` | `run_upload_payloads` (`service_role` only) and advisory-locked atomic quota + upload insert inside `create_run_with_outbox_tx` |
| 11 | `20261231000005_explainer_artifacts.sql` | `public.run_explainers` (curated chunks, storyboard, AST-validated Manim code, render metadata, owner RLS) |

## Security & Privacy Design
- **Every user-owned table enables RLS** scoped to `auth.uid()`.
- **Privilege escalation blocked**: `authenticated` can only update `(username, avatar_url)` on `profiles`; `role`, `email_verified`, and `suspended_at` are `service_role`-only.
- **Admin privacy on memories**: Admins are blocked from viewing, updating, deleting, or exporting `agent_memories` via `not public.is_admin_user()`.
- **Vector isolation**: `rag_chunks` are strictly scoped by `run_<run_id>`; `match_user_findings` filters by `user_id` and excludes `revoked` findings.

## Applying Migrations

```bash
supabase login
supabase link --project-ref <your-project-ref>
supabase db push --remote --yes
```

CI applies all 11 migrations from empty state against `pgvector/pgvector:pg16` and runs `supabase/tests/verify_migrations_and_rpcs.sql`.

## Dashboard Checklist
- **Authentication → URL Configuration**: Site URL `http://localhost:5173`, Redirect URLs `http://localhost:5173/**` (add production origin on deploy).
- **Authentication → Sign In / Providers → Email**: Confirm email ON.
- **Authentication → Sign In / Providers → Google**: Paste Client #1 ID & Secret if `GOOGLE_OAUTH_ENABLED=true`.
- **Secrets**: `SUPABASE_SERVICE_ROLE_KEY` and `SUPABASE_JWT_SECRET` belong in `backend/.env` only.
