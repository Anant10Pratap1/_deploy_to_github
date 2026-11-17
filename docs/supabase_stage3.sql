-- Sanatan Drishti - Stage 3, Loop 3: accounts and email sign-in.
--
-- Run ONCE in the Supabase SQL editor (after docs/supabase_setup.sql). It only
-- ADDS tables and functions; it never drops, truncates or rewrites anything, so
-- it is safe to run again (every statement is "if not exists" / "or replace").
--
-- Design:
--   * Nothing here is readable with the public (anon) key: row level security is
--     on and no policy exists, so only the server's service key can touch the
--     tables. The functions are executable by the service role only.
--   * All sensitive steps (issuing a code, checking a code, creating the
--     account, starting a session) are single database functions, so they are
--     atomic: two requests at the same moment cannot both pass a limit.
--   * A one-time code is stored only as an HMAC hash. A session token is stored
--     only as an HMAC hash. Neither can be recovered from this database.

create table if not exists sd_users (
  id            bigint generated always as identity primary key,
  created_at    timestamptz not null default now(),
  status        text        not null default 'active'
                check (status in ('active', 'suspended')),
  display_name  text
);

-- One verified identity (an e-mail address, later a mobile number) = one account.
create table if not exists sd_identities (
  id           bigint generated always as identity primary key,
  user_id      bigint      not null references sd_users (id),
  kind         text        not null check (kind in ('email', 'phone')),
  value        text        not null,
  verified_at  timestamptz not null default now(),
  unique (kind, value)
);
create index if not exists sd_identities_user_idx on sd_identities (user_id);

create table if not exists sd_otp_challenges (
  id          bigint generated always as identity primary key,
  kind        text        not null check (kind in ('email', 'phone')),
  identity    text        not null,
  code_hash   text        not null,
  created_at  timestamptz not null default now(),
  expires_at  timestamptz not null,
  attempts    int         not null default 0,
  consumed    boolean     not null default false,
  ip_hash     text
);
create index if not exists sd_otp_identity_idx
  on sd_otp_challenges (kind, identity, id desc);

create table if not exists sd_sessions (
  id            bigint generated always as identity primary key,
  token_hash    text        not null unique,
  user_id       bigint      not null references sd_users (id),
  created_at    timestamptz not null default now(),
  expires_at    timestamptz not null,
  last_seen_at  timestamptz not null default now(),
  revoked       boolean     not null default false
);
create index if not exists sd_sessions_user_idx on sd_sessions (user_id);

alter table sd_users          enable row level security;
alter table sd_identities     enable row level security;
alter table sd_otp_challenges enable row level security;
alter table sd_sessions       enable row level security;


-- ---------------------------------------------------------------------
-- Issue a code. Returns {"status": "sent"|"cooldown"|"limited", "id": n}.
--   cooldown: a code was issued less than p_resend_seconds ago
--   limited : p_max_per_hour codes were already issued in the last hour
-- Older unused codes for the same identity stop working when a new one is issued.
-- ---------------------------------------------------------------------
create or replace function sd_otp_issue(
  p_kind text, p_identity text, p_code_hash text,
  p_ttl_seconds int, p_resend_seconds int, p_max_per_hour int, p_ip_hash text
) returns jsonb
language plpgsql
as $$
declare
  v_last   timestamptz;
  v_recent int;
  v_id     bigint;
begin
  perform pg_advisory_xact_lock(hashtext('otp:' || p_kind || ':' || p_identity));

  select max(created_at) into v_last
    from sd_otp_challenges where kind = p_kind and identity = p_identity;

  if v_last is not null and v_last > now() - make_interval(secs => p_resend_seconds) then
    return jsonb_build_object('status', 'cooldown');
  end if;

  select count(*) into v_recent
    from sd_otp_challenges
   where kind = p_kind and identity = p_identity
     and created_at > now() - interval '1 hour';

  if v_recent >= p_max_per_hour then
    return jsonb_build_object('status', 'limited');
  end if;

  update sd_otp_challenges set consumed = true
   where kind = p_kind and identity = p_identity and not consumed;

  insert into sd_otp_challenges (kind, identity, code_hash, expires_at, ip_hash)
  values (p_kind, p_identity, p_code_hash,
          now() + make_interval(secs => p_ttl_seconds), p_ip_hash)
  returning id into v_id;

  return jsonb_build_object('status', 'sent', 'id', v_id);
end;
$$;


-- A code could not be delivered (the mail provider failed): void it so the
-- attempt does not count against the visitor's hourly allowance of codes.
create or replace function sd_otp_void(p_id bigint) returns jsonb
language plpgsql
as $$
begin
  delete from sd_otp_challenges where id = p_id and not consumed and attempts = 0;
  return jsonb_build_object('status', 'ok');
end;
$$;


-- ---------------------------------------------------------------------
-- Check a code. On success: creates the account if the identity is new, opens a
-- session and returns {"status":"ok","user_id":n,"is_new":bool}.
-- Otherwise {"status": "bad"|"expired"|"locked"|"none"|"suspended"}.
-- The attempt counter is incremented before the comparison, under a lock, so
-- parallel guesses cannot exceed p_max_attempts.
-- ---------------------------------------------------------------------
create or replace function sd_otp_verify(
  p_kind text, p_identity text, p_code_hash text, p_max_attempts int,
  p_session_hash text, p_session_seconds int
) returns jsonb
language plpgsql
as $$
declare
  c        sd_otp_challenges%rowtype;
  v_user   bigint;
  v_status text;
  v_new    boolean := false;
