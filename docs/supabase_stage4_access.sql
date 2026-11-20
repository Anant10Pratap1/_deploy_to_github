-- Sanatan Drishti - pre-Stage-5: passwords, entitlements, subscriptions, B2B CRM.
--
-- Run ONCE in the Supabase SQL editor, AFTER (in this order)
--   docs/supabase_setup.sql, docs/supabase_stage3.sql, docs/supabase_stage3_usage.sql,
--   docs/supabase_stage3_payments.sql.
-- Additive only: it creates tables and functions, adds columns with "if not exists",
-- and never drops, truncates or rewrites existing rows. Safe to run again.
--
-- Every table has row level security ON and NO policy: the public (anon) key can read and
-- write nothing. Only the server's service key can, and the functions below are revoked from
-- public / anon / authenticated at the end of this file.
--
-- How the spec's entities map onto this database
--   Users                 sd_users (+ sd_identities, sd_credentials, sd_profiles)
--   UserSubscriptions     sd_subscriptions
--   ReportConfigurations  catalog.py (one Python list, the single source of truth) - not a table,
--                         so the website, the API and the permission checks can never disagree
--   UserReportUsage       sd_feature_ledger rows with counter = 'free_report'  (view sd_user_report_usage)
--   KundliUsage           sd_feature_ledger rows with counter = 'kundli'       (view sd_kundli_usage)
--   MatchmakingUsage      sd_feature_ledger rows with counter = 'matchmaking'  (view sd_matchmaking_usage)
--   PaymentTransactions   sd_orders (every order: created / paid / failed) + sd_payments (paid ones)
--   GeneratedReports      sd_feature_ledger rows in state 'consumed'           (view sd_generated_reports)
--   B2B clients / CRM     sd_b2b_clients, sd_enquiries (+ lead columns), sd_crm_notes, sd_b2b_billing,
--                         sd_api_keys (+ client_id, rate_per_minute)


-- =====================================================================
-- 1. PASSWORD SIGN-IN
-- =====================================================================
-- The password itself never reaches the database: the server stores a scrypt hash made in
-- Python (passwords.py). Failed attempts are counted per address under a lock, so parallel
-- guesses cannot exceed the limit.

alter table sd_users add column if not exists email_verified_at timestamptz;
alter table sd_users add column if not exists preferences jsonb not null default '{}'::jsonb;

create table if not exists sd_credentials (
  user_id        bigint      primary key references sd_users (id),
  password_hash  text        not null,
  updated_at     timestamptz not null default now()
);

create table if not exists sd_login_failures (
  identity      text        primary key,
  failures      int         not null default 0,
  locked_until  timestamptz,
  updated_at    timestamptz not null default now()
);

create table if not exists sd_signups (
  id          bigint generated always as identity primary key,
  user_id     bigint      not null references sd_users (id),
  ip_hash     text,
  created_at  timestamptz not null default now()
);
create index if not exists sd_signups_ip_idx on sd_signups (ip_hash, created_at desc);

create table if not exists sd_profiles (
  user_id      bigint      primary key references sd_users (id),
  full_name    text,
  birth_date   text,
  birth_time   text,
  birth_place  text,
  language     text,
  updated_at   timestamptz not null default now()
);

alter table sd_credentials    enable row level security;
alter table sd_login_failures enable row level security;
alter table sd_signups        enable row level security;
alter table sd_profiles       enable row level security;


-- Create an account with an e-mail address and a password hash, and open a session.
-- {"status": "ok", "user_id": n} | "exists" | "ip_limited"
create or replace function sd_password_signup(
  p_identity text, p_password_hash text, p_session_hash text, p_session_seconds int,
  p_ip_hash text, p_ip_daily_limit int, p_verified boolean
) returns jsonb
language plpgsql
as $$
declare
  v_user   bigint;
  v_recent int;
begin
  perform pg_advisory_xact_lock(hashtext('signup:' || p_identity));

  if exists (select 1 from sd_identities where kind = 'email' and value = p_identity) then
    return jsonb_build_object('status', 'exists');
  end if;

  if p_ip_hash is not null and p_ip_daily_limit > 0 then
    perform pg_advisory_xact_lock(hashtext('signup-ip:' || p_ip_hash));
    select count(*) into v_recent from sd_signups
     where ip_hash = p_ip_hash and created_at > now() - interval '1 day';
    if v_recent >= p_ip_daily_limit then
      return jsonb_build_object('status', 'ip_limited');
    end if;
  end if;

  insert into sd_users (email_verified_at) values (case when p_verified then now() end)
  returning id into v_user;
  insert into sd_identities (user_id, kind, value) values (v_user, 'email', p_identity);
  insert into sd_credentials (user_id, password_hash) values (v_user, p_password_hash);
  insert into sd_signups (user_id, ip_hash) values (v_user, p_ip_hash);
  insert into sd_sessions (token_hash, user_id, expires_at)
  values (p_session_hash, v_user, now() + make_interval(secs => p_session_seconds));

  return jsonb_build_object('status', 'ok', 'user_id', v_user);
