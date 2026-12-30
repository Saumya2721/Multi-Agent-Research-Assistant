-- Module V2 (MC3): Manim Code & Video Explainer Artifacts
-- Stores curated chunk storyboards, AST-validated Manim CE Python scripts,
-- and optional rendered video references (MP4 bytes live in private Storage, never Postgres).

create table if not exists public.run_explainers (
    id uuid primary key default gen_random_uuid(),
    run_id uuid not null references public.research_runs(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    paper_id text,
    expertise_level text not null default 'intermediate'
        check (expertise_level in ('beginner', 'intermediate', 'advanced')),
    use_latex boolean not null default false,
    title text not null,
    storyboard jsonb not null default '{}'::jsonb,
    manim_code text not null default '',
    scene_class text not null default 'PaperExplainer',
    validation_status text not null default 'invalid'
        check (validation_status in ('valid', 'invalid')),
    validation_errors jsonb not null default '[]'::jsonb,
    validation_warnings jsonb not null default '[]'::jsonb,
    pipeline_methods jsonb not null default '{}'::jsonb,
    render_status text not null default 'not_requested'
        check (render_status in ('not_requested', 'queued', 'rendering', 'ready', 'failed', 'unavailable')),
    render_error text,
    video_storage_path text,
    duration_seconds integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_run_explainers_run_user
    on public.run_explainers (run_id, user_id, created_at desc);

drop trigger if exists trg_run_explainers_updated_at on public.run_explainers;
create trigger trg_run_explainers_updated_at
    before update on public.run_explainers
    for each row execute function public.set_updated_at();

alter table public.run_explainers enable row level security;

drop policy if exists "Users can view own explainers" on public.run_explainers;
create policy "Users can view own explainers"
    on public.run_explainers for select
    using (auth.uid() = user_id);

drop policy if exists "Users can create own explainers" on public.run_explainers;
create policy "Users can create own explainers"
    on public.run_explainers for insert
    with check (
        auth.uid() = user_id
        and exists (
            select 1 from public.research_runs r
            where r.id = run_explainers.run_id and r.user_id = auth.uid()
        )
    );

drop policy if exists "Users can update own explainers" on public.run_explainers;
create policy "Users can update own explainers"
    on public.run_explainers for update
    using (auth.uid() = user_id)
    with check (auth.uid() = user_id);

drop policy if exists "Users can delete own explainers" on public.run_explainers;
create policy "Users can delete own explainers"
    on public.run_explainers for delete
    using (auth.uid() = user_id);
