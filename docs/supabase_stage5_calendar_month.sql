-- Stage 5 migration: subscriptions last one calendar month (UTC), not 30 days.
-- Safe to run more than once. Existing subscriptions and payments are not touched.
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

revoke all on function sd_subscription_activate(text, text, int, text, int, int) from public;
do $g$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    revoke all on function sd_subscription_activate(text, text, int, text, int, int) from anon; end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    revoke all on function sd_subscription_activate(text, text, int, text, int, int) from authenticated; end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    grant execute on function sd_subscription_activate(text, text, int, text, int, int) to service_role; end if;
end $g$;
notify pgrst, 'reload schema';