end;
$$;


-- First half of a password sign-in: is the address locked, and what hash must the password match?
-- {"status": "ok", "user_id": n, "password_hash": "..."} | "locked" | "none" | "no_password" | "suspended"
create or replace function sd_password_begin(p_identity text) returns jsonb
language plpgsql
as $$
declare
  f        sd_login_failures%rowtype;
  v_user   bigint;
  v_hash   text;
  v_status text;
begin
  select * into f from sd_login_failures where identity = p_identity;
  if found and f.locked_until is not null and f.locked_until > now() then
    return jsonb_build_object('status', 'locked', 'until', f.locked_until);
  end if;

  select i.user_id, u.status into v_user, v_status
    from sd_identities i join sd_users u on u.id = i.user_id
   where i.kind = 'email' and i.value = p_identity;
  if v_user is null then
    return jsonb_build_object('status', 'none');
  end if;
  if v_status <> 'active' then
    return jsonb_build_object('status', 'suspended');
  end if;

  select password_hash into v_hash from sd_credentials where user_id = v_user;
  if v_hash is null then
    return jsonb_build_object('status', 'no_password', 'user_id', v_user);
  end if;

  return jsonb_build_object('status', 'ok', 'user_id', v_user, 'password_hash', v_hash);
end;
$$;


-- Second half: record the outcome. On success the failures are cleared and a session opens.
-- {"status": "ok"} | "bad" | "locked"
create or replace function sd_password_finish(
  p_identity text, p_user_id bigint, p_ok boolean, p_session_hash text, p_session_seconds int,
  p_max_failures int, p_lock_seconds int
) returns jsonb
language plpgsql
as $$
declare
  v_failures int;
begin
  perform pg_advisory_xact_lock(hashtext('login:' || p_identity));

  if p_ok then
    delete from sd_login_failures where identity = p_identity;
    insert into sd_sessions (token_hash, user_id, expires_at)
    values (p_session_hash, p_user_id, now() + make_interval(secs => p_session_seconds));
    return jsonb_build_object('status', 'ok');
  end if;

  insert into sd_login_failures (identity, failures, updated_at) values (p_identity, 1, now())
  on conflict (identity) do update
     set failures = case when sd_login_failures.locked_until is not null
                              and sd_login_failures.locked_until <= now()
                         then 1 else sd_login_failures.failures + 1 end,
         locked_until = case when sd_login_failures.locked_until is not null
                                  and sd_login_failures.locked_until <= now()
                             then null else sd_login_failures.locked_until end,
         updated_at = now()
  returning failures into v_failures;

  if v_failures >= p_max_failures then
    update sd_login_failures
       set locked_until = now() + make_interval(secs => p_lock_seconds), failures = 0
     where identity = p_identity;
    return jsonb_build_object('status', 'locked');
  end if;

  return jsonb_build_object('status', 'bad', 'failures', v_failures);
end;
$$;


-- Set a new password (change, or reset after an e-mailed code). Optionally signs every other
-- session out. {"status": "ok"}
create or replace function sd_password_set(
  p_user_id bigint, p_password_hash text, p_keep_session_hash text, p_revoke_others boolean
) returns jsonb
language plpgsql
as $$
begin
  insert into sd_credentials (user_id, password_hash, updated_at) values (p_user_id, p_password_hash, now())
  on conflict (user_id) do update set password_hash = excluded.password_hash, updated_at = now();
  if p_revoke_others then
    update sd_sessions set revoked = true
     where user_id = p_user_id and not revoked
       and (p_keep_session_hash is null or token_hash <> p_keep_session_hash);
  end if;
  return jsonb_build_object('status', 'ok');
end;
$$;


create or replace function sd_email_mark_verified(p_user_id bigint) returns jsonb
language plpgsql
as $$
begin
  update sd_users set email_verified_at = coalesce(email_verified_at, now()) where id = p_user_id;
  return jsonb_build_object('status', 'ok');
end;
$$;


create or replace function sd_account_info(p_user_id bigint) returns jsonb
language sql
stable
as $$
  select jsonb_build_object(
    'user_id', u.id, 'created_at', u.created_at, 'email_verified', u.email_verified_at is not null,
    'has_password', exists (select 1 from sd_credentials c where c.user_id = u.id),
    'preferences', u.preferences,
    'profile', (select to_jsonb(p) - 'user_id' from sd_profiles p where p.user_id = u.id)
  ) from sd_users u where u.id = p_user_id;
$$;


create or replace function sd_profile_set(
  p_user_id bigint, p_full_name text, p_birth_date text, p_birth_time text, p_birth_place text,
  p_language text, p_preferences jsonb
) returns jsonb
language plpgsql
as $$
begin
  insert into sd_profiles (user_id, full_name, birth_date, birth_time, birth_place, language, updated_at)
  values (p_user_id, p_full_name, p_birth_date, p_birth_time, p_birth_place, p_language, now())
  on conflict (user_id) do update
     set full_name = excluded.full_name, birth_date = excluded.birth_date,
         birth_time = excluded.birth_time, birth_place = excluded.birth_place,
         language = excluded.language, updated_at = now();
  if p_preferences is not null then
    update sd_users set preferences = p_preferences where id = p_user_id;
  end if;
  return jsonb_build_object('status', 'ok');
