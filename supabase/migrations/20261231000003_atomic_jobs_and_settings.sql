-- Audit Remediation Phase 1:
-- Atomic transactional outbox & attempt-lease RPCs plus persistent admin app_settings.
-- All RPCs are security definer with search_path=public and service_role-only EXECUTE.

-- ── 1. Persistent Admin Settings (replaces process-local app.state dict) ─────

create table if not exists public.app_settings (
    id integer primary key check (id = 1),
    default_max_papers integer not null default 4 check (default_max_papers >= 1 and default_max_papers <= 15),
    max_papers_limit integer not null default 4 check (max_papers_limit >= 1 and max_papers_limit <= 15),
    updated_at timestamptz not null default now(),
    constraint app_settings_default_le_limit check (default_max_papers <= max_papers_limit)
);

insert into public.app_settings (id, default_max_papers, max_papers_limit)
values (1, 4, 4)
on conflict (id) do nothing;

drop trigger if exists trg_app_settings_updated_at on public.app_settings;
create trigger trg_app_settings_updated_at
    before update on public.app_settings
    for each row execute function public.set_updated_at();

alter table public.app_settings enable row level security;
revoke all on public.app_settings from public, anon, authenticated;
grant all on public.app_settings to service_role;

-- ── 2. Atomic Run Creation + Outbox Event (idempotency-race-safe) ────────────

