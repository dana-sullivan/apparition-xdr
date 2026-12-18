-- Month-end Apparition ARR by customer, plus an opening balance on the day
-- before the first month. Lost logos stay in later months at zero so cohort
-- NRR keeps them in the base. The opening row is positive logos only.
with contracts as (
    select * from {{ ref('stg_apparition_contracts') }}
),

bounds as (
    select
        min(contracts.start_date) filter (where contracts.status <> 'in_negotiation') as first_start,
        (select max(uploads.upload_date) from {{ ref('stg_apparition_device_daily_uploads') }} as uploads) as as_of
    from contracts
),

month_ends as (
    select
        least(
            (date_trunc('month', series.gs) + interval '1 month' - interval '1 day')::date,
            bounds.as_of
        ) as snapshot_date,
        'month_end'::text as snapshot_role
    from bounds
    cross join generate_series(
        date_trunc('month', bounds.first_start),
        date_trunc('month', bounds.as_of),
        interval '1 month'
    ) as series (gs)
    where bounds.first_start is not null
        and bounds.as_of is not null
),

opening as (
    select
        (date_trunc('month', bounds.first_start)::date - 1) as snapshot_date,
        'opening'::text as snapshot_role
    from bounds
    where bounds.first_start is not null
),

on_date as (
    select
        wanted.snapshot_date,
        wanted.snapshot_role,
        arr.customer_id,
        arr.apparition_arr_usd as arr_usd
    from (
        select month_ends.snapshot_date, month_ends.snapshot_role from month_ends
        union all
        select opening.snapshot_date, opening.snapshot_role from opening
    ) as wanted
    inner join {{ ref('int_apparition_customer_arr_day') }} as arr
        on arr.usage_date = wanted.snapshot_date
        and arr.apparition_arr_usd > 0
),

first_seen as (
    select
        on_date.customer_id,
        min(on_date.snapshot_date) as first_date
    from on_date
    where on_date.snapshot_role = 'month_end'
    group by 1
),

filled_months as (
    select
        month_ends.snapshot_date,
        month_ends.snapshot_role,
        first_seen.customer_id,
        coalesce(on_date.arr_usd, 0)::numeric(14, 2) as arr_usd
    from month_ends
    inner join first_seen
        on first_seen.first_date <= month_ends.snapshot_date
    left join on_date
        on on_date.snapshot_date = month_ends.snapshot_date
        and on_date.customer_id = first_seen.customer_id
        and on_date.snapshot_role = 'month_end'
)

select
    on_date.snapshot_date,
    on_date.snapshot_role,
    on_date.customer_id,
    on_date.arr_usd
from on_date
where on_date.snapshot_role = 'opening'

union all

select
    filled_months.snapshot_date,
    filled_months.snapshot_role,
    filled_months.customer_id,
    filled_months.arr_usd
from filled_months