begin
  perform pg_advisory_xact_lock(hashtext('otp:' || p_kind || ':' || p_identity));

  select * into c from sd_otp_challenges
   where kind = p_kind and identity = p_identity and not consumed
   order by id desc limit 1;

  if not found then
    return jsonb_build_object('status', 'none');
  end if;

  if c.expires_at <= now() then
    update sd_otp_challenges set consumed = true where id = c.id;
    return jsonb_build_object('status', 'expired');
  end if;

  if c.attempts >= p_max_attempts then
    update sd_otp_challenges set consumed = true where id = c.id;
    return jsonb_build_object('status', 'locked');
  end if;

  update sd_otp_challenges set attempts = attempts + 1 where id = c.id;

  if c.code_hash <> p_code_hash then
    if c.attempts + 1 >= p_max_attempts then
      update sd_otp_challenges set consumed = true where id = c.id;
      return jsonb_build_object('status', 'locked');
    end if;
    return jsonb_build_object('status', 'bad');
  end if;

  update sd_otp_challenges set consumed = true where id = c.id;

  select user_id into v_user from sd_identities
   where kind = p_kind and value = p_identity;

  if v_user is null then
    insert into sd_users default values returning id into v_user;
    insert into sd_identities (user_id, kind, value) values (v_user, p_kind, p_identity);
    v_new := true;
  end if;

  select status into v_status from sd_users where id = v_user;
  if v_status <> 'active' then
    return jsonb_build_object('status', 'suspended');
  end if;

  insert into sd_sessions (token_hash, user_id, expires_at)
  values (p_session_hash, v_user, now() + make_interval(secs => p_session_seconds));

  return jsonb_build_object('status', 'ok', 'user_id', v_user, 'is_new', v_new);
end;
$$;


-- ---------------------------------------------------------------------
-- Look a session up. Returns null for an unknown, revoked or expired session
-- and for a suspended account.
-- ---------------------------------------------------------------------
create or replace function sd_session_get(p_token_hash text) returns jsonb
language plpgsql
as $$
declare
  s sd_sessions%rowtype;
  u sd_users%rowtype;
  v_email text;
begin
  select * into s from sd_sessions where token_hash = p_token_hash;
  if not found or s.revoked or s.expires_at <= now() then
    return null;
  end if;

  select * into u from sd_users where id = s.user_id;
  if not found or u.status <> 'active' then
    return null;
  end if;

  if s.last_seen_at < now() - interval '5 minutes' then
    update sd_sessions set last_seen_at = now() where id = s.id;
  end if;

  select value into v_email from sd_identities
   where user_id = u.id and kind = 'email' order by id limit 1;

  return jsonb_build_object(
    'user_id', u.id, 'email', v_email, 'display_name', u.display_name,
    'created_at', u.created_at, 'session_expires_at', s.expires_at
  );
end;
$$;


create or replace function sd_session_revoke(p_token_hash text) returns jsonb
language plpgsql
as $$
declare
  v_count int;
begin
  update sd_sessions set revoked = true where token_hash = p_token_hash and not revoked;
  get diagnostics v_count = row_count;
  return jsonb_build_object('revoked', v_count);
end;
$$;


-- Sign a user out everywhere (used when an account is suspended).
create or replace function sd_session_revoke_user(p_user_id bigint) returns jsonb
language plpgsql
as $$
declare
  v_count int;
begin
  update sd_sessions set revoked = true where user_id = p_user_id and not revoked;
  get diagnostics v_count = row_count;
  return jsonb_build_object('revoked', v_count);
end;
$$;


-- Housekeeping: old codes and long-expired sessions carry no value. Accounts,
-- identities, bookings and reports are never touched here.
create or replace function sd_auth_cleanup() returns jsonb
language plpgsql
as $$
declare
  v_codes int;
  v_sessions int;
begin
  delete from sd_otp_challenges where created_at < now() - interval '1 day';
  get diagnostics v_codes = row_count;
  delete from sd_sessions where expires_at < now() - interval '7 days';
  get diagnostics v_sessions = row_count;
  return jsonb_build_object('codes', v_codes, 'sessions', v_sessions);
end;
$$;


-- Only the server (service role) may call these. Where the Supabase roles do not
-- exist (a plain Postgres) this block does nothing.
do $$
declare
  fn text;
begin
  for fn in
    select format('%I.%I(%s)', n.nspname, p.proname, pg_get_function_identity_arguments(p.oid))
      from pg_proc p join pg_namespace n on n.oid = p.pronamespace
     where n.nspname = 'public'
       and p.proname in ('sd_otp_issue', 'sd_otp_void', 'sd_otp_verify', 'sd_session_get',
                         'sd_session_revoke', 'sd_session_revoke_user', 'sd_auth_cleanup')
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
end
$$;
