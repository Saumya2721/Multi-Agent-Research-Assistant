-- Supabase pgvector RAG Store (replaces external Chroma Cloud dependency)
-- Stores 384-dim embeddings (matching @cf/baai/bge-small-en-v1.5 / BAAI/bge-small-en-v1.5)
-- scoped strictly by run_id / collection_name with CASCADE delete and RLS.

create extension if not exists vector;

create table if not exists public.rag_chunks (
    id uuid primary key default gen_random_uuid(),
    run_id uuid not null references public.research_runs(id) on delete cascade,
    user_id uuid references auth.users(id) on delete cascade,
    collection_name text not null,
    chunk_key text not null,
    paper_id text not null,
    title text not null,
    section text not null,
    chunk_index integer not null default 0,
    content text not null,
    embedding vector(384) not null,
    created_at timestamptz not null default now(),
    unique (collection_name, chunk_key)
);

create index if not exists idx_rag_chunks_collection
    on public.rag_chunks (collection_name);

create index if not exists idx_rag_chunks_run_id
    on public.rag_chunks (run_id);

create index if not exists idx_rag_chunks_user_id
    on public.rag_chunks (user_id);

create index if not exists idx_rag_chunks_embedding_hnsw
    on public.rag_chunks using hnsw (embedding vector_cosine_ops);

alter table public.rag_chunks enable row level security;

drop policy if exists "Users can view own rag chunks" on public.rag_chunks;
create policy "Users can view own rag chunks"
    on public.rag_chunks for select
    using (
        exists (
            select 1 from public.research_runs r
            where r.id = rag_chunks.run_id and r.user_id = auth.uid()
        )
    );

drop policy if exists "Users can delete own rag chunks" on public.rag_chunks;
create policy "Users can delete own rag chunks"
    on public.rag_chunks for delete
    using (
        exists (
            select 1 from public.research_runs r
            where r.id = rag_chunks.run_id and r.user_id = auth.uid()
        )
    );

create or replace function public.match_rag_chunks(
    p_collection_name text,
    p_query_embedding vector(384),
    p_match_count integer default 5
)
returns table (
    paper_id text,
    title text,
    section text,
    content text,
    similarity double precision
)
language sql
security definer
set search_path = public
as $$
    select
        c.paper_id,
        c.title,
        c.section,
        c.content,
        1 - (c.embedding <=> p_query_embedding) as similarity
    from public.rag_chunks c
    where c.collection_name = p_collection_name
    order by c.embedding <=> p_query_embedding
    limit greatest(1, least(coalesce(p_match_count, 5), 25));
$$;

revoke all on function public.match_rag_chunks(text, vector(384), integer)
    from public, anon, authenticated;
grant execute on function public.match_rag_chunks(text, vector(384), integer)
    to service_role;
