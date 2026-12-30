-- Dashboard Cards, Multi-Chat Threads, Short-Term Memory & Long-Term Agent Memories
-- Additive migration supporting Modules M1, M2, and M3.

create extension if not exists pg_trgm;

-- ── 1. Dashboard metadata on research_runs (Module M1) ───────────────────────

alter table public.research_runs
    add column if not exists is_pinned boolean not null default false,
    add column if not exists is_archived boolean not null default false,
    add column if not exists tags jsonb not null default '[]'::jsonb,
    add column if not exists paper_count integer not null default 0;

create index if not exists idx_research_runs_topic_trgm
    on public.research_runs using gin (topic gin_trgm_ops);

create index if not exists idx_research_runs_user_pin_created
    on public.research_runs (user_id, is_archived, is_pinned desc, created_at desc);

-- Backfill paper_count for existing runs
update public.research_runs r
set paper_count = sub.cnt
from (
    select run_id, count(*)::integer as cnt
    from public.run_sources
    group by run_id
) sub
where r.id = sub.run_id;

-- Keep paper_count accurate automatically when run_sources change
create or replace function public.sync_run_paper_count()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
    v_run_id uuid := coalesce(new.run_id, old.run_id);
begin
    update public.research_runs
    set paper_count = (
        select count(*)::integer from public.run_sources where run_id = v_run_id
    )
    where id = v_run_id;
    return null;
end;
$$;

drop trigger if exists trg_run_sources_sync_count on public.run_sources;
create trigger trg_run_sources_sync_count
    after insert or delete on public.run_sources
    for each row execute function public.sync_run_paper_count();

-- ── 2. Chat Threads & Message Metadata (Module M2) ───────────────────────────

create table if not exists public.chat_threads (
    id uuid primary key default gen_random_uuid(),
    run_id uuid not null references public.research_runs(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    title text not null default 'General',
    summary text not null default '',
    summary_through_message_id uuid,
    deleted_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_chat_threads_run_active
    on public.chat_threads (run_id, updated_at desc)
    where deleted_at is null;

create index if not exists idx_chat_threads_user
    on public.chat_threads (user_id, updated_at desc);

drop trigger if exists trg_chat_threads_updated_at on public.chat_threads;
create trigger trg_chat_threads_updated_at
    before update on public.chat_threads
    for each row execute function public.set_updated_at();

alter table public.chat_messages
    add column if not exists thread_id uuid references public.chat_threads(id) on delete cascade,
    add column if not exists metadata jsonb not null default '{}'::jsonb;

create index if not exists idx_chat_messages_thread_created
    on public.chat_messages (thread_id, created_at asc);

alter table public.chat_threads enable row level security;

drop policy if exists "Users can view own chat threads" on public.chat_threads;
create policy "Users can view own chat threads"
    on public.chat_threads for select
    using (auth.uid() = user_id);

drop policy if exists "Users can create own chat threads" on public.chat_threads;
create policy "Users can create own chat threads"
    on public.chat_threads for insert
    with check (
        auth.uid() = user_id
        and exists (
            select 1 from public.research_runs r
            where r.id = chat_threads.run_id and r.user_id = auth.uid()
        )
    );

drop policy if exists "Users can update own chat threads" on public.chat_threads;
create policy "Users can update own chat threads"
    on public.chat_threads for update
    using (auth.uid() = user_id)
    with check (auth.uid() = user_id);

drop policy if exists "Users can delete own chat threads" on public.chat_threads;
create policy "Users can delete own chat threads"
    on public.chat_threads for delete
    using (auth.uid() = user_id);

-- ── 3. Long-Term Agent Memories (Module M3, GDPR-safe) ───────────────────────

create table if not exists public.agent_memories (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    run_id uuid references public.research_runs(id) on delete cascade,
    kind text not null default 'fact'
        check (kind in ('preference', 'decision', 'fact')),
    content text not null,
    importance double precision not null default 0.8
        check (importance >= 0.0 and importance <= 1.0),
    is_active boolean not null default true,
    disabled_at timestamptz,
    last_accessed_at timestamptz not null default now(),
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_agent_memories_user_active
    on public.agent_memories (user_id, is_active, importance desc, created_at desc);

create index if not exists idx_agent_memories_user_run
    on public.agent_memories (user_id, run_id);

drop trigger if exists trg_agent_memories_updated_at on public.agent_memories;
create trigger trg_agent_memories_updated_at
    before update on public.agent_memories
    for each row execute function public.set_updated_at();

alter table public.agent_memories enable row level security;

-- Helper: exclude admins from reading private user memories
create or replace function public.is_admin_user()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
    select exists (
        select 1 from public.profiles
        where id = auth.uid() and role = 'admin'
    );
$$;

drop policy if exists "Users can view own memories" on public.agent_memories;
create policy "Users can view own memories"
    on public.agent_memories for select
    using (auth.uid() = user_id and not public.is_admin_user());

drop policy if exists "Users can update own memories" on public.agent_memories;
create policy "Users can update own memories"
    on public.agent_memories for update
    using (auth.uid() = user_id and not public.is_admin_user())
    with check (auth.uid() = user_id and not public.is_admin_user());

drop policy if exists "Users can delete own memories" on public.agent_memories;
create policy "Users can delete own memories"
    on public.agent_memories for delete
    using (auth.uid() = user_id and not public.is_admin_user());

revoke all on public.agent_memories from anon, authenticated;
grant select, delete on public.agent_memories to authenticated;
grant update (kind, content, importance, is_active, disabled_at) on public.agent_memories to authenticated;
grant all on public.agent_memories to service_role;

create or replace view public.agent_memories_gdpr_export
with (security_invoker = true, security_barrier = true)
as
select m.user_id,
       jsonb_agg(
           jsonb_build_object(
               'id', m.id,
               'user_id', m.user_id,
               'run_id', m.run_id,
               'kind', m.kind,
               'content', m.content,
               'importance', m.importance,
               'is_active', m.is_active,
               'disabled_at', m.disabled_at,
               'last_accessed_at', m.last_accessed_at,
               'metadata', m.metadata,
               'created_at', m.created_at
           ) order by m.created_at, m.id
       ) as memories
from public.agent_memories as m
where m.user_id = auth.uid()
  and not public.is_admin_user()
group by m.user_id;

revoke all on public.agent_memories_gdpr_export from public, anon;
grant select on public.agent_memories_gdpr_export to authenticated, service_role;
