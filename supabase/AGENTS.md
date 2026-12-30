# supabase/AGENTS.md

Rules and non-obvious invariants for `supabase/` (Postgres migrations, RLS, pgvector, RPCs).

## Key Design Decisions

- **Additive migrations only**: Never edit or delete an already-applied migration file. Add a new timestamped `.sql` file in `supabase/migrations/`.
- **RLS on every user-owned table**: Enable Row Level Security and enforce `auth.uid() = user_id` (or `auth.uid() = id` on `profiles`, or run ownership join on `rag_chunks`).
- **Column-level grants on `profiles`**: `authenticated` may only `UPDATE (username, avatar_url)` — `role`, `email_verified`, and `suspended_at` are `service_role`-only.
- **Admin privacy on `agent_memories`**: Keep `not public.is_admin_user()` on SELECT/UPDATE/DELETE policies and on `agent_memories_gdpr_export` (`security_invoker = true, security_barrier = true`).
- **Fixed vector dimension**: `rag_chunks` and `finding_embeddings` use `vector(384)` matching `@cf/baai/bge-small-en-v1.5` and `BAAI/bge-small-en-v1.5`. Changing embedding models with a different dimension requires a new migration.
- **Atomic result persistence**: `save_run_results_tx` checks `active_attempt_id` so stalled/duplicate workers can never overwrite newer attempts.
- **Atomic job, quota & upload isolation**: `create_run_with_outbox_tx`, `retry_run_tx`, `claim_attempt_tx`, and `reclaim_stalled_attempts_tx` keep queue/lease transitions transactional. `create_run_with_outbox_tx` uses a per-user `pg_advisory_xact_lock` for atomic hourly quotas and writes transient PDF data into `service_role`-only `run_upload_payloads` (never `research_runs.options`).
- **Persistent admin settings**: `public.app_settings` (singleton row `id = 1`, `service_role` only) persists `default_max_papers` and `max_papers_limit`.
- **CI Postgres verification**: `supabase/tests/verify_migrations_and_rpcs.sql` runs against disposable `pgvector/pgvector:pg16` in `.github/workflows/ci.yml`.
- **Scheduler lease RPC**: `acquire_scheduler_lease` enforces single-worker objective scheduling without Celery.
- **Profile trigger backfill**: `handle_auth_user_sync` handles new/updated `auth.users` rows (with collision suffixing). Existing pre-trigger rows were backfilled by `20261231000002_backfill_profiles.sql`.

## CLI Gotcha

- Supabase CLI v3 defaults `supabase db push` to a local Docker stack (`127.0.0.1:54322`). Always use:
  ```bash
  supabase db push --remote --yes
  ```
- Keep `backend/tests/test_supabase_migration.py` updated whenever adding migration files.
- Never commit database passwords, service-role keys, or access tokens.
