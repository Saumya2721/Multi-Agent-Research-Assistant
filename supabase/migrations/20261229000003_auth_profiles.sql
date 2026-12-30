-- Auth & User Profiles Migration
-- Creates public.profiles (app users table) synced automatically with auth.users,
-- enforcing unique case-insensitive usernames, email verification tracking, and RLS.

create table if not exists public.profiles (
    id uuid primary key references auth.users(id) on delete cascade,
    username text not null
        check (username ~ '^[a-zA-Z0-9_]{3,24}$'),
    email text not null,
    email_verified boolean not null default false,
    avatar_url text,
    role text not null default 'user'
        check (role in ('user', 'admin')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create unique index if not exists idx_profiles_username_lower
    on public.profiles (lower(username));

create index if not exists idx_profiles_email_lower
    on public.profiles (lower(email));

drop trigger if exists trg_profiles_updated_at on public.profiles;
create trigger trg_profiles_updated_at
    before update on public.profiles
    for each row execute function public.set_updated_at();

-- Keep public.profiles automatically synced on auth.users signup & verification
create or replace function public.handle_auth_user_sync()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
    v_raw_username text;
    v_username text;
begin
    v_raw_username := coalesce(
        nullif(trim(new.raw_user_meta_data->>'username'), ''),
        split_part(coalesce(new.email, 'user'), '@', 1)
    );
    -- Sanitize fallback username to valid chars and length 3..24
    v_username := regexp_replace(v_raw_username, '[^a-zA-Z0-9_]', '_', 'g');
    if length(v_username) < 3 then
        v_username := 'user_' || substr(replace(new.id::text, '-', ''), 1, 6);
    end if;
    if length(v_username) > 24 then
        v_username := substr(v_username, 1, 24);
    end if;

    insert into public.profiles (id, username, email, email_verified)
    values (
        new.id,
        v_username,
        coalesce(new.email, ''),
        new.email_confirmed_at is not null
    )
    on conflict (id) do update set
        email = excluded.email,
        email_verified = excluded.email_verified,
        updated_at = now();

    return new;
exception
    when unique_violation then
        -- Fallback suffix if auto-derived username collided (never block auth signup)
        v_username := substr(v_username, 1, 17) || '_' || substr(replace(new.id::text, '-', ''), 1, 6);
        insert into public.profiles (id, username, email, email_verified)
        values (
            new.id,
            v_username,
            coalesce(new.email, ''),
            new.email_confirmed_at is not null
        )
        on conflict (id) do update set
            email = excluded.email,
            email_verified = excluded.email_verified,
            updated_at = now();
        return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
    after insert on auth.users
    for each row execute function public.handle_auth_user_sync();

drop trigger if exists on_auth_user_updated on auth.users;
create trigger on_auth_user_updated
    after update of email, email_confirmed_at, raw_user_meta_data on auth.users
    for each row execute function public.handle_auth_user_sync();

-- ── Row Level Security (RLS) ─────────────────────────────────────────────────

alter table public.profiles enable row level security;

drop policy if exists "Users can view own profile" on public.profiles;
create policy "Users can view own profile"
    on public.profiles for select
    using (auth.uid() = id);

drop policy if exists "Users can update own profile" on public.profiles;
create policy "Users can update own profile"
    on public.profiles for update
    using (auth.uid() = id)
    with check (
        auth.uid() = id
        -- Prevent privilege escalation or verification spoofing from client JWT
        and role = (select p.role from public.profiles p where p.id = auth.uid())
        and email_verified = (select p.email_verified from public.profiles p where p.id = auth.uid())
    );
