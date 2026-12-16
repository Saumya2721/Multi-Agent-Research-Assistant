# Supabase Setup & Migrations

This folder contains the Postgres schema migrations for the Multi-Agent Research Assistant.

## Applying the Migration

1. Create a new project in the [Supabase Dashboard](https://supabase.com/dashboard).
2. **Option A — SQL Editor (simplest):**
   - Open **SQL Editor** in your Supabase project.
   - Paste the contents of `migrations/20261216000001_initial_schema.sql` and click **Run**.
3. **Option B — Supabase CLI:**
   ```bash
   supabase link --project-ref <your-project-ref>
   supabase db push
   ```

## Required Values for `.env`

From **Project Settings → API** and **Project Settings → Database**:
- `SUPABASE_URL` — Project URL (`https://<ref>.supabase.co`)
- `SUPABASE_ANON_KEY` — Publishable/anon key (used by React frontend)
- `SUPABASE_SERVICE_ROLE_KEY` — Service role key (used by `backend/` and `llm/` worker only — **never** expose to frontend)
- `SUPABASE_JWT_SECRET` (or JWKS URL derived from `SUPABASE_URL`) — Used by FastAPI to verify user JWTs
- `DATABASE_URL` — Postgres connection string (`postgresql://postgres:...@db.<ref>.supabase.co:5432/postgres`)