end;
$$;


-- =====================================================================
-- 2. ENTITLEMENTS: ONE LEDGER, INDEPENDENT COUNTERS
-- =====================================================================
-- Every generation takes a place BEFORE it runs (reserved), keeps it only when the result was
-- delivered and validated (consumed), and gives it back on any failure (refunded). A reserved
-- place that is never settled stops counting after p_hold_seconds. The same idempotency key
-- never takes a second place. Counters are independent: 'free_report' (per day), 'kundli' and
-- 'matchmaking' (per account, for life), 'premium' (recorded, not limited).

create table if not exists sd_feature_ledger (
  id           bigint generated always as identity primary key,
  user_id      bigint      not null references sd_users (id),
  counter      text        not null,
  period       text        not null,            -- 'life' or a day 'YYYY-MM-DD'
  report_type  text        not null,
  idem         text        not null,
  ref          text        not null unique,
  state        text        not null default 'reserved'
               check (state in ('reserved', 'consumed', 'refunded')),
  label        text,
  input        jsonb,
  summary      jsonb,
  result       jsonb,                           -- the delivered report, so it can be reopened
  created_at   timestamptz not null default now(),
  finished_at  timestamptz,
  unique (user_id, counter, idem)
);
alter table sd_feature_ledger add column if not exists result jsonb;
create index if not exists sd_feature_ledger_count_idx on sd_feature_ledger (user_id, counter, period, state);
create index if not exists sd_feature_ledger_user_idx on sd_feature_ledger (user_id, id desc);
alter table sd_feature_ledger enable row level security;

create or replace view sd_user_report_usage as
  select * from sd_feature_ledger where counter = 'free_report';
create or replace view sd_kundli_usage as
  select * from sd_feature_ledger where counter = 'kundli';
create or replace view sd_matchmaking_usage as
  select * from sd_feature_ledger where counter = 'matchmaking';
create or replace view sd_generated_reports as
  select id, user_id, report_type, counter, ref, label, input, summary, result, created_at, finished_at
    from sd_feature_ledger where state = 'consumed';


-- {"status":"ok","ref":r,"used":n} | {"status":"exhausted","used":n} | {"status":"duplicate","state":s,"ref":r}
-- p_limit < 0 means "not limited" (a premium account): the place is still recorded.
create or replace function sd_feature_reserve(
  p_user_id bigint, p_counter text, p_period text, p_report_type text, p_limit int,
  p_idem text, p_ref text, p_hold_seconds int, p_label text, p_input jsonb
) returns jsonb
language plpgsql
as $$
declare
  d      sd_feature_ledger%rowtype;
  v_used int;
begin
  perform pg_advisory_xact_lock(hashtext('feature:' || p_user_id || ':' || p_counter));

  select * into d from sd_feature_ledger
   where user_id = p_user_id and counter = p_counter and idem = p_idem;
  if found then
    return jsonb_build_object('status', 'duplicate', 'state', d.state, 'ref', d.ref);
  end if;

  select count(*) into v_used from sd_feature_ledger
   where user_id = p_user_id and counter = p_counter and period = p_period
     and (state = 'consumed'
          or (state = 'reserved' and created_at > now() - make_interval(secs => p_hold_seconds)));

  if p_limit >= 0 and v_used >= p_limit then
    return jsonb_build_object('status', 'exhausted', 'used', v_used);
  end if;

  insert into sd_feature_ledger (user_id, counter, period, report_type, idem, ref, label, input)
  values (p_user_id, p_counter, p_period, p_report_type, p_idem, p_ref, p_label, p_input);

  return jsonb_build_object('status', 'ok', 'ref', p_ref, 'used', v_used + 1);
end;
$$;


drop function if exists sd_feature_commit(text, jsonb);
create or replace function sd_feature_commit(p_ref text, p_summary jsonb, p_result jsonb) returns jsonb
language plpgsql
as $$
declare
  n int;
begin
  update sd_feature_ledger set state = 'consumed', summary = p_summary, result = p_result, finished_at = now()
   where ref = p_ref and state <> 'consumed';
  get diagnostics n = row_count;
  return jsonb_build_object('status', case when n > 0 then 'ok' else 'unchanged' end);
end;
$$;


create or replace function sd_feature_refund(p_ref text) returns jsonb
language plpgsql
as $$
declare
  n int;
begin
  update sd_feature_ledger set state = 'refunded', finished_at = now()
   where ref = p_ref and state = 'reserved';
  get diagnostics n = row_count;
  return jsonb_build_object('status', case when n > 0 then 'ok' else 'unchanged' end);
end;
$$;


