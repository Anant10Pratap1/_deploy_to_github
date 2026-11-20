-- =====================================================================
-- Sanatan Drishti - Stage 5 admin (20-21 Nov 2026)
--
-- The views the owner needs to run the business, all read-only except the account status:
--   sd_admin_users(q, limit)              accounts: e-mail, status, joined, last seen, premium
--                                         until, reports generated
--   sd_admin_user_set_status(id, status)  suspend / reactivate an account; suspending signs it
--                                         out everywhere (sessions revoked)
--   sd_admin_business(days)               revenue (live and test kept apart), subscriptions,
--                                         reports generated and failed, model calls and tokens
--   sd_admin_failures(limit)              the latest failed generations (no personal data)
--
-- Safe to run more than once. No table changes: the token counts live in the existing
-- sd_feature_ledger.summary column (written by the server since this stage).
-- =====================================================================

create or replace function sd_admin_users(p_q text, p_limit int) returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_agg(row_to_json(x) order by x.id desc), '[]'::jsonb)
  from (
    select u.id,
           (select i.value from sd_identities i where i.user_id = u.id and i.kind = 'email' order by i.id limit 1) as email,
           u.status, u.created_at,
           (select max(s.last_seen_at) from sd_sessions s where s.user_id = u.id) as last_seen_at,
           (select max(b.ends_at) from sd_subscriptions b where b.user_id = u.id and b.ends_at > now()) as premium_until,
           (select count(*) from sd_feature_ledger l where l.user_id = u.id and l.state = 'consumed') as reports,
           (select max(l.created_at) from sd_feature_ledger l where l.user_id = u.id and l.state = 'consumed') as last_report_at,
           (select coalesce(sum(o.amount_paise), 0) from sd_orders o where o.user_id = u.id and o.status = 'paid' and o.mode = 'live') as paid_paise
      from sd_users u
     where p_q is null or p_q = ''
        or u.id::text = p_q
        or exists (select 1 from sd_identities i where i.user_id = u.id and i.value ilike '%' || p_q || '%')
     order by u.id desc
     limit greatest(1, least(coalesce(p_limit, 100), 500))
  ) x;
$$;


create or replace function sd_admin_user_set_status(p_user_id bigint, p_status text) returns jsonb
language plpgsql
as $$
declare
  v_old text;
begin
  if p_status not in ('active', 'suspended') then
    return jsonb_build_object('status', 'invalid');
  end if;
  select status into v_old from sd_users where id = p_user_id for update;
  if not found then
    return jsonb_build_object('status', 'not_found');
  end if;
  update sd_users set status = p_status where id = p_user_id;
  if p_status = 'suspended' then
    update sd_sessions set revoked = true where user_id = p_user_id and not revoked;
  end if;
  return jsonb_build_object('status', 'ok', 'user_id', p_user_id, 'from', v_old, 'to', p_status);
end;
$$;


create or replace function sd_admin_business(p_days int) returns jsonb
language sql
stable
as $$
  with span as (select now() - make_interval(days => greatest(1, least(coalesce(p_days, 30), 3650))) as since),
  led as (select l.* from sd_feature_ledger l, span where l.created_at >= span.since)
  select jsonb_build_object(
    'days', greatest(1, least(coalesce(p_days, 30), 3650)),
    'accounts', jsonb_build_object(
        'total', (select count(*) from sd_users),
        'new', (select count(*) from sd_users, span where created_at >= span.since),
        'suspended', (select count(*) from sd_users where status = 'suspended'),
        'active_subscriptions', (select count(distinct user_id) from sd_subscriptions where starts_at <= now() and ends_at > now())),
    'revenue', jsonb_build_object(
        'live_paise_period', (select coalesce(sum(amount_paise), 0) from sd_orders, span where status = 'paid' and mode = 'live' and updated_at >= span.since),
        'live_paise_all', (select coalesce(sum(amount_paise), 0) from sd_orders where status = 'paid' and mode = 'live'),
        'live_payments_period', (select count(*) from sd_orders, span where status = 'paid' and mode = 'live' and updated_at >= span.since),
        'test_paise_period', (select coalesce(sum(amount_paise), 0) from sd_orders, span where status = 'paid' and mode = 'test' and updated_at >= span.since),
        'failed_orders_period', (select count(*) from sd_orders, span where status = 'failed' and updated_at >= span.since)),
    'reports', jsonb_build_object(
        'generated', (select count(*) from led where state = 'consumed'),
        'failed', (select count(*) from led where state = 'refunded'),
        'by_type', (select coalesce(jsonb_agg(t order by t.generated desc), '[]'::jsonb) from (
            select report_type,
                   count(*) filter (where state = 'consumed') as generated,
                   count(*) filter (where state = 'refunded') as failed
              from led group by report_type) t)),
    'model', jsonb_build_object(
        'calls', (select count(*) from led where state = 'consumed' and summary ? 'model' and summary->>'model' is not null),
        'input_tokens', (select coalesce(sum((summary->>'input_tokens')::bigint), 0) from led
                          where state = 'consumed' and (summary->>'input_tokens') ~ '^[0-9]+$'),
        'output_tokens', (select coalesce(sum((summary->>'output_tokens')::bigint), 0) from led
                          where state = 'consumed' and (summary->>'output_tokens') ~ '^[0-9]+$'),
        'by_model', (select coalesce(jsonb_agg(m order by m.calls desc), '[]'::jsonb) from (
            select summary->>'model' as model, count(*) as calls,
                   coalesce(sum(case when (summary->>'input_tokens') ~ '^[0-9]+$' then (summary->>'input_tokens')::bigint end), 0) as input_tokens,
                   coalesce(sum(case when (summary->>'output_tokens') ~ '^[0-9]+$' then (summary->>'output_tokens')::bigint end), 0) as output_tokens
              from led where state = 'consumed' and summary->>'model' is not null
             group by summary->>'model') m),
        'api_key_calls', (select count(*) from sd_usage, span where created_at >= span.since and model is not null),
        'api_key_input_tokens', (select coalesce(sum(input_tokens), 0) from sd_usage, span where created_at >= span.since),
        'api_key_output_tokens', (select coalesce(sum(output_tokens), 0) from sd_usage, span where created_at >= span.since))
  );
$$;


create or replace function sd_admin_failures(p_limit int) returns jsonb
language sql
stable
as $$
  select coalesce(jsonb_agg(row_to_json(f) order by f.created_at desc), '[]'::jsonb)
  from (select id, user_id, report_type, created_at, finished_at
          from sd_feature_ledger where state = 'refunded'
         order by created_at desc limit greatest(1, least(coalesce(p_limit, 30), 200))) f;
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
       and p.proname in ('sd_admin_users', 'sd_admin_user_set_status', 'sd_admin_business', 'sd_admin_failures')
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