create or replace function public.create_run_with_outbox_tx(
    p_user_id uuid,
    p_topic text,
    p_options jsonb default '{}'::jsonb,
    p_idempotency_key text default null,
    p_objective_id uuid default null,
    p_objective_version integer default null
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
    v_run_id uuid := gen_random_uuid();
    v_run public.research_runs%rowtype;
begin
    if p_idempotency_key is not null and btrim(p_idempotency_key) <> '' then
        select * into v_run
        from public.research_runs
        where user_id = p_user_id
          and idempotency_key = p_idempotency_key
        limit 1;

        if found then
            return jsonb_build_object('run', to_jsonb(v_run), 'created', false);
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
        coalesce(p_options, '{}'::jsonb),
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
        return jsonb_build_object('run', to_jsonb(v_run), 'created', false);
    end if;

    insert into public.job_outbox (run_id, event_type, payload)
    values (v_run.id, 'run.queued', jsonb_build_object('run_id', v_run.id));

    return jsonb_build_object('run', to_jsonb(v_run), 'created', true);
end;
$$;

revoke all on function public.create_run_with_outbox_tx(uuid, text, jsonb, text, uuid, integer)
    from public, anon, authenticated;
grant execute on function public.create_run_with_outbox_tx(uuid, text, jsonb, text, uuid, integer)
    to service_role;

-- ── 3. Atomic Retry Run + Outbox Event (status-guarded) ──────────────────────

create or replace function public.retry_run_tx(
    p_run_id uuid,
    p_user_id uuid,
    p_max_attempts integer default 3
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
    v_run public.research_runs%rowtype;
begin
    select * into v_run
    from public.research_runs
    where id = p_run_id and user_id = p_user_id
    for update;

    if not found then
        return null;
    end if;
    if v_run.status <> 'failed' then
        return null;
    end if;
    if coalesce(v_run.attempt_count, 0) >= greatest(1, coalesce(p_max_attempts, 3)) then
        return null;
    end if;

    update public.research_runs
    set status = 'queued',
        stage = 'queued',
        active_attempt_id = null,
        error_message = null,
        updated_at = now()
    where id = p_run_id and user_id = p_user_id
    returning * into v_run;

    insert into public.job_outbox (run_id, event_type, payload)
    values (v_run.id, 'run.queued', jsonb_build_object('run_id', v_run.id));

    return to_jsonb(v_run);
end;
$$;

revoke all on function public.retry_run_tx(uuid, uuid, integer)
    from public, anon, authenticated;
grant execute on function public.retry_run_tx(uuid, uuid, integer)
    to service_role;

-- ── 4. Atomic Worker Attempt Claim (prevents double-claim race) ──────────────

create or replace function public.claim_attempt_tx(
    p_run_id uuid,
    p_worker_id text,
    p_lease_seconds integer default 300
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
    v_now timestamptz := now();
    v_run public.research_runs%rowtype;
    v_active public.run_attempts%rowtype;
    v_attempt public.run_attempts%rowtype;
    v_attempt_num integer;
    v_lease_exp timestamptz := v_now + make_interval(secs => greatest(30, coalesce(p_lease_seconds, 300)));
begin
    select * into v_run
    from public.research_runs
    where id = p_run_id
    for update;

    if not found or v_run.status = 'succeeded' then
        return null;
    end if;

    if v_run.status = 'running' and v_run.active_attempt_id is not null then
        select * into v_active
        from public.run_attempts
        where id = v_run.active_attempt_id;

        if found and v_active.status = 'running' and v_active.lease_expires_at > v_now then
            return null;
        end if;

        update public.run_attempts
        set status = 'stalled',
            error_message = coalesce(error_message, 'Worker lease expired.'),
            finished_at = v_now
        where id = v_run.active_attempt_id and status = 'running';
    end if;

    v_attempt_num := coalesce(v_run.attempt_count, 0) + 1;

    insert into public.run_attempts (
        id,
        run_id,
        attempt_number,
        worker_id,
        status,
        lease_expires_at,
        heartbeat_at,
        started_at
    )
    values (
        gen_random_uuid(),
        p_run_id,
        v_attempt_num,
        p_worker_id,
        'running',
        v_lease_exp,
        v_now,
        v_now
    )
    returning * into v_attempt;

    update public.research_runs
    set status = 'running',
        stage = 'starting',
        attempt_count = v_attempt_num,
        active_attempt_id = v_attempt.id,
        updated_at = v_now
    where id = p_run_id;

    return to_jsonb(v_attempt);
end;
$$;

revoke all on function public.claim_attempt_tx(uuid, text, integer)
    from public, anon, authenticated;
grant execute on function public.claim_attempt_tx(uuid, text, integer)
    to service_role;

-- ── 5. Atomic Stalled-Lease Reclamation + Outbox Requeue ─────────────────────

create or replace function public.reclaim_stalled_attempts_tx(
    p_max_attempts integer default 3
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
    v_now timestamptz := now();
    v_row record;
    v_run public.research_runs%rowtype;
    v_requeued uuid[] := array[]::uuid[];
begin
    for v_row in
        select a.id as attempt_id, a.run_id
        from public.run_attempts a
        where a.status = 'running' and a.lease_expires_at < v_now
        for update skip locked
    loop
        update public.run_attempts
        set status = 'stalled',
            error_message = 'Worker lease expired.',
            finished_at = v_now
        where id = v_row.attempt_id and status = 'running';

        select * into v_run
        from public.research_runs
        where id = v_row.run_id
        for update;

        if not found or v_run.active_attempt_id is distinct from v_row.attempt_id then
            continue;
        end if;

        if coalesce(v_run.attempt_count, 0) < greatest(1, coalesce(p_max_attempts, 3)) then
            update public.research_runs
            set status = 'queued',
                stage = 'queued',
                active_attempt_id = null,
                error_message = 'Previous worker lease expired; requeued.',
                updated_at = v_now
            where id = v_row.run_id and active_attempt_id = v_row.attempt_id;

            insert into public.job_outbox (run_id, event_type, payload)
            values (v_row.run_id, 'run.queued', jsonb_build_object('run_id', v_row.run_id));

            v_requeued := array_append(v_requeued, v_row.run_id);
        else
            update public.research_runs
            set status = 'failed',
                stage = 'failed',
                error_message = 'Worker lease expired and max retry attempts exhausted.',
                updated_at = v_now
            where id = v_row.run_id and active_attempt_id = v_row.attempt_id;
        end if;
    end loop;

    return to_jsonb(v_requeued);
end;
$$;

revoke all on function public.reclaim_stalled_attempts_tx(integer)
    from public, anon, authenticated;
grant execute on function public.reclaim_stalled_attempts_tx(integer)
    to service_role;