-- What an account has used: {"kundli": n, "matchmaking": n, "free_report": n_today, ...}
-- Lifetime counters count every period; daily counters count only p_day.
create or replace function sd_feature_counts(p_user_id bigint, p_day text, p_hold_seconds int) returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_object_agg(counter, used), '{}'::jsonb) from (
    select counter, count(*) as used
      from sd_feature_ledger
     where user_id = p_user_id
       and (period = 'life' or period = p_day)
       and (state = 'consumed'
            or (state = 'reserved' and created_at > now() - make_interval(secs => p_hold_seconds)))
     group by counter
  ) t;
$$;


-- One generated report of THIS account (ownership is part of the lookup). null if not found.
create or replace function sd_feature_get(p_user_id bigint, p_ref text) returns jsonb
language sql
stable
as $$
  select to_jsonb(l) - 'idem' from sd_feature_ledger l
   where l.user_id = p_user_id and l.ref = p_ref and l.state = 'consumed';
$$;


create or replace function sd_feature_history(p_user_id bigint, p_limit int) returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_agg(row_to_json(t)), '[]'::jsonb) from (
    select ref, report_type, counter, label, created_at, summary
      from sd_feature_ledger
     where user_id = p_user_id and state = 'consumed'
     order by id desc
     limit greatest(1, least(p_limit, 200))
  ) t;
$$;


create or replace function sd_feature_cleanup(p_hold_seconds int) returns jsonb
language plpgsql
as $$
declare
  n int;
begin
  update sd_feature_ledger set state = 'refunded', finished_at = now()
   where state = 'reserved' and created_at < now() - make_interval(secs => p_hold_seconds);
  get diagnostics n = row_count;
  return jsonb_build_object('released', n);
end;
$$;


-- =====================================================================
-- 3. ORDERS, PAYMENTS, SUBSCRIPTIONS, WEBHOOK EVENTS
-- =====================================================================

alter table sd_payments add column if not exists plan_id text;
alter table sd_payments add column if not exists method text;

