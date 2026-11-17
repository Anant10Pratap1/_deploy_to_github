-- Sanatan Drishti - Stage 3, Loop 4: free report allowance (registered users and guests).
--
-- Run ONCE in the Supabase SQL editor, AFTER docs/supabase_stage3.sql. Additive only
-- (never drops or rewrites anything); safe to run again.
--
-- One table is both the counter and the history. A row is one report request:
--
--   reserved  - the request was accepted and is being written (counts against the allowance)
--   consumed  - a usable report was delivered (counts)
--   refunded  - the request failed or only a chart came back (does NOT count)
--
-- A request takes its place in the allowance in ONE database call under a lock, so
-- two requests arriving at the same instant cannot both take the last place. A
-- reservation that is never finished (the server restarted mid-report) stops
-- counting after p_hold_seconds, so a crash can never use up someone's report.

create table if not exists sd_report_ledger (
  id                 bigint generated always as identity primary key,
  ref                text        not null unique,              -- unguessable public id
  owner_kind         text        not null check (owner_kind in ('user', 'guest')),
  owner_id           text        not null,                     -- user id, or a hash of the guest cookie
  user_id            bigint      references sd_users (id),
  idem_key           text        not null,                     -- the browser's retry key
  state              text        not null default 'reserved'
                     check (state in ('reserved', 'consumed', 'refunded')),
  outcome            text,                                     -- complete | partial | chart_only | failed | busy ...
  reserved_at        timestamptz not null default now(),
  finished_at        timestamptz,
  ip_hash            text,
  plan               text,
  language           text,
  label              text,                                     -- the name typed on the form, shortened
  sections_delivered int,
  model              text,
  unique (owner_kind, owner_id, idem_key)
);
create index if not exists sd_ledger_owner_idx on sd_report_ledger (owner_kind, owner_id, state);
create index if not exists sd_ledger_ip_idx    on sd_report_ledger (ip_hash, reserved_at)
  where owner_kind = 'guest';
create index if not exists sd_ledger_user_idx  on sd_report_ledger (user_id, id desc);

alter table sd_report_ledger enable row level security;


-- ---------------------------------------------------------------------
-- Take a place in the allowance.
--   ok         {"status":"ok","ref":..,"used":n,"limit":n}
--   exhausted  the owner has used all p_limit places
--   ip_limited a guest's network has started too many guest reports today
--   duplicate  the same retry key was already used: {"state":"consumed"|"reserved","ref":..}
-- ---------------------------------------------------------------------
create or replace function sd_report_reserve(
  p_owner_kind text, p_owner_id text, p_user_id bigint, p_idem text, p_ref text,
  p_limit int, p_ip_hash text, p_ip_limit int, p_hold_seconds int,
  p_plan text, p_language text, p_label text
) returns jsonb
language plpgsql
as $$
declare
  e        sd_report_ledger%rowtype;
  v_used   int;
  v_ip     int;
  v_ref    text;
begin
  perform pg_advisory_xact_lock(hashtext('usage:' || p_owner_kind || ':' || p_owner_id));

  select * into e from sd_report_ledger
   where owner_kind = p_owner_kind and owner_id = p_owner_id and idem_key = p_idem;

  if found then
    if e.state = 'consumed' then
      return jsonb_build_object('status', 'duplicate', 'state', 'consumed', 'ref', e.ref);
    end if;
    if e.state = 'reserved' and e.reserved_at > now() - make_interval(secs => p_hold_seconds) then
      return jsonb_build_object('status', 'duplicate', 'state', 'reserved', 'ref', e.ref);
    end if;
    -- refunded, or a reservation nobody finished: this retry may try again
  end if;

  select count(*) into v_used
    from sd_report_ledger
   where owner_kind = p_owner_kind and owner_id = p_owner_id
     and id <> coalesce(e.id, 0)
     and (state = 'consumed'
          or (state = 'reserved' and reserved_at > now() - make_interval(secs => p_hold_seconds)));

  if v_used >= p_limit then
    return jsonb_build_object('status', 'exhausted', 'used', v_used, 'limit', p_limit);
  end if;

  if p_owner_kind = 'guest' and p_ip_limit > 0 and p_ip_hash is not null then
    perform pg_advisory_xact_lock(hashtext('usage-ip:' || p_ip_hash));
    select count(*) into v_ip
      from sd_report_ledger
     where owner_kind = 'guest' and ip_hash = p_ip_hash
       and reserved_at > now() - interval '24 hours'
       and id <> coalesce(e.id, 0)
       and (state = 'consumed'
            or (state = 'reserved' and reserved_at > now() - make_interval(secs => p_hold_seconds)));
    if v_ip >= p_ip_limit then
      return jsonb_build_object('status', 'ip_limited');
    end if;
  end if;

  if e.id is not null then
    update sd_report_ledger
       set state = 'reserved', outcome = null, finished_at = null, reserved_at = now(),
           ip_hash = p_ip_hash, plan = p_plan, language = p_language, label = p_label
     where id = e.id
     returning ref into v_ref;
  else
    insert into sd_report_ledger (ref, owner_kind, owner_id, user_id, idem_key, ip_hash,
                                  plan, language, label)
    values (p_ref, p_owner_kind, p_owner_id, p_user_id, p_idem, p_ip_hash,
            p_plan, p_language, p_label)
    returning ref into v_ref;
  end if;

  return jsonb_build_object('status', 'ok', 'ref', v_ref, 'used', v_used + 1, 'limit', p_limit);
