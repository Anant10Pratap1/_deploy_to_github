-- =====================================================================
-- Sanatan Drishti - Stage 6: admin settings and integrations kept permanently (23 Nov 2026)
--
-- Until now the admin panel's own settings lived only in the server's SQLite file:
--   * the agent's instructions (system prompt) and the WhatsApp number/message
--   * the model providers and "your own services" added under Integrations
--     (their credentials already encrypted by the server's vault before they leave it)
-- A free Render instance starts with an empty disk after every restart or deploy, so
-- all of that silently went back to the defaults. This table keeps it in Supabase.
--
--   sd_setting_put(key, value)   create or replace one setting
--   sd_setting_delete(key)       remove one (true if it existed)
--   sd_settings_all()            every setting as one JSON object {key: value}
--
-- Values are opaque text written by the server. An integration's credential arrives
-- here only as vault ciphertext; the passphrase that opens it is never in the database.
--
-- Safe to run more than once. Additive only.
-- =====================================================================

create table if not exists sd_app_settings (
  key        text        primary key check (char_length(key) between 1 and 200),
  value      text        not null check (char_length(value) <= 200000),
  updated_at timestamptz not null default now()
);

-- RLS on with no policies: the public "anon" key can read and write nothing here;
-- only the server's service key (which bypasses RLS) can.
alter table sd_app_settings enable row level security;


create or replace function sd_setting_put(p_key text, p_value text) returns jsonb
language plpgsql
as $$
begin
  if p_key is null or char_length(p_key) not between 1 and 200 or p_value is null then
    return jsonb_build_object('status', 'invalid');
  end if;
  insert into sd_app_settings (key, value, updated_at)
       values (p_key, p_value, now())
  on conflict (key) do update set value = excluded.value, updated_at = excluded.updated_at;
  return jsonb_build_object('status', 'ok');
end;
$$;


create or replace function sd_setting_delete(p_key text) returns jsonb
language plpgsql
as $$
declare
  v_found boolean;
begin
  delete from sd_app_settings where key = p_key;
  v_found := found;
  return jsonb_build_object('status', 'ok', 'deleted', v_found);
end;
$$;


create or replace function sd_settings_all() returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_object_agg(key, value), '{}'::jsonb) from sd_app_settings;
$$;


-- Only the server's key may call these (same rule as every other sd_ function).
do $$
declare
  fn text;
begin
  for fn in
    select format('%I.%I(%s)', n.nspname, p.proname, pg_get_function_identity_arguments(p.oid))
      from pg_proc p join pg_namespace n on n.oid = p.pronamespace
     where n.nspname = 'public'
       and p.proname in ('sd_setting_put', 'sd_setting_delete', 'sd_settings_all')
  loop
    execute format('revoke all on function %s from public', fn);
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format('revoke all on function %s from anon', fn);
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
      execute format('revoke all on function %s from authenticated', fn);
    end if;
    if exists (select 1 from pg_roles where rolname = 'service_role') then
      execute format('grant execute on function %s to service_role', fn);
    end if;
  end loop;
end;
$$;

notify pgrst, 'reload schema';