create table if not exists sd_orders (
  order_id        text        primary key,
  user_id         bigint      not null references sd_users (id),
  plan_id         text        not null,
  amount_paise    int         not null check (amount_paise > 0),
  currency        text        not null default 'INR',
  mode            text        not null default 'live' check (mode in ('test', 'live')),
  status          text        not null default 'created'
                  check (status in ('created', 'paid', 'failed')),
  payment_id      text,
  method          text,
  qr_id           text,
  failure_reason  text,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index if not exists sd_orders_user_idx on sd_orders (user_id, created_at desc);

create table if not exists sd_subscriptions (
  id          bigint generated always as identity primary key,
  user_id     bigint      not null references sd_users (id),
  plan_id     text        not null,
  order_id    text        not null unique references sd_orders (order_id),
  starts_at   timestamptz not null,
  ends_at     timestamptz not null,
  created_at  timestamptz not null default now()
);
create index if not exists sd_subscriptions_user_idx on sd_subscriptions (user_id, ends_at desc);

create table if not exists sd_webhook_events (
  event_id     text        primary key,
  event        text        not null,
  order_id     text,
  received_at  timestamptz not null default now()
);

alter table sd_orders         enable row level security;
alter table sd_subscriptions  enable row level security;
alter table sd_webhook_events enable row level security;


create or replace function sd_order_create(
  p_order_id text, p_user_id bigint, p_plan_id text, p_amount_paise int, p_mode text, p_qr_id text
) returns jsonb
language plpgsql
as $$
begin
  insert into sd_orders (order_id, user_id, plan_id, amount_paise, mode, qr_id)
  values (p_order_id, p_user_id, p_plan_id, p_amount_paise,
          case when p_mode = 'test' then 'test' else 'live' end, p_qr_id)
  on conflict (order_id) do nothing;
  return jsonb_build_object('status', 'ok');
end;
$$;


create or replace function sd_order_get(p_order_id text) returns jsonb
language sql
stable
as $$
  select to_jsonb(o) from sd_orders o where o.order_id = p_order_id;
$$;


-- A payment attempt failed. An order that is already paid is never marked failed.
create or replace function sd_order_fail(p_order_id text, p_payment_id text, p_reason text) returns jsonb
language plpgsql
as $$
declare
  n int;
begin
  update sd_orders set status = 'failed', payment_id = coalesce(p_payment_id, payment_id),
                       failure_reason = left(p_reason, 200), updated_at = now()
   where order_id = p_order_id and status <> 'paid';
  get diagnostics n = row_count;
  return jsonb_build_object('status', case when n > 0 then 'failed' else 'unchanged' end);
end;
$$;


-- Activate the plan an order bought - only for a payment the server has verified with
-- Razorpay (captured, right amount). Idempotent: the browser callback and the webhook may
-- both arrive; the second one changes nothing. A renewal starts when the current one ends.
-- {"status": "activated"|"exists"|"unknown_order"|"amount_mismatch", "starts_at", "ends_at"}
-- Length: p_months calendar months (1 = Jan 31 -> Feb 28/29, computed in UTC), or p_days for
-- older callers. Both are optional so a server on either version keeps working during a deploy.
drop function if exists sd_subscription_activate(text, text, int, int, text);
create or replace function sd_subscription_activate(
  p_order_id text, p_payment_id text, p_amount_paise int, p_method text,
  p_days int default null, p_months int default null
) returns jsonb
language plpgsql
set timezone to 'UTC'
as $$
declare
  o       sd_orders%rowtype;
  s       sd_subscriptions%rowtype;
  v_start timestamptz;
  v_end   timestamptz;
begin
  select * into o from sd_orders where order_id = p_order_id for update;
  if not found then
    return jsonb_build_object('status', 'unknown_order');
  end if;

  select * into s from sd_subscriptions where order_id = p_order_id;
  if found then
    return jsonb_build_object('status', 'exists', 'starts_at', s.starts_at, 'ends_at', s.ends_at,
                              'user_id', o.user_id, 'plan_id', s.plan_id);
  end if;

  if p_amount_paise <> o.amount_paise then
    return jsonb_build_object('status', 'amount_mismatch');
  end if;

  perform pg_advisory_xact_lock(hashtext('subscription:' || o.user_id));

  select greatest(now(), coalesce(max(ends_at), now())) into v_start
    from sd_subscriptions where user_id = o.user_id;
  v_end := v_start + case
             when coalesce(p_months, 0) > 0 then make_interval(months => p_months)
             else make_interval(days => greatest(coalesce(p_days, 30), 1))
           end;

  insert into sd_subscriptions (user_id, plan_id, order_id, starts_at, ends_at)
  values (o.user_id, o.plan_id, o.order_id, v_start, v_end);

  update sd_orders set status = 'paid', payment_id = p_payment_id, method = p_method,
                       failure_reason = null, updated_at = now()
   where order_id = p_order_id;

  insert into sd_payments (order_id, payment_id, user_id, amount_paise, mode, expires_at, plan_id, method)
  values (o.order_id, p_payment_id, o.user_id, o.amount_paise, o.mode, v_end, o.plan_id, p_method)
  on conflict (order_id) do nothing;

  return jsonb_build_object('status', 'activated', 'starts_at', v_start, 'ends_at', v_end,
                            'user_id', o.user_id, 'plan_id', o.plan_id);
end;
$$;


create or replace function sd_subscription_status(p_user_id bigint) returns jsonb
language sql
stable
as $$
  select jsonb_build_object(
    'active', coalesce(bool_or(starts_at <= now() and ends_at > now()), false),
    'plan_id', (select plan_id from sd_subscriptions x
                 where x.user_id = p_user_id and x.starts_at <= now() and x.ends_at > now()
                 order by ends_at desc limit 1),
    'ends_at', max(ends_at) filter (where ends_at > now()),
    'subscriptions', count(*)
  ) from sd_subscriptions where user_id = p_user_id;
$$;


-- Every order of an account (paid, failed, pending), newest first: the payment history.
create or replace function sd_order_history(p_user_id bigint, p_limit int) returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_agg(row_to_json(t)), '[]'::jsonb) from (
    select o.order_id, o.plan_id, o.amount_paise, o.currency, o.mode, o.status, o.method,
           o.created_at, o.updated_at, s.starts_at, s.ends_at
      from sd_orders o left join sd_subscriptions s on s.order_id = o.order_id
     where o.user_id = p_user_id
     order by o.created_at desc
     limit greatest(1, least(p_limit, 100))
  ) t;
$$;


-- A webhook event id is processed once. {"status": "new"|"duplicate"}
create or replace function sd_webhook_seen(p_event_id text, p_event text, p_order_id text) returns jsonb
language plpgsql
as $$
declare
  n int;
begin
  insert into sd_webhook_events (event_id, event, order_id) values (p_event_id, p_event, p_order_id)
  on conflict (event_id) do nothing;
  get diagnostics n = row_count;
  return jsonb_build_object('status', case when n > 0 then 'new' else 'duplicate' end);
end;
$$;


-- =====================================================================
-- 4. B2B: CLIENTS, LEADS, NOTES, FOLLOW-UPS, BILLING, API KEYS
-- =====================================================================

create table if not exists sd_b2b_clients (
  id                   bigint generated always as identity primary key,
  business_name        text        not null,
  contact_name         text,
  email                text,
  phone                text,
  company              text,
  category             text,
  website              text,
  api_plan             text        not null default 'none',
  api_monthly_limit    int         not null default 0,
  api_rate_per_minute  int         not null default 60,
  integration_status   text        not null default 'not_started'
                       check (integration_status in ('not_started', 'in_progress', 'live', 'paused')),
  billing_status       text        not null default 'none'
                       check (billing_status in ('none', 'trial', 'active', 'overdue', 'cancelled')),
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now()
);

