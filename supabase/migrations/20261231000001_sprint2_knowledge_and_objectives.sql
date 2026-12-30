-- Sprint 2: Canonical Papers, Reusable Findings, Persistent Research Objectives,
-- Change Detection Updates Feed, and Durable Scheduler Lease (RLS enforced).

create extension if not exists vector;

-- ── 1. Canonical Papers & Provider Sources (2A) ──────────────────────────────

create table if not exists public.papers (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    canonical_key text not null,
    doi text,
    arxiv_id text,
    normalized_title text not null,
    title text not null,
    authors jsonb not null default '[]'::jsonb,
    year integer,
    venue text,
    url text,
    pdf_url text,
    citation_count integer not null default 0,
    resolution_status text not null default 'resolved'
        check (resolution_status in ('resolved', 'needs_review')),
    metadata jsonb not null default '{}'::jsonb,
    first_seen_at timestamptz not null default now(),
    last_seen_at timestamptz not null default now(),
    unique (user_id, canonical_key)
);

create index if not exists idx_papers_user_doi
    on public.papers (user_id, doi) where doi is not null;

create index if not exists idx_papers_user_arxiv
    on public.papers (user_id, arxiv_id) where arxiv_id is not null;

create index if not exists idx_papers_user_norm_title
    on public.papers (user_id, normalized_title);

alter table public.papers enable row level security;

drop policy if exists "Users can view own papers" on public.papers;
create policy "Users can view own papers"
    on public.papers for select using (auth.uid() = user_id);

drop policy if exists "Users can delete own papers" on public.papers;
create policy "Users can delete own papers"
    on public.papers for delete using (auth.uid() = user_id);

create table if not exists public.paper_sources (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    paper_id uuid not null references public.papers(id) on delete cascade,
    provider text not null,
    provider_paper_id text not null,
    url text,
    pdf_url text,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    unique (user_id, provider, provider_paper_id)
);

create index if not exists idx_paper_sources_paper_id
    on public.paper_sources (paper_id);

alter table public.paper_sources enable row level security;

drop policy if exists "Users can view own paper sources" on public.paper_sources;
create policy "Users can view own paper sources"
    on public.paper_sources for select using (auth.uid() = user_id);

-- ── 2. Persistent Research Objectives & Immutable Versions (2B) ──────────────

