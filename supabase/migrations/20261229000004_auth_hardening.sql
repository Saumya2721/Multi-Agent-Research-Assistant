-- Module A1: Auth Hardening Migration
-- Adds suspended_at enforcement column and defense-in-depth column-level SQL grants
-- on public.profiles (mirroring Mindmap-Generator's hardened profile contract).

alter table public.profiles
    add column if not exists suspended_at timestamptz;

revoke all on public.profiles from anon, authenticated;
grant select on public.profiles to authenticated;
grant update (username, avatar_url) on public.profiles to authenticated;
grant all on public.profiles to service_role;
