-- Sanatan Drishti - Stage 3, Loop 6: payments belong to an account.
--
-- Run ONCE in the Supabase SQL editor, AFTER docs/supabase_stage3.sql and
-- docs/supabase_stage3_usage.sql. Additive only (never drops or rewrites anything); safe to run again.
--
-- One row per paid Razorpay order, owned by the account that paid:
--
--   order_id        the Razorpay order (unique: recording the same payment twice changes nothing)
--   payment_id      the Razorpay payment, when known
--   user_id         the account that paid (the order was created for this account)
--   amount_paise    what was paid, in paise (the server's price, read back from Razorpay)
--   mode            test | live
--   paid_at         when we recorded the payment
--   expires_at      when the access it bought ends (paid_at + the pass length)
--   report_used_at  when the one complete report it bought was delivered (null = still available)
--
-- From these rows the account page shows its payment history, whether a paid unlock is active
-- (and until when) and whether a paid report is still waiting to be used.

create table if not exists sd_payments (
  id              bigint generated always as identity primary key,
  order_id        text        not null unique,
  payment_id      text,
  user_id         bigint      not null references sd_users (id),
  amount_paise    int         not null check (amount_paise > 0),
  currency        text        not null default 'INR',
  mode            text        not null default 'live' check (mode in ('test', 'live')),
  paid_at         timestamptz not null default now(),
  expires_at      timestamptz not null,
  report_used_at  timestamptz
);
create index if not exists sd_payments_user_idx on sd_payments (user_id, id desc);

alter table sd_payments enable row level security;      -- no policies: only the service key reads it


-- ---------------------------------------------------------------------
-- Record a payment for an account. Idempotent: the second call for the same order returns
-- the first row's state and changes nothing. An order already recorded for ANOTHER account is
-- refused (status "owner_mismatch"): one payment can only ever belong to one account.
-- ---------------------------------------------------------------------
create or replace function sd_payment_record(
  p_user_id bigint, p_order_id text, p_payment_id text, p_amount_paise int,
  p_mode text, p_valid_seconds int
) returns jsonb
language plpgsql
as $$
declare
  e sd_payments%rowtype;
begin
  select * into e from sd_payments where order_id = p_order_id for update;

  if found then
    if e.user_id <> p_user_id then
      return jsonb_build_object('status', 'owner_mismatch');
    end if;
    return jsonb_build_object('status', 'exists', 'expires_at', e.expires_at,
                              'report_used', e.report_used_at is not null);
  end if;

  insert into sd_payments (order_id, payment_id, user_id, amount_paise, mode, expires_at)
  values (p_order_id, p_payment_id, p_user_id, p_amount_paise,
          case when p_mode = 'test' then 'test' else 'live' end,
          now() + make_interval(secs => p_valid_seconds))
  returning * into e;

  return jsonb_build_object('status', 'recorded', 'expires_at', e.expires_at, 'report_used', false);
end;
$$;


-- ---------------------------------------------------------------------
-- The paid report of this order was delivered.
-- ---------------------------------------------------------------------
create or replace function sd_payment_mark_used(p_order_id text) returns jsonb
language plpgsql
as $$
declare
  n int;
begin
  update sd_payments set report_used_at = coalesce(report_used_at, now())
   where order_id = p_order_id;
  get diagnostics n = row_count;
  return jsonb_build_object('status', case when n > 0 then 'ok' else 'unknown' end);
end;
$$;


-- ---------------------------------------------------------------------
-- An account's payment history, newest first.
-- ---------------------------------------------------------------------
create or replace function sd_payment_history(p_user_id bigint, p_limit int default 20) returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_agg(row_to_json(t)), '[]'::jsonb) from (
    select order_id, payment_id, amount_paise, currency, mode, paid_at, expires_at,
           report_used_at is not null as report_used,
           (expires_at > now()) as active
      from sd_payments
     where user_id = p_user_id
     order by id desc
     limit greatest(1, least(p_limit, 100))
  ) t;
$$;


-- ---------------------------------------------------------------------
-- An account's plan status: is a paid unlock active, until when, and how many paid reports
-- are still waiting to be used.
-- ---------------------------------------------------------------------
create or replace function sd_payment_status(p_user_id bigint) returns jsonb
language sql
stable
as $$
  select jsonb_build_object(
    'premium_active', coalesce(bool_or(expires_at > now()), false),
    'premium_until',  max(expires_at) filter (where expires_at > now()),
    'paid_reports_available', count(*) filter (where expires_at > now() and report_used_at is null),
    'payments',       count(*),
    'total_paise',    coalesce(sum(amount_paise), 0)
  ) from sd_payments where user_id = p_user_id;
$$;
