-- Sprint 1 (Module 1C) Additive Migration:
-- Source coverage, exact evidence spans, claim verification, structured synthesis,
-- branch statuses, telemetry, and atomic save_run_results_tx RPC.

-- ── 1. Extend research_runs ──────────────────────────────────────────────────

alter table public.research_runs
    add column if not exists branch_statuses jsonb not null default '{}'::jsonb,
    add column if not exists workflow_version text not null default 'v1',
    add column if not exists telemetry jsonb not null default '{}'::jsonb,
    add column if not exists rag_skip_reason text;

-- ── 2. Extend run_sources ────────────────────────────────────────────────────

alter table public.run_sources
    add column if not exists source_coverage jsonb not null default '{}'::jsonb,
    add column if not exists evidence_spans jsonb not null default '[]'::jsonb,
    add column if not exists claims jsonb not null default '[]'::jsonb;

-- ── 3. Extend run_reports ────────────────────────────────────────────────────

alter table public.run_reports
    add column if not exists structured_synthesis jsonb not null default '{}'::jsonb,
    add column if not exists branch_statuses jsonb not null default '{}'::jsonb,
    add column if not exists claim_verification_summary jsonb not null default '{}'::jsonb,
    add column if not exists search_scope jsonb not null default '{}'::jsonb;

-- ── 4. Atomic save_run_results_tx RPC (attempt-fenced) ───────────────────────

create or replace function public.save_run_results_tx(
    p_run_id uuid,
    p_attempt_id uuid,
    p_sources jsonb,
    p_synthesis text,
    p_structured_synthesis jsonb,
    p_formatted_markdown text,
    p_errors jsonb,
    p_rag_status text,
    p_rag_collection text,
    p_rag_chunk_count integer,
    p_embedding_model text,
    p_rag_skip_reason text default null,
    p_branch_statuses jsonb default '{}'::jsonb,
    p_claim_verification_summary jsonb default '{}'::jsonb,
    p_workflow_version text default 'v2.0',
    p_telemetry jsonb default '{}'::jsonb,
    p_search_scope jsonb default '{}'::jsonb
)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
declare
    v_now timestamptz := now();
    v_active_attempt uuid;
    v_row jsonb;
begin
    select active_attempt_id into v_active_attempt
    from public.research_runs
    where id = p_run_id
    for update;

    if v_active_attempt is distinct from p_attempt_id then
        return false;
    end if;

    if p_sources is not null and jsonb_typeof(p_sources) = 'array' then
        for v_row in select * from jsonb_array_elements(p_sources)
        loop
            insert into public.run_sources (
                run_id,
                paper_id,
                title,
                authors,
                year,
                venue,
                url,
                pdf_url,
                doi,
                source,
                citation_count,
                relevance_score,
                abstract_only,
                source_coverage,
                summary,
                quotes,
                evidence_spans,
                claims,
                citation_string
            )
            values (
                p_run_id,
                coalesce(v_row->>'paper_id', ''),
                coalesce(v_row->>'title', 'Untitled'),
                coalesce(v_row->'authors', '[]'::jsonb),
                nullif(v_row->>'year', '')::integer,
                v_row->>'venue',
                v_row->>'url',
                v_row->>'pdf_url',
                v_row->>'doi',
                coalesce(v_row->>'source', ''),
                coalesce(nullif(v_row->>'citation_count', '')::integer, 0),
                nullif(v_row->>'relevance_score', '')::double precision,
                coalesce((v_row->>'abstract_only')::boolean, true),
                coalesce(v_row->'source_coverage', '{}'::jsonb),
                v_row->'summary',
                coalesce(v_row->'quotes', '[]'::jsonb),
                coalesce(v_row->'evidence_spans', '[]'::jsonb),
                coalesce(v_row->'claims', '[]'::jsonb),
                v_row->>'citation_string'
            )
            on conflict (run_id, paper_id) do update set
                title = excluded.title,
                authors = excluded.authors,
                year = excluded.year,
                venue = excluded.venue,
                url = excluded.url,
                pdf_url = excluded.pdf_url,
                doi = excluded.doi,
                source = excluded.source,
                citation_count = excluded.citation_count,
                relevance_score = excluded.relevance_score,
                abstract_only = excluded.abstract_only,
                source_coverage = excluded.source_coverage,
                summary = excluded.summary,
                quotes = excluded.quotes,
                evidence_spans = excluded.evidence_spans,
                claims = excluded.claims,
                citation_string = excluded.citation_string;
        end loop;
    end if;

    insert into public.run_reports (
        run_id,
        synthesis,
        structured_synthesis,
        formatted_markdown,
        errors,
        branch_statuses,
        claim_verification_summary,
        search_scope
    )
    values (
        p_run_id,
        coalesce(p_synthesis, ''),
        coalesce(p_structured_synthesis, '{}'::jsonb),
        coalesce(p_formatted_markdown, ''),
        coalesce(p_errors, '[]'::jsonb),
        coalesce(p_branch_statuses, '{}'::jsonb),
        coalesce(p_claim_verification_summary, '{}'::jsonb),
        coalesce(p_search_scope, '{}'::jsonb)
    )
    on conflict (run_id) do update set
        synthesis = excluded.synthesis,
        structured_synthesis = excluded.structured_synthesis,
        formatted_markdown = excluded.formatted_markdown,
        errors = excluded.errors,
        branch_statuses = excluded.branch_statuses,
        claim_verification_summary = excluded.claim_verification_summary,
        search_scope = excluded.search_scope,
        updated_at = v_now;

    update public.research_runs set
        status = 'succeeded',
        stage = 'complete',
        rag_status = p_rag_status,
        rag_collection = p_rag_collection,
        rag_chunk_count = coalesce(p_rag_chunk_count, 0),
        embedding_model = p_embedding_model,
        rag_skip_reason = p_rag_skip_reason,
        branch_statuses = coalesce(p_branch_statuses, '{}'::jsonb),
        workflow_version = coalesce(p_workflow_version, 'v2.0'),
        telemetry = coalesce(p_telemetry, '{}'::jsonb),
        completed_at = v_now,
        updated_at = v_now
    where id = p_run_id and active_attempt_id = p_attempt_id;

    update public.run_attempts set
        status = 'succeeded',
        finished_at = v_now
    where id = p_attempt_id;

    return true;
end;
$$;

revoke all on function public.save_run_results_tx(
    uuid, uuid, jsonb, text, jsonb, text, jsonb, text, text, integer, text, text, jsonb, jsonb, text, jsonb, jsonb
) from public, anon, authenticated;
grant execute on function public.save_run_results_tx(
    uuid, uuid, jsonb, text, jsonb, text, jsonb, text, text, integer, text, text, jsonb, jsonb, text, jsonb, jsonb
) to service_role;