alter table sd_enquiries add column if not exists lead_status text not null default 'new';
alter table sd_enquiries add column if not exists phone text;
alter table sd_enquiries add column if not exists website text;
alter table sd_enquiries add column if not exists category text;
alter table sd_enquiries add column if not exists client_id bigint references sd_b2b_clients (id);
alter table sd_enquiries add column if not exists follow_up_at timestamptz;
alter table sd_enquiries add column if not exists updated_at timestamptz;
alter table sd_meeting_bookings add column if not exists lead_status text not null default 'new';
alter table sd_meeting_bookings add column if not exists client_id bigint references sd_b2b_clients (id);

create table if not exists sd_crm_notes (
  id          bigint generated always as identity primary key,
  lead_kind   text        not null check (lead_kind in ('enquiry', 'booking', 'client')),
  lead_id     bigint      not null,
  kind        text        not null default 'note' check (kind in ('note', 'follow_up', 'call', 'email')),
  body        text        not null,
  due_at      timestamptz,
  done        boolean     not null default false,
  created_at  timestamptz not null default now()
);
create index if not exists sd_crm_notes_lead_idx on sd_crm_notes (lead_kind, lead_id, id desc);

create table if not exists sd_b2b_billing (
  id          bigint generated always as identity primary key,
  client_id   bigint      not null references sd_b2b_clients (id),
  amount_inr  numeric(12, 2) not null check (amount_inr >= 0),
  reference   text,
  status      text        not null default 'pending' check (status in ('pending', 'paid', 'failed', 'refunded')),
  period      text,
  note        text,
  created_at  timestamptz not null default now()
);

alter table sd_api_keys add column if not exists client_id bigint references sd_b2b_clients (id);
alter table sd_api_keys add column if not exists rate_per_minute int;

alter table sd_b2b_clients enable row level security;
alter table sd_crm_notes   enable row level security;
alter table sd_b2b_billing enable row level security;


-- The lead pipeline in one list: website enquiries and meeting bookings, newest first, with
-- the number of open follow-ups. Filtering by text is done by the server after this call.
create or replace function sd_crm_leads(p_status text, p_limit int) returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_agg(row_to_json(t) order by t.created_sort desc), '[]'::jsonb) from (
    select 'enquiry' as lead_kind, e.id, e.name, e.email, e.company, e.phone, e.website, e.category,
           e.request_type as topic, e.message, e.lead_status, e.client_id, e.follow_up_at,
           e.created_at, e.created_at as created_sort,
           (select count(*) from sd_crm_notes n where n.lead_kind = 'enquiry' and n.lead_id = e.id
             and n.kind = 'follow_up' and not n.done) as open_follow_ups
      from sd_enquiries e
     where p_status is null or e.lead_status = p_status
    union all
    select 'booking', b.id, b.name, b.email, b.company, b.phone, b.website, b.business_type,
           b.requirement, b.message, b.lead_status, b.client_id, null,
           b.created_at, b.created_at,
           (select count(*) from sd_crm_notes n where n.lead_kind = 'booking' and n.lead_id = b.id
             and n.kind = 'follow_up' and not n.done)
      from sd_meeting_bookings b
     where p_status is null or b.lead_status = p_status
     limit greatest(1, least(p_limit, 1000))
  ) t;
$$;


create or replace function sd_crm_set_status(p_kind text, p_id bigint, p_status text, p_follow_up_at timestamptz)
returns jsonb
language plpgsql
as $$
declare
  n int;
begin
  if p_status not in ('new', 'contacted', 'interested', 'converted', 'closed') then
    return jsonb_build_object('status', 'bad_status');
  end if;
  if p_kind = 'enquiry' then
    update sd_enquiries set lead_status = p_status, follow_up_at = coalesce(p_follow_up_at, follow_up_at),
                            updated_at = now() where id = p_id;
  elsif p_kind = 'booking' then
    update sd_meeting_bookings set lead_status = p_status where id = p_id;
  else
    return jsonb_build_object('status', 'bad_kind');
  end if;
  get diagnostics n = row_count;
  return jsonb_build_object('status', case when n > 0 then 'ok' else 'not_found' end);
end;
$$;


create or replace function sd_crm_add_note(p_kind text, p_id bigint, p_note_kind text, p_body text, p_due_at timestamptz)
returns jsonb
language plpgsql
as $$
declare
  v_id bigint;
begin
  insert into sd_crm_notes (lead_kind, lead_id, kind, body, due_at)
  values (p_kind, p_id, p_note_kind, left(p_body, 4000), p_due_at)
  returning id into v_id;
  return jsonb_build_object('status', 'ok', 'id', v_id);
end;
$$;


create or replace function sd_crm_note_done(p_note_id bigint) returns jsonb
language plpgsql
as $$
begin
  update sd_crm_notes set done = true where id = p_note_id;
  return jsonb_build_object('status', 'ok');
end;
$$;


create or replace function sd_crm_notes_for(p_kind text, p_id bigint) returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_agg(row_to_json(n) order by n.id desc), '[]'::jsonb)
    from sd_crm_notes n where n.lead_kind = p_kind and n.lead_id = p_id;
$$;


