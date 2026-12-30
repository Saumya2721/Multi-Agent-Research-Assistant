-- Smoke test verifying all migrations & critical atomic RPCs against disposable Postgres.
-- Intended for CI (pgvector/pgvector:pg16) after applying minimal Supabase auth stubs.

do $$
declare
    v_user_id uuid := '11111111-1111-4111-8111-111111111111';
    v_res jsonb;
    v_run_id uuid;
    v_res_idem jsonb;
    v_res_quota jsonb;
    v_attempt jsonb;
    v_attempt_id uuid;
    v_requeued jsonb;
    v_retried jsonb;
    v_saved boolean;
    v_upload_count integer;
begin
    insert into auth.users (id, email, email_confirmed_at, raw_user_meta_data)
    values (v_user_id, 'ci@example.com', now(), '{"username": "ci_tester"}'::jsonb)
    on conflict (id) do nothing;

    -- 1. Atomic run + outbox + upload payload creation
    v_res := public.create_run_with_outbox_tx(
        v_user_id,
        'Atomic RPC Test',
        '{"max_papers": 2, "uploaded_paper": {"should_strip": true}}'::jsonb,
        'idem-ci-1',
        null,
        null,
        1,
        '{"paper_id": "upload:ci", "title": "CI PDF"}'::jsonb
    );
    if (v_res->>'created')::boolean is not true then
        raise exception 'Expected created=true, got %', v_res;
    end if;
    if (v_res->'run'->'options') ? 'uploaded_paper' then
        raise exception 'uploaded_paper leaked into research_runs.options';
    end if;
    v_run_id := (v_res->'run'->>'id')::uuid;

    select count(*) into v_upload_count from public.run_upload_payloads where run_id = v_run_id;
    if v_upload_count <> 1 then
        raise exception 'Expected 1 run_upload_payloads row, got %', v_upload_count;
    end if;

    -- 2. Idempotent retry succeeds even at quota=1
    v_res_idem := public.create_run_with_outbox_tx(
        v_user_id, 'Atomic RPC Test', '{}'::jsonb, 'idem-ci-1', null, null, 1, null
    );
    if (v_res_idem->>'created')::boolean is not false
       or (v_res_idem->>'quota_exceeded')::boolean is not false
       or (v_res_idem->'run'->>'id')::uuid <> v_run_id then
        raise exception 'Idempotency at quota failed: %', v_res_idem;
    end if;

    -- 3. Distinct run blocked atomically at quota=1
    v_res_quota := public.create_run_with_outbox_tx(
        v_user_id, 'Second Blocked', '{}'::jsonb, 'idem-ci-2', null, null, 1, null
    );
    if (v_res_quota->>'quota_exceeded')::boolean is not true then
        raise exception 'Expected quota_exceeded=true, got %', v_res_quota;
    end if;

    -- 4. Atomic claim attempt & double-claim rejection
    v_attempt := public.claim_attempt_tx(v_run_id, 'ci-worker-1', 300);
    if v_attempt is null then
        raise exception 'Expected attempt claim to succeed';
    end if;
    v_attempt_id := (v_attempt->>'id')::uuid;

    if public.claim_attempt_tx(v_run_id, 'ci-worker-2', 300) is not null then
        raise exception 'Expected concurrent claim with active lease to return null';
    end if;

    -- 5. Stalled lease reclamation
    update public.run_attempts set lease_expires_at = now() - interval '5 minutes' where id = v_attempt_id;
    v_requeued := public.reclaim_stalled_attempts_tx(3);
    if jsonb_array_length(v_requeued) <> 1 then
        raise exception 'Expected 1 requeued run, got %', v_requeued;
    end if;

    -- 6. Retry rejects non-failed run, accepts failed run
    if public.retry_run_tx(v_run_id, v_user_id, 3) is not null then
        raise exception 'Expected retry_run_tx to reject queued run';
    end if;
    update public.research_runs set status = 'failed' where id = v_run_id;
    v_retried := public.retry_run_tx(v_run_id, v_user_id, 3);
    if v_retried is null or (v_retried->>'status') <> 'queued' then
        raise exception 'Expected retry_run_tx to requeue failed run, got %', v_retried;
    end if;

    -- 7. Attempt-fenced atomic save_run_results_tx
    v_attempt := public.claim_attempt_tx(v_run_id, 'ci-worker-2', 300);
    v_attempt_id := (v_attempt->>'id')::uuid;
    v_saved := public.save_run_results_tx(
        v_run_id, v_attempt_id, '[]'::jsonb, 'syn', '{}'::jsonb, '# ok', '[]'::jsonb,
        'skipped', 'run_ci', 0, 'test', 'ci', '{}'::jsonb, '{}'::jsonb, 'v2.0', '{}'::jsonb, '{}'::jsonb
    );
    if v_saved is not true then
        raise exception 'Expected save_run_results_tx to return true';
    end if;
end $$;