end;
$$;


-- A usable report was delivered: the place is used for good.
create or replace function sd_report_commit(
  p_ref text, p_outcome text, p_sections int, p_model text
) returns jsonb
language plpgsql
as $$
declare
  v_count int;
begin
  update sd_report_ledger
     set state = 'consumed', outcome = p_outcome, finished_at = now(),
         sections_delivered = p_sections, model = p_model
   where ref = p_ref and state = 'reserved';
  get diagnostics v_count = row_count;
  return jsonb_build_object('status', case when v_count = 1 then 'ok' else 'not_reserved' end);
end;
$$;


-- The request failed or gave no usable reading: the place is given back.
create or replace function sd_report_refund(p_ref text, p_outcome text) returns jsonb
language plpgsql
as $$
declare
  v_count int;
begin
  update sd_report_ledger
     set state = 'refunded', outcome = p_outcome, finished_at = now()
   where ref = p_ref and state = 'reserved';
  get diagnostics v_count = row_count;
  return jsonb_build_object('status', case when v_count = 1 then 'ok' else 'not_reserved' end);
end;
$$;


-- How much of the allowance has been used.
create or replace function sd_usage_summary(
  p_owner_kind text, p_owner_id text, p_limit int, p_hold_seconds int
) returns jsonb
language plpgsql
as $$
declare
  v_used int;
begin
  select count(*) into v_used
    from sd_report_ledger
   where owner_kind = p_owner_kind and owner_id = p_owner_id
     and (state = 'consumed'
          or (state = 'reserved' and reserved_at > now() - make_interval(secs => p_hold_seconds)));
  return jsonb_build_object('used', v_used, 'limit', p_limit,
                            'remaining', greatest(p_limit - v_used, 0));
end;
$$;


-- A user's own report history, newest first. Only that user's rows.
create or replace function sd_report_history(p_user_id bigint, p_limit int) returns jsonb
language sql
as $$
  select coalesce(jsonb_agg(row_to_json(t)::jsonb order by t.id desc), '[]'::jsonb)
    from (
      select id, ref, state, outcome, reserved_at as at, label, language, plan,
             sections_delivered as sections
        from sd_report_ledger
       where user_id = p_user_id and owner_kind = 'user'
         and state in ('consumed', 'refunded')
       order by id desc
       limit least(greatest(p_limit, 1), 100)
    ) t;
$$;


-- Housekeeping: reservations that were never finished and are long past their hold.
create or replace function sd_usage_cleanup(p_hold_seconds int) returns jsonb
language plpgsql
as $$
declare
  v_count int;
begin
  update sd_report_ledger
     set state = 'refunded', outcome = 'abandoned', finished_at = now()
   where state = 'reserved' and reserved_at < now() - make_interval(secs => p_hold_seconds * 4);
  get diagnostics v_count = row_count;
  return jsonb_build_object('abandoned', v_count);
end;
$$;


do $$
declare
  fn text;
begin
  for fn in
    select format('%I.%I(%s)', n.nspname, p.proname, pg_get_function_identity_arguments(p.oid))
      from pg_proc p join pg_namespace n on n.oid = p.pronamespace
     where n.nspname = 'public'
       and p.proname in ('sd_report_reserve', 'sd_report_commit', 'sd_report_refund',
                         'sd_usage_summary', 'sd_report_history', 'sd_usage_cleanup')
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
