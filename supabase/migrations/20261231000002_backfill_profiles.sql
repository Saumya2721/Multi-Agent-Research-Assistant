-- Backfill public.profiles for any auth.users accounts created before the
-- auth_profiles trigger migration (20261229000003_auth_profiles.sql).

do $$
declare
    r record;
    v_raw text;
    v_username text;
begin
    for r in
        select u.id, u.email, u.email_confirmed_at, u.raw_user_meta_data
        from auth.users u
        left join public.profiles p on p.id = u.id
        where p.id is null
    loop
        v_raw := coalesce(
            nullif(trim(r.raw_user_meta_data->>'username'), ''),
            split_part(coalesce(r.email, 'user'), '@', 1)
        );
        v_username := regexp_replace(v_raw, '[^a-zA-Z0-9_]', '_', 'g');
        if length(v_username) < 3 then
            v_username := 'user_' || substr(replace(r.id::text, '-', ''), 1, 6);
        end if;
        if length(v_username) > 24 then
            v_username := substr(v_username, 1, 24);
        end if;

        begin
            insert into public.profiles (id, username, email, email_verified)
            values (
                r.id,
                v_username,
                coalesce(r.email, ''),
                r.email_confirmed_at is not null
            )
            on conflict (id) do nothing;
        exception
            when unique_violation then
                v_username := substr(v_username, 1, 17) || '_' || substr(replace(r.id::text, '-', ''), 1, 6);
                insert into public.profiles (id, username, email, email_verified)
                values (
                    r.id,
                    v_username,
                    coalesce(r.email, ''),
                    r.email_confirmed_at is not null
                )
                on conflict (id) do nothing;
        end;
    end loop;
end;
$$;
