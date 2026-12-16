-- Multi-Agent Research Assistant — Initial Supabase Postgres Schema
-- Includes durable runs, worker attempts/leases, sources/provenance, reports,
-- follow-up RAG chat messages, transactional job outbox, shared cache, and RLS.

create extension if not exists pgcrypto;

-- ── Helper: updated_at trigger ───────────────────────────────────────────────

create or replace function public.set_updated_at()
returns trigger
language plpgsql
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

-- ── 1. Research Runs ─────────────────────────────────────────────────────────

create table if not exists public.research_runs (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    topic text not null,
    options jsonb not null default '{}'::jsonb,
    idempotency_key text,
    status text not null default 'queued'
        check (status in ('queued', 'running', 'succeeded', 'failed')),
    stage text not null default 'queued',
    attempt_count integer not null default 0,
    active_attempt_id uuid,
    rag_status text not null default 'pending'
        check (rag_status in ('pending', 'indexed', 'skipped', 'failed')),
    rag_collection text,
    rag_chunk_count integer not null default 0,
    embedding_model text,
    error_message text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    completed_at timestamptz
);

create unique index if not exists idx_research_runs_user_idempotency
    on public.research_runs (user_id, idempotency_key)
    where idempotency_key is not null;

create index if not exists idx_research_runs_user_created
    on public.research_runs (user_id, created_at desc);

create index if not exists idx_research_runs_status
    on public.research_runs (status, created_at);

drop trigger if exists trg_research_runs_updated_at on public.research_runs;
create trigger trg_research_runs_updated_at
    before update on public.research_runs
    for each row execute function public.set_updated_at();

-- ── 2. Worker Attempts & Leases ──────────────────────────────────────────────

create table if not exists public.run_attempts (
    id uuid primary key default gen_random_uuid(),
    run_id uuid not null references public.research_runs(id) on delete cascade,
    attempt_number integer not null,
    worker_id text not null,
    status text not null default 'running'
        check (status in ('running', 'succeeded', 'failed', 'stalled')),
    lease_expires_at timestamptz not null,
    heartbeat_at timestamptz not null default now(),
    error_message text,
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    unique (run_id, attempt_number)
);

create index if not exists idx_run_attempts_run_status
    on public.run_attempts (run_id, status);

create index if not exists idx_run_attempts_lease
    on public.run_attempts (lease_expires_at)
    where status = 'running';

-- ── 3. Retrieved Sources & Provenance ────────────────────────────────────────

create table if not exists public.run_sources (
    id uuid primary key default gen_random_uuid(),
    run_id uuid not null references public.research_runs(id) on delete cascade,
    paper_id text not null,
    title text not null,
    authors jsonb not null default '[]'::jsonb,
    year integer,
    venue text,
    url text,
    pdf_url text,
    doi text,
    source text not null,
    citation_count integer not null default 0,
    relevance_score double precision,
    abstract_only boolean not null default true,
    summary jsonb,
    quotes jsonb not null default '[]'::jsonb,
    citation_string text,
    created_at timestamptz not null default now(),
    unique (run_id, paper_id)
);

create index if not exists idx_run_sources_run_id
    on public.run_sources (run_id);

-- ── 4. Generated Reports ─────────────────────────────────────────────────────

create table if not exists public.run_reports (
    run_id uuid primary key references public.research_runs(id) on delete cascade,
    synthesis text not null default '',
    formatted_markdown text not null default '',
    errors jsonb not null default '[]'::jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

drop trigger if exists trg_run_reports_updated_at on public.run_reports;
create trigger trg_run_reports_updated_at
    before update on public.run_reports
    for each row execute function public.set_updated_at();

-- ── 5. Follow-up RAG Chat Messages ───────────────────────────────────────────

create table if not exists public.chat_messages (
    id uuid primary key default gen_random_uuid(),
    run_id uuid not null references public.research_runs(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    role text not null check (role in ('user', 'assistant')),
    content text not null,
    sources jsonb not null default '[]'::jsonb,
    created_at timestamptz not null default now()
);

create index if not exists idx_chat_messages_run_created
    on public.chat_messages (run_id, created_at asc);

-- ── 6. Transactional Job Outbox ──────────────────────────────────────────────

create table if not exists public.job_outbox (
    id uuid primary key default gen_random_uuid(),
    run_id uuid not null references public.research_runs(id) on delete cascade,
    event_type text not null default 'run.queued',
    payload jsonb not null,
    dispatched_at timestamptz,
    dispatch_attempts integer not null default 0,
    last_error text,
    created_at timestamptz not null default now()
);

create index if not exists idx_job_outbox_pending
    on public.job_outbox (created_at asc)
    where dispatched_at is null;

-- ── 7. Shared Cache (replaces local SQLite in multi-worker production) ───────

create table if not exists public.cache_entries (
    cache_key text primary key,
    namespace text not null,
    value jsonb not null,
    expires_at timestamptz not null,
    created_at timestamptz not null default now()
);

create index if not exists idx_cache_entries_expires
    on public.cache_entries (expires_at);

-- ── Row Level Security (RLS) ─────────────────────────────────────────────────

alter table public.research_runs enable row level security;
alter table public.run_attempts enable row level security;
alter table public.run_sources enable row level security;
alter table public.run_reports enable row level security;
alter table public.chat_messages enable row level security;
alter table public.job_outbox enable row level security;
alter table public.cache_entries enable row level security;

-- research_runs: owner read/insert/delete
drop policy if exists "Users can view own runs" on public.research_runs;
create policy "Users can view own runs"
    on public.research_runs for select
    using (auth.uid() = user_id);

drop policy if exists "Users can create own runs" on public.research_runs;
create policy "Users can create own runs"
    on public.research_runs for insert
    with check (auth.uid() = user_id);

drop policy if exists "Users can delete own runs" on public.research_runs;
create policy "Users can delete own runs"
    on public.research_runs for delete
    using (auth.uid() = user_id);

-- run_attempts: owner read via parent run
drop policy if exists "Users can view own run attempts" on public.run_attempts;
create policy "Users can view own run attempts"
    on public.run_attempts for select
    using (
        exists (
            select 1 from public.research_runs r
            where r.id = run_attempts.run_id and r.user_id = auth.uid()
        )
    );

-- run_sources: owner read via parent run
drop policy if exists "Users can view own run sources" on public.run_sources;
create policy "Users can view own run sources"
    on public.run_sources for select
    using (
        exists (
            select 1 from public.research_runs r
            where r.id = run_sources.run_id and r.user_id = auth.uid()
        )
    );

-- run_reports: owner read via parent run
drop policy if exists "Users can view own run reports" on public.run_reports;
create policy "Users can view own run reports"
    on public.run_reports for select
    using (
        exists (
            select 1 from public.research_runs r
            where r.id = run_reports.run_id and r.user_id = auth.uid()
        )
    );

-- chat_messages: owner read/insert
drop policy if exists "Users can view own chat messages" on public.chat_messages;
create policy "Users can view own chat messages"
    on public.chat_messages for select
    using (auth.uid() = user_id);

drop policy if exists "Users can insert own chat messages" on public.chat_messages;
create policy "Users can insert own chat messages"
    on public.chat_messages for insert
    with check (
        auth.uid() = user_id
        and exists (
            select 1 from public.research_runs r
            where r.id = chat_messages.run_id and r.user_id = auth.uid()
        )
    );

-- job_outbox & cache_entries: backend/worker service_role only (no user policies)
