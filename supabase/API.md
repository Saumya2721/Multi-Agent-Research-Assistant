# Supabase Postgres API Reference (RPCs, Triggers, Views & RLS)

Database schema is defined additively in `supabase/migrations/`. All tables enable **Row Level Security (RLS)**. Vector columns use `pgvector` with **384 dimensions** (`@cf/baai/bge-small-en-v1.5`, HNSW `vector_cosine_ops`).

---

## RPC / Worker-to-DB Connection Overview

```mermaid
flowchart TB
    Auth["Supabase Auth<br/>(auth.users)"] -->|"on_auth_user_created / updated"| Sync["handle_auth_user_sync()<br/>(security definer)"]
    Sync --> Profiles["public.profiles"]

    API["FastAPI Backend<br/>(service_role)"] -->|"RPC"| MR["match_rag_chunks()"]
    API -->|"RPC"| MF["match_user_findings()"]
    API -->|"SELECT view"| GDPR["agent_memories_gdpr_export<br/>(security_invoker)"]

    Worker["Redis Worker<br/>(service_role)"] -->|"RPC (attempt-fenced)"| Save["save_run_results_tx()"]
    Sched["Scheduler Tick<br/>(service_role)"] -->|"RPC (lease lock)"| Lease["acquire_scheduler_lease()"]

    Save --> Sources["run_sources"]
    Sources -->|"trg_run_sources_sync_count"| Count["sync_run_paper_count()"]
    Count --> Runs["research_runs.paper_count"]
```

---

## Remote Procedure Calls (RPCs)

All RPCs below revoke `EXECUTE` from `public`, `anon`, and `authenticated`, and grant `EXECUTE` **exclusively to `service_role`**.

### `public.save_run_results_tx(...) -> boolean`
- **Defined in**: `20261229000001_sprint1_coverage_and_claims.sql`
- **Security**: `security definer`, `set search_path = public`, `service_role` only.
- **Caller**: `backend/jobs/worker.py` (via `SupabaseStore.save_run_results`).
- **Purpose**: Atomically persists a completed run inside a single transaction, fenced by `active_attempt_id`. Locks the `research_runs` row `FOR UPDATE`; if `active_attempt_id IS DISTINCT FROM p_attempt_id`, returns `false` without writing (prevents stale workers from overwriting a reclaimed run).
- **Side effects on match**: Upserts `run_sources`, upserts `run_reports`, updates `research_runs` (`status='succeeded'`, `stage='complete'`, `rag_*`, `branch_statuses`, `telemetry`), marks `run_attempts.status='succeeded'`, and returns `true`.
- **Parameters**:

| Parameter | Type | Default |
| --- | --- | --- |
| `p_run_id` | `uuid` | required |
| `p_attempt_id` | `uuid` | required |
| `p_sources` | `jsonb` | required (array of paper rows incl. `source_coverage`, `evidence_spans`, `claims`) |
| `p_synthesis` | `text` | required |
| `p_structured_synthesis` | `jsonb` | required |
| `p_formatted_markdown` | `text` | required |
| `p_errors` | `jsonb` | required |
| `p_rag_status` | `text` | required |
| `p_rag_collection` | `text` | required |
| `p_rag_chunk_count` | `integer` | required |
| `p_embedding_model` | `text` | required |
| `p_rag_skip_reason` | `text` | `null` |
| `p_branch_statuses` | `jsonb` | `'{}'::jsonb` |
| `p_claim_verification_summary` | `jsonb` | `'{}'::jsonb` |
| `p_workflow_version` | `text` | `'v2.0'` |
| `p_telemetry` | `jsonb` | `'{}'::jsonb` |
| `p_search_scope` | `jsonb` | `'{}'::jsonb` |

---

### `public.match_rag_chunks(p_collection_name, p_query_embedding, p_match_count) -> table`
- **Defined in**: `20261229000002_pgvector_rag.sql`
- **Security**: `security definer`, `set search_path = public`, `service_role` only.
- **Caller**: `llm/rag/query.py` (during `/chat` and message-edit regeneration).
- **Parameters**:
  - `p_collection_name text` — strictly scoped per run (`run_<run_id>`).
  - `p_query_embedding vector(384)`
  - `p_match_count integer default 5` (clamped server-side to `1..25`).