create table if not exists public.research_objectives (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    title text not null,
    question text not null,
    scope jsonb not null default '{}'::jsonb,
    cadence text not null default 'weekly'
        check (cadence in ('daily', 'weekly', 'biweekly', 'monthly', 'manual')),
    notification_policy jsonb not null default '{"on_new_paper": true, "on_contradiction": true, "min_relevance": 0.5}'::jsonb,
    status text not null default 'active'
        check (status in ('active', 'paused', 'archived')),
    version integer not null default 1,
    consecutive_failures integer not null default 0,
    max_papers integer not null default 8,
    model text,
    next_run_at timestamptz,
    last_run_id uuid references public.research_runs(id) on delete set null,
    last_successful_run_at timestamptz,
    last_error text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_objectives_due
    on public.research_objectives (status, next_run_at)
    where status = 'active' and next_run_at is not null;

create index if not exists idx_objectives_user
    on public.research_objectives (user_id, status, updated_at desc);

drop trigger if exists trg_research_objectives_updated_at on public.research_objectives;
create trigger trg_research_objectives_updated_at
    before update on public.research_objectives
    for each row execute function public.set_updated_at();

alter table public.research_objectives enable row level security;

drop policy if exists "Users can manage own objectives" on public.research_objectives;
create policy "Users can manage own objectives"
    on public.research_objectives for all
    using (auth.uid() = user_id)
    with check (auth.uid() = user_id);

create table if not exists public.research_objective_versions (
    id uuid primary key default gen_random_uuid(),
    objective_id uuid not null references public.research_objectives(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    version integer not null,
    snapshot jsonb not null,
    created_at timestamptz not null default now(),
    unique (objective_id, version)
);

alter table public.research_objective_versions enable row level security;

drop policy if exists "Users can view own objective versions" on public.research_objective_versions;
create policy "Users can view own objective versions"
    on public.research_objective_versions for select using (auth.uid() = user_id);

-- Link research_runs optionally to an objective + version snapshot
alter table public.research_runs
    add column if not exists objective_id uuid references public.research_objectives(id) on delete set null,
    add column if not exists objective_version integer;

create index if not exists idx_research_runs_objective
    on public.research_runs (objective_id, created_at desc)
    where objective_id is not null;

create table if not exists public.objective_papers (
    id uuid primary key default gen_random_uuid(),
    objective_id uuid not null references public.research_objectives(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    paper_id uuid not null references public.papers(id) on delete cascade,
    first_seen_run_id uuid references public.research_runs(id) on delete set null,
    last_seen_run_id uuid references public.research_runs(id) on delete set null,
    status text not null default 'new'
        check (status in ('new', 'seen', 'updated')),
    first_seen_at timestamptz not null default now(),
    last_seen_at timestamptz not null default now(),
    unique (objective_id, paper_id)
);

alter table public.objective_papers enable row level security;

drop policy if exists "Users can view own objective papers" on public.objective_papers;
create policy "Users can view own objective papers"
    on public.objective_papers for select using (auth.uid() = user_id);

-- ── 3. Reusable Findings & Version History (2A) ──────────────────────────────

create table if not exists public.findings (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    objective_id uuid references public.research_objectives(id) on delete set null,
    paper_id uuid references public.papers(id) on delete set null,
    run_id uuid references public.research_runs(id) on delete set null,
    finding_key text not null,
    statement text not null,
    status text not null default 'active'
        check (status in ('active', 'updated', 'challenged', 'superseded', 'revoked')),
    confidence double precision not null default 0.7
        check (confidence >= 0.0 and confidence <= 1.0),
    verification_status text not null default 'needs_review',
    scope text not null default 'abstract_only',
    current_version integer not null default 1,
    evidence jsonb not null default '[]'::jsonb,
    provenance jsonb not null default '{}'::jsonb,
    first_observed_at timestamptz not null default now(),
    last_observed_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (user_id, finding_key)
);

create index if not exists idx_findings_user_status
    on public.findings (user_id, status, last_observed_at desc);

create index if not exists idx_findings_objective
    on public.findings (objective_id, status) where objective_id is not null;

drop trigger if exists trg_findings_updated_at on public.findings;
create trigger trg_findings_updated_at
    before update on public.findings
    for each row execute function public.set_updated_at();

alter table public.findings enable row level security;

drop policy if exists "Users can manage own findings" on public.findings;
create policy "Users can manage own findings"
    on public.findings for all
    using (auth.uid() = user_id)
    with check (auth.uid() = user_id);

create table if not exists public.finding_versions (
    id uuid primary key default gen_random_uuid(),
    finding_id uuid not null references public.findings(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    version integer not null,
    run_id uuid references public.research_runs(id) on delete set null,
    statement text not null,
    status text not null,
    confidence double precision not null,
    verification_status text not null,
    change_reason text,
    evidence jsonb not null default '[]'::jsonb,
    created_at timestamptz not null default now(),
    unique (finding_id, version)
);

alter table public.finding_versions enable row level security;

drop policy if exists "Users can view own finding versions" on public.finding_versions;
create policy "Users can view own finding versions"
    on public.finding_versions for select using (auth.uid() = user_id);

-- User-scoped semantic finding embeddings (pgvector 384-dim)
create table if not exists public.finding_embeddings (
    finding_id uuid primary key references public.findings(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    content text not null,
    embedding vector(384) not null,
    updated_at timestamptz not null default now()
);

create index if not exists idx_finding_embeddings_user
    on public.finding_embeddings (user_id);

create index if not exists idx_finding_embeddings_hnsw
    on public.finding_embeddings using hnsw (embedding vector_cosine_ops);

alter table public.finding_embeddings enable row level security;

drop policy if exists "Users can view own finding embeddings" on public.finding_embeddings;
create policy "Users can view own finding embeddings"
    on public.finding_embeddings for select using (auth.uid() = user_id);

create or replace function public.match_user_findings(
    p_user_id uuid,
    p_query_embedding vector(384),
    p_match_count integer default 10
)
returns table (
    finding_id uuid,
    similarity double precision
)
language sql
security definer
set search_path = public
as $$
    select
        fe.finding_id,
        1 - (fe.embedding <=> p_query_embedding) as similarity
    from public.finding_embeddings fe
    join public.findings f on f.id = fe.finding_id
    where fe.user_id = p_user_id
      and f.user_id = p_user_id
      and f.status <> 'revoked'
    order by fe.embedding <=> p_query_embedding
    limit greatest(1, least(coalesce(p_match_count, 10), 50));
$$;

revoke all on function public.match_user_findings(uuid, vector(384), integer)
    from public, anon, authenticated;
grant execute on function public.match_user_findings(uuid, vector(384), integer)
    to service_role;

-- ── 4. Change Detection Updates Feed (2C) ────────────────────────────────────

create table if not exists public.research_updates (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    objective_id uuid not null references public.research_objectives(id) on delete cascade,
    run_id uuid references public.research_runs(id) on delete set null,
    idempotency_key text not null,
    summary text not null,
    material_change boolean not null default false,
    new_papers jsonb not null default '[]'::jsonb,
    new_claims jsonb not null default '[]'::jsonb,
    revised_findings jsonb not null default '[]'::jsonb,
    disagreements jsonb not null default '[]'::jsonb,
    should_notify boolean not null default false,
    notification_channels jsonb not null default '[]'::jsonb,
    notification_sent_at timestamptz,
    read_at timestamptz,
    created_at timestamptz not null default now(),
    unique (user_id, idempotency_key)
);

create index if not exists idx_research_updates_user_created
    on public.research_updates (user_id, created_at desc);

create index if not exists idx_research_updates_unread
    on public.research_updates (user_id, read_at)
    where read_at is null and should_notify = true;

alter table public.research_updates enable row level security;

drop policy if exists "Users can view own updates" on public.research_updates;
create policy "Users can view own updates"
    on public.research_updates for select using (auth.uid() = user_id);

drop policy if exists "Users can mark own updates read" on public.research_updates;
create policy "Users can mark own updates read"
    on public.research_updates for update
    using (auth.uid() = user_id)
    with check (auth.uid() = user_id);

-- ── 5. Durable Scheduler Lease (2B — prevents double-scheduling) ─────────────

create table if not exists public.scheduler_leases (
    lease_name text primary key,
    holder_id text not null,
    expires_at timestamptz not null,
    updated_at timestamptz not null default now()
);

alter table public.scheduler_leases enable row level security;
revoke all on public.scheduler_leases from anon, authenticated;
grant all on public.scheduler_leases to service_role;

create or replace function public.acquire_scheduler_lease(
    p_lease_name text,
    p_holder_id text,
    p_lease_seconds integer default 60
)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
declare
    v_now timestamptz := now();
    v_expires timestamptz := v_now + make_interval(secs => greatest(10, coalesce(p_lease_seconds, 60)));
    v_acquired boolean := false;
begin
    insert into public.scheduler_leases (lease_name, holder_id, expires_at, updated_at)
    values (p_lease_name, p_holder_id, v_expires, v_now)
    on conflict (lease_name) do update
        set holder_id = excluded.holder_id,
            expires_at = excluded.expires_at,
            updated_at = v_now
        where scheduler_leases.expires_at < v_now
           or scheduler_leases.holder_id = excluded.holder_id
    returning true into v_acquired;

    return coalesce(v_acquired, false);
end;
$$;

revoke all on function public.acquire_scheduler_lease(text, text, integer)
    from public, anon, authenticated;
grant execute on function public.acquire_scheduler_lease(text, text, integer)
    to service_role;
