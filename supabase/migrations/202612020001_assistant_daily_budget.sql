-- Durable daily usage limits for the platform-funded Got-pdf assistant.
-- Apply once in the Supabase SQL Editor before deploying the matching backend.

create table if not exists public.assistant_daily_usage (
    usage_date date not null,
    user_id uuid not null references auth.users(id) on delete cascade,
    request_count integer not null default 0 check (request_count >= 0),
    primary key (usage_date, user_id)
);

create table if not exists public.assistant_daily_totals (
    usage_date date primary key,
    request_count integer not null default 0 check (request_count >= 0)
);

alter table public.assistant_daily_usage enable row level security;
alter table public.assistant_daily_totals enable row level security;
revoke all on public.assistant_daily_usage from anon, authenticated;
revoke all on public.assistant_daily_totals from anon, authenticated;

create or replace function public.consume_assistant_daily_budget(
    p_user_daily_limit integer default 10,
    p_global_daily_limit integer default 50
)
returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_user_id uuid := auth.uid();
    v_day date := (now() at time zone 'utc')::date;
    v_user_count integer;
    v_total_count integer;
begin
    if v_user_id is null then
        raise exception 'AUTH_REQUIRED' using errcode = '42501';
    end if;

    delete from public.assistant_daily_usage where usage_date < v_day - 30;
    delete from public.assistant_daily_totals where usage_date < v_day - 30;

    insert into public.assistant_daily_totals (usage_date, request_count)
    values (v_day, 0)
    on conflict (usage_date) do nothing;

    -- Serialize all reservations for the day so the global cap cannot be exceeded
    -- by simultaneous requests from different accounts.
    select request_count into v_total_count
    from public.assistant_daily_totals
    where usage_date = v_day
    for update;

    select request_count into v_user_count
    from public.assistant_daily_usage
    where usage_date = v_day and user_id = v_user_id;

    if coalesce(v_user_count, 0) >= greatest(coalesce(p_user_daily_limit, 10), 1) then
        raise exception 'USER_LIMIT' using errcode = 'P0001';
    end if;

    if v_total_count >= greatest(coalesce(p_global_daily_limit, 100), 1) then
        raise exception 'GLOBAL_LIMIT' using errcode = 'P0001';
    end if;

    insert into public.assistant_daily_usage (usage_date, user_id, request_count)
    values (v_day, v_user_id, 1)
    on conflict (usage_date, user_id)
    do update set request_count = public.assistant_daily_usage.request_count + 1;

    update public.assistant_daily_totals
    set request_count = request_count + 1
    where usage_date = v_day;

    return true;
end;
$$;

revoke all on function public.consume_assistant_daily_budget(integer, integer) from public, anon;
grant execute on function public.consume_assistant_daily_budget(integer, integer) to authenticated;