- **Returns**: `(paper_id text, title text, section text, content text, similarity double precision)` ordered by cosine distance `<=>`.

---

### `public.match_user_findings(p_user_id, p_query_embedding, p_match_count) -> table`
- **Defined in**: `20261231000001_sprint2_knowledge_and_objectives.sql`
- **Security**: `security definer`, `set search_path = public`, `service_role` only.
- **Caller**: `llm/rag/findings_index.py` / `backend/services/knowledge_service.py` (via `GET /findings/search?q=` and change detection).
- **Parameters**:
  - `p_user_id uuid` — mandatory tenant isolation scope.
  - `p_query_embedding vector(384)`
  - `p_match_count integer default 10` (clamped server-side to `1..50`).
- **Returns**: `(finding_id uuid, similarity double precision)` ordered by cosine distance. Joins `public.findings` to **exclude `status = 'revoked'`** and enforces `fe.user_id = p_user_id AND f.user_id = p_user_id`.

---

### `public.acquire_scheduler_lease(p_lease_name, p_holder_id, p_lease_seconds) -> boolean`
- **Defined in**: `20261231000001_sprint2_knowledge_and_objectives.sql`
- **Security**: `security definer`, `set search_path = public`, `service_role` only.
- **Caller**: `backend/jobs/scheduler.py` (runs inside the worker loop, replacing Celery Beat).
- **Parameters**:
  - `p_lease_name text`
  - `p_holder_id text`
  - `p_lease_seconds integer default 60` (floor of `10` seconds).
- **Behavior**: Atomic upsert into `public.scheduler_leases`; succeeds only if no lease exists, the existing lease expired (`expires_at < now()`), or the caller already holds it. Returns `true` if acquired, `false` otherwise.

### Atomic Job, Quota & Upload RPCs (`20261231000003` & `20261231000004`)
All `security definer`, `set search_path = public`, `service_role` only:
- `public.create_run_with_outbox_tx(p_user_id, p_topic, p_options, p_idempotency_key, p_objective_id, p_objective_version, p_max_runs_per_hour, p_upload_paper) -> jsonb` — Serializes per user via `pg_advisory_xact_lock`, checks idempotency first, enforces atomic hourly quota, strips `uploaded_paper` from `options`, inserts `research_runs` + `job_outbox` + optional `run_upload_payloads`, and returns `{"run": ..., "created": bool, "quota_exceeded": bool}`.
- `public.retry_run_tx(p_run_id, p_user_id, p_max_attempts) -> jsonb` — Row-locked retry requiring `status = 'failed'` and `attempt_count < p_max_attempts`; resets run and inserts `job_outbox` atomically.
- `public.claim_attempt_tx(p_run_id, p_worker_id, p_lease_seconds) -> jsonb` — Row-locked attempt claim preventing concurrent double-claims across workers.
- `public.reclaim_stalled_attempts_tx(p_max_attempts) -> jsonb` — Uses `FOR UPDATE SKIP LOCKED` to flip expired attempts to `stalled` and atomically requeue (+ `job_outbox`) or fail.
- `public.app_settings` — Singleton table (`id = 1`, `service_role` only) persisting `default_max_papers` and `max_papers_limit` across API restarts and scheduler ticks.
- `public.run_upload_payloads` — Transient `service_role`-only table (`run_id` FK cascade delete) holding extracted uploaded PDF text until the worker finishes.

---

## Trigger Functions & RLS Helpers

