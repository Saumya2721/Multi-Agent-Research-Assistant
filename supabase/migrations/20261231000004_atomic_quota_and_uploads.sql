-- Audit #2 Remediation (Phase 1):
-- 1. Dedicated service_role-only table for transient uploaded PDF payloads
--    (keeps full PDF text out of research_runs.options and API responses).
-- 2. Atomic per-user hourly quota enforcement + optional upload payload insert
--    inside create_run_with_outbox_tx via transaction-scoped advisory lock.

-- ── 1. Transient Upload Payloads Table ───────────────────────────────────────

create table if not exists public.run_upload_payloads (
    run_id uuid primary key references public.research_runs(id) on delete cascade,
    paper jsonb not null,
    created_at timestamptz not null default now()
);

alter table public.run_upload_payloads enable row level security;
revoke all on public.run_upload_payloads from public, anon, authenticated;
grant all on public.run_upload_payloads to service_role;

-- ── 2. Upgrade create_run_with_outbox_tx (atomic quota + upload payload) ─────

drop function if exists public.create_run_with_outbox_tx(uuid, text, jsonb, text, uuid, integer);

create or replace function public.create_run_with_outbox_tx(
    p_user_id uuid,
    p_topic text,
    p_options jsonb default '{}'::jsonb,
    p_idempotency_key text default null,
    p_objective_id uuid default null,
    p_objective_version integer default null,
    p_max_runs_per_hour integer default null,
    p_upload_paper jsonb default null
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
    v_run_id uuid := gen_random_uuid();
    v_run public.research_runs%rowtype;
    v_recent_count integer := 0;
begin
    -- Serialize run creation per user so hourly quota + idempotency are race-free
    perform pg_advisory_xact_lock(hashtextextended(p_user_id::text, 0));

    if p_idempotency_key is not null and btrim(p_idempotency_key) <> '' then
        select * into v_run
        from public.research_runs
        where user_id = p_user_id
          and idempotency_key = p_idempotency_key
        limit 1;

        if found then
            return jsonb_build_object('run', to_jsonb(v_run), 'created', false, 'quota_exceeded', false);
        end if;
    end if;

    if p_max_runs_per_hour is not null and p_max_runs_per_hour > 0 then
        select count(*)::integer into v_recent_count
        from public.research_runs
        where user_id = p_user_id
          and created_at >= now() - interval '1 hour';

        if v_recent_count >= p_max_runs_per_hour then
            return jsonb_build_object('run', null, 'created', false, 'quota_exceeded', true);
        end if;
    end if;

    insert into public.research_runs (
        id,
        user_id,
        topic,
        options,
        idempotency_key,
        objective_id,
        objective_version,
        status,
        stage,
        rag_collection
    )
    values (
        v_run_id,
        p_user_id,
        p_topic,
        coalesce(p_options, '{}'::jsonb) - 'uploaded_paper',
        nullif(btrim(coalesce(p_idempotency_key, '')), ''),
        p_objective_id,
        p_objective_version,
        'queued',
        'queued',
        'run_' || v_run_id::text
    )
    on conflict (user_id, idempotency_key) where idempotency_key is not null do nothing
    returning * into v_run;

    if not found then
        select * into v_run
        from public.research_runs
        where user_id = p_user_id
          and idempotency_key = p_idempotency_key
        limit 1;
        return jsonb_build_object('run', to_jsonb(v_run), 'created', false, 'quota_exceeded', false);
    end if;

    if p_upload_paper is not null then
        insert into public.run_upload_payloads (run_id, paper)
        values (v_run.id, p_upload_paper);
    end if;

    insert into public.job_outbox (run_id, event_type, payload)
    values (v_run.id, 'run.queued', jsonb_build_object('run_id', v_run.id));

    return jsonb_build_object('run', to_jsonb(v_run), 'created', true, 'quota_exceeded', false);
end;
$$;

revoke all on function public.create_run_with_outbox_tx(uuid, text, jsonb, text, uuid, integer, integer, jsonb)
    from public, anon, authenticated;
grant execute on function public.create_run_with_outbox_tx(uuid, text, jsonb, text, uuid, integer, integer, jsonb)
    to service_role;