-- Create or update a business client. p_id null = create. Returns {"status":"ok","id":n}.
create or replace function sd_b2b_client_save(p_id bigint, p_fields jsonb) returns jsonb
language plpgsql
as $$
declare
  v_id bigint;
begin
  if p_id is null then
    insert into sd_b2b_clients (business_name, contact_name, email, phone, company, category, website,
                                api_plan, api_monthly_limit, api_rate_per_minute, integration_status, billing_status)
    values (coalesce(nullif(p_fields->>'business_name', ''), 'Unnamed client'),
            p_fields->>'contact_name', p_fields->>'email', p_fields->>'phone', p_fields->>'company',
            p_fields->>'category', p_fields->>'website',
            coalesce(p_fields->>'api_plan', 'none'),
            coalesce((p_fields->>'api_monthly_limit')::int, 0),
            coalesce((p_fields->>'api_rate_per_minute')::int, 60),
            coalesce(p_fields->>'integration_status', 'not_started'),
            coalesce(p_fields->>'billing_status', 'none'))
    returning id into v_id;
  else
    update sd_b2b_clients set
      business_name = coalesce(nullif(p_fields->>'business_name', ''), business_name),
      contact_name = coalesce(p_fields->>'contact_name', contact_name),
      email = coalesce(p_fields->>'email', email),
      phone = coalesce(p_fields->>'phone', phone),
      company = coalesce(p_fields->>'company', company),
      category = coalesce(p_fields->>'category', category),
      website = coalesce(p_fields->>'website', website),
      api_plan = coalesce(p_fields->>'api_plan', api_plan),
      api_monthly_limit = coalesce((p_fields->>'api_monthly_limit')::int, api_monthly_limit),
      api_rate_per_minute = coalesce((p_fields->>'api_rate_per_minute')::int, api_rate_per_minute),
      integration_status = coalesce(p_fields->>'integration_status', integration_status),
      billing_status = coalesce(p_fields->>'billing_status', billing_status),
      updated_at = now()
    where id = p_id
    returning id into v_id;
    if v_id is null then
      return jsonb_build_object('status', 'not_found');
    end if;
  end if;
  return jsonb_build_object('status', 'ok', 'id', v_id);
end;
$$;


-- Turn a lead into a client (or link it to an existing one). The lead is marked converted.
create or replace function sd_crm_convert(p_kind text, p_id bigint, p_client_id bigint) returns jsonb
language plpgsql
as $$
declare
  v_client bigint := p_client_id;
  r record;
begin
  if p_kind = 'enquiry' then
    select name, email, company, phone, website, category into r from sd_enquiries where id = p_id;
  elsif p_kind = 'booking' then
    select name, email, company, phone, website, business_type as category into r
      from sd_meeting_bookings where id = p_id;
  else
    return jsonb_build_object('status', 'bad_kind');
  end if;
  if not found then
    return jsonb_build_object('status', 'not_found');
  end if;

  if v_client is null then
    insert into sd_b2b_clients (business_name, contact_name, email, phone, company, category, website,
                                integration_status, billing_status)
    values (coalesce(nullif(r.company, ''), r.name), r.name, r.email, r.phone, r.company, r.category,
            r.website, 'not_started', 'trial')
    returning id into v_client;
  end if;

  if p_kind = 'enquiry' then
    update sd_enquiries set client_id = v_client, lead_status = 'converted', updated_at = now() where id = p_id;
  else
    update sd_meeting_bookings set client_id = v_client, lead_status = 'converted' where id = p_id;
  end if;
  return jsonb_build_object('status', 'ok', 'client_id', v_client);
end;
$$;


-- All clients with their key, request and billing totals (the admin list).
create or replace function sd_b2b_clients_list(p_limit int) returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_agg(row_to_json(t) order by t.id desc), '[]'::jsonb) from (
    select c.*,
      (select count(*) from sd_api_keys k where k.client_id = c.id and k.active = 1) as active_keys,
      (select count(*) from sd_usage u join sd_api_keys k on k.id = u.key_id
        where k.client_id = c.id
          and u.created_at::timestamptz >= date_trunc('month', now()))
        as requests_this_month,
      (select coalesce(sum(amount_inr), 0) from sd_b2b_billing b where b.client_id = c.id and b.status = 'paid')
        as paid_total_inr
    from sd_b2b_clients c
    limit greatest(1, least(p_limit, 1000))
  ) t;
$$;


