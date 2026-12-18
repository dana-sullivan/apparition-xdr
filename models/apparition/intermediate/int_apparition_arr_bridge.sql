-- Point-in-time ARR bridge. Each month-end is compared with the previous
-- snapshot (the opening day, then the prior month-end).
-- NRR keeps expansion. GRR does not. A logo that returns from zero is new,
-- not expansion. Both ratios are null when starting ARR is zero.
with snapshots as (
    select * from {{ ref('int_apparition_arr_snapshot') }}
),

dates as (
    select distinct
        snapshots.snapshot_date,
        snapshots.snapshot_role
    from snapshots
),

ordered as (
    select
        dates.snapshot_date,
        dates.snapshot_role,
        lag(dates.snapshot_date) over (order by dates.snapshot_date) as prev_date
    from dates
),

pairs as (
    select
        ordered.snapshot_date,
        ordered.prev_date
    from ordered
    where ordered.snapshot_role = 'month_end'
        and ordered.prev_date is not null
),

customers as (
    select
        pairs.snapshot_date,
        pairs.prev_date,
        snapshots.customer_id
    from pairs
    inner join snapshots
        on snapshots.snapshot_date = pairs.snapshot_date
        or snapshots.snapshot_date = pairs.prev_date
    group by 1, 2, 3
),

compared as (
    select
        customers.snapshot_date,
        customers.customer_id,
        coalesce(previous.arr_usd, 0) as before_arr,
        coalesce(current_row.arr_usd, 0) as after_arr
    from customers
    left join snapshots as previous
        on previous.snapshot_date = customers.prev_date
        and previous.customer_id = customers.customer_id
    left join snapshots as current_row
        on current_row.snapshot_date = customers.snapshot_date
        and current_row.customer_id = customers.customer_id
),

bridged as (
    select
        compared.snapshot_date,
        sum(compared.before_arr) filter (where compared.before_arr > 0) as starting_arr,
        sum(compared.after_arr) filter (where compared.before_arr = 0 and compared.after_arr > 0) as new_arr,
        sum(compared.after_arr - compared.before_arr) filter (
            where compared.before_arr > 0 and compared.after_arr > compared.before_arr
        ) as expansion_arr,
        sum(compared.before_arr - compared.after_arr) filter (
            where compared.before_arr > 0 and compared.after_arr > 0 and compared.after_arr < compared.before_arr
        ) as contraction_arr,
        sum(compared.before_arr) filter (where compared.before_arr > 0 and compared.after_arr = 0) as churned_arr,
        count(*) filter (where compared.before_arr > 0) as starting_logos,
        count(*) filter (where compared.before_arr = 0 and compared.after_arr > 0) as new_logos,
        count(*) filter (where compared.before_arr > 0 and compared.after_arr = 0) as churned_logos,
        count(*) filter (where compared.after_arr > 0) as ending_logos
    from compared
    group by 1
)

select
    to_char(bridged.snapshot_date, 'YYYY-MM') as month,
    coalesce(bridged.starting_arr, 0)::numeric(14, 2) as starting_arr,
    coalesce(bridged.new_arr, 0)::numeric(14, 2) as new_arr,
    coalesce(bridged.expansion_arr, 0)::numeric(14, 2) as expansion_arr,
    coalesce(bridged.contraction_arr, 0)::numeric(14, 2) as contraction_arr,
    coalesce(bridged.churned_arr, 0)::numeric(14, 2) as churned_arr,
    (
        coalesce(bridged.starting_arr, 0)
        + coalesce(bridged.new_arr, 0)
        + coalesce(bridged.expansion_arr, 0)
        - coalesce(bridged.contraction_arr, 0)
        - coalesce(bridged.churned_arr, 0)
    )::numeric(14, 2) as ending_arr,
    case
        when coalesce(bridged.starting_arr, 0) = 0 then null
        else round(
            (
                coalesce(bridged.starting_arr, 0)
                + coalesce(bridged.expansion_arr, 0)
                - coalesce(bridged.contraction_arr, 0)
                - coalesce(bridged.churned_arr, 0)
            ) / bridged.starting_arr,
            4
        )
    end as nrr,
    case
        when coalesce(bridged.starting_arr, 0) = 0 then null
        else round(
            (
                coalesce(bridged.starting_arr, 0)
                - coalesce(bridged.contraction_arr, 0)
                - coalesce(bridged.churned_arr, 0)
            ) / bridged.starting_arr,
            4
        )
    end as grr,
    bridged.starting_logos,
    bridged.new_logos,
    bridged.churned_logos,
    bridged.ending_logos,
    case
        when bridged.starting_logos = 0 then null
        else round(bridged.churned_logos::numeric / bridged.starting_logos, 4)
    end as logo_churn
from bridged