| Function | Defined in | Security Mode | Trigger / Purpose |
| --- | --- | --- | --- |
| `public.set_updated_at()` | `20261216000001_initial_schema.sql` | default (`invoker`) | Sets `updated_at = now()` on `BEFORE UPDATE` triggers (`profiles`, `chat_threads`, `agent_memories`, etc.). |
| `public.handle_auth_user_sync()` | `20261229000003_auth_profiles.sql` | `security definer` | Fired `AFTER INSERT` and `AFTER UPDATE OF email, email_confirmed_at, raw_user_meta_data` on `auth.users`. Syncs `public.profiles`, sanitizes username to `^[a-zA-Z0-9_]{3,24}$`, and appends an ID suffix on collision so auth signup never fails. |
| `public.sync_run_paper_count()` | `20261230000001_dashboard_threads_memory.sql` | `security definer` | Fired `AFTER INSERT OR DELETE` on `public.run_sources`; recomputes `research_runs.paper_count`. |
| `public.is_admin_user() -> boolean` | `20261230000001_dashboard_threads_memory.sql` | `sql stable security definer` | Returns `true` if `auth.uid()` has `role = 'admin'` in `public.profiles`. Used by `agent_memories` RLS policies and GDPR export view to **exclude admins from private user memories**. |

---

## Views

### `public.agent_memories_gdpr_export`
- **Defined in**: `20261230000001_dashboard_threads_memory.sql`
- **Security**: `with (security_invoker = true, security_barrier = true)` — runs with the **caller's** permissions and RLS.
- **Grants**: Revoked from `public`, `anon`; `SELECT` granted to `authenticated`, `service_role`.
- **Columns**: `(user_id uuid, memories jsonb)` — aggregates all caller's memory objects ordered by `(created_at, id)`, filtered by `m.user_id = auth.uid() AND NOT public.is_admin_user()`.

---

## Table Access & RLS Summary

| Table | RLS / Ownership Rule | Special Grants / Constraints |
| --- | --- | --- |
| `profiles` | `auth.uid() = id`; update `with check` blocks changing `role` or `email_verified`. | Revoked `all` from `anon, authenticated`; column-level `UPDATE (username, avatar_url)` only (`20261229000004_auth_hardening.sql`). `service_role` has `all`. |
| `research_runs` / `run_sources` / `run_reports` / `chat_messages` | Scoped to owner (`auth.uid() = user_id` or parent run ownership). | Cascade delete removes dependent rows and vectors. |
| `rag_chunks` | `SELECT` / `DELETE` scoped to parent `research_runs.user_id = auth.uid()`. | `unique (collection_name, chunk_key)`; 384-dim HNSW index. |
| `chat_threads` | Full CRUD scoped to `auth.uid() = user_id` (and parent run ownership on `INSERT`). | Soft delete via `deleted_at`; rolling summary cursor via `summary_through_message_id`. |
| `agent_memories` | `SELECT`, `UPDATE`, `DELETE` require `auth.uid() = user_id AND NOT public.is_admin_user()`. | Revoked `all` from `anon, authenticated`; column-level `UPDATE (kind, content, importance, is_active, disabled_at)` only; inserts run via `service_role`. |
| `papers` / `paper_sources` / `research_objectives` / `research_objective_versions` / `objective_papers` / `findings` / `finding_versions` / `finding_embeddings` | User-owned rows scoped by `auth.uid() = user_id`. | `finding_embeddings` uses 384-dim HNSW index. |
| `research_updates` | `SELECT` and `UPDATE` (mark read) scoped to `auth.uid() = user_id`. | `unique (user_id, idempotency_key)` prevents duplicate alerts. |
| `scheduler_leases` | RLS enabled; no access for `anon`/`authenticated`. | `service_role` only. |
| `run_explainers` | Full CRUD scoped to `auth.uid() = user_id` (and parent run ownership on `INSERT`). | Stores storyboard, AST-validated Manim CE script, and optional `explainer-videos` Storage path (never MP4 bytes). |

---

## Related Docs

- [supabase/AGENTS.md](file:///Users/saumya/Documents/Multi-Agent-Research-Assistant/supabase/AGENTS.md) — Migration rules & RLS invariants.
- [supabase/README.md](file:///Users/saumya/Documents/Multi-Agent-Research-Assistant/supabase/README.md) — Schema architecture & how to push migrations.
- [backend/api/API.md](file:///Users/saumya/Documents/Multi-Agent-Research-Assistant/backend/api/API.md) — HTTP endpoints consuming these RPCs.