create or replace function sd_b2b_client_get(p_id bigint) returns jsonb
language sql
stable
as $$
  select jsonb_build_object(
    'client', (select to_jsonb(c) from sd_b2b_clients c where c.id = p_id),
    'keys', (select coalesce(jsonb_agg(jsonb_build_object(
               'id', k.id, 'prefix', k.prefix, 'label', k.label, 'plan', k.plan,
               'monthly_limit', k.monthly_limit, 'rate_per_minute', k.rate_per_minute,
               'active', k.active, 'created_at', k.created_at, 'last_used_at', k.last_used_at)
               order by k.id desc), '[]'::jsonb)
             from sd_api_keys k where k.client_id = p_id),
    'recent_requests', (select coalesce(jsonb_agg(row_to_json(u)), '[]'::jsonb) from (
               select u.endpoint, u.ok, u.error, u.created_at, u.key_id
                 from sd_usage u join sd_api_keys k on k.id = u.key_id
                where k.client_id = p_id order by u.id desc limit 50) u),
    'billing', (select coalesce(jsonb_agg(row_to_json(b) order by b.id desc), '[]'::jsonb)
                  from sd_b2b_billing b where b.client_id = p_id),
    'notes', (select coalesce(jsonb_agg(row_to_json(n) order by n.id desc), '[]'::jsonb)
                from sd_crm_notes n where n.lead_kind = 'client' and n.lead_id = p_id)
  );
$$;


create or replace function sd_b2b_key_link(p_key_id bigint, p_client_id bigint, p_rate_per_minute int) returns jsonb
language plpgsql
as $$
declare
  n int;
begin
  update sd_api_keys set client_id = p_client_id, rate_per_minute = p_rate_per_minute where id = p_key_id;
  get diagnostics n = row_count;
  return jsonb_build_object('status', case when n > 0 then 'ok' else 'not_found' end);
end;
$$;


create or replace function sd_b2b_billing_add(
  p_client_id bigint, p_amount_inr numeric, p_reference text, p_status text, p_period text, p_note text
) returns jsonb
language plpgsql
as $$
declare
  v_id bigint;
begin
  insert into sd_b2b_billing (client_id, amount_inr, reference, status, period, note)
  values (p_client_id, p_amount_inr, p_reference, coalesce(p_status, 'pending'), p_period, p_note)
  returning id into v_id;
  return jsonb_build_object('status', 'ok', 'id', v_id);
end;
$$;


-- Admin: every order (all accounts), newest first, with the account's e-mail.
create or replace function sd_admin_orders(p_status text, p_limit int) returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_agg(row_to_json(t)), '[]'::jsonb) from (
    select o.order_id, o.user_id, i.value as email, o.plan_id, o.amount_paise, o.mode, o.status, o.method,
           o.failure_reason, o.created_at, o.updated_at, s.starts_at, s.ends_at
      from sd_orders o
      left join sd_identities i on i.user_id = o.user_id and i.kind = 'email'
      left join sd_subscriptions s on s.order_id = o.order_id
     where p_status is null or o.status = p_status
     order by o.created_at desc
     limit greatest(1, least(p_limit, 500))
  ) t;
$$;


-- Admin: the B2C side in numbers.
create or replace function sd_admin_overview() returns jsonb
language sql
stable
as $$
  select jsonb_build_object(
    'accounts', (select count(*) from sd_users),
    'accounts_last_7_days', (select count(*) from sd_users where created_at > now() - interval '7 days'),
    'active_subscriptions', (select count(distinct user_id) from sd_subscriptions where starts_at <= now() and ends_at > now()),
    'orders_paid', (select count(*) from sd_orders where status = 'paid'),
    'orders_failed', (select count(*) from sd_orders where status = 'failed'),
    'orders_pending', (select count(*) from sd_orders where status = 'created'),
    'revenue_paise', (select coalesce(sum(amount_paise), 0) from sd_orders where status = 'paid' and mode = 'live'),
    'test_revenue_paise', (select coalesce(sum(amount_paise), 0) from sd_orders where status = 'paid' and mode = 'test'),
    'reports_generated', (select count(*) from sd_feature_ledger where state = 'consumed'),
    'reports_today', (select count(*) from sd_feature_ledger where state = 'consumed' and created_at > date_trunc('day', now())),
    'open_leads', (select count(*) from sd_enquiries where lead_status in ('new', 'contacted', 'interested'))
                + (select count(*) from sd_meeting_bookings where lead_status in ('new', 'contacted', 'interested')),
    'b2b_clients', (select count(*) from sd_b2b_clients)
  );
$$;


-- =====================================================================
-- 5. ONLY THE SERVER MAY CALL THESE
-- =====================================================================
do $$
declare
  fn text;
begin
  for fn in
    select format('%I.%I(%s)', n.nspname, p.proname, pg_get_function_identity_arguments(p.oid))
      from pg_proc p join pg_namespace n on n.oid = p.pronamespace
     where n.nspname = 'public' and p.proname like 'sd\_%'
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

-- The views read the ledger with the owner's rights; keep them away from the public keys too.
do $$
declare
  v text;
begin
  foreach v in array array['sd_user_report_usage', 'sd_kundli_usage', 'sd_matchmaking_usage',
                           'sd_generated_reports']
  loop
    execute format('revoke all on %I from public', v);
    if exists (select 1 from pg_roles where rolname = 'anon') then
      execute format('revoke all on %I from anon', v);
    end if;
    if exists (select 1 from pg_roles where rolname = 'authenticated') then
      execute format('revoke all on %I from authenticated', v);
    end if;
  end loop;
end;
$$;
