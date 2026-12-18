-- Cohort NRR. The cohort is the first month a customer had Apparition ARR.
-- Later months keep lost logos in the base at zero.
with history as (
    select
        snapshots.snapshot_date,
        snapshots.customer_id,
        snapshots.arr_usd
    from {{ ref('int_apparition_arr_snapshot') }} as snapshots
    where snapshots.snapshot_role = 'month_end'
),

firsts as (
    select
        history.customer_id,
        min(history.snapshot_date) as cohort_date
    from history
    where history.arr_usd > 0
    group by 1
),

base as (
    select
        firsts.cohort_date,
        sum(history.arr_usd) as base_arr,
        count(*) as logos
    from firsts
    inner join history
        on history.customer_id = firsts.customer_id
        and history.snapshot_date = firsts.cohort_date
    group by 1
)

select
    to_char(firsts.cohort_date, 'YYYY-MM') as cohort_month,
    to_char(history.snapshot_date, 'YYYY-MM') as month,
    base.logos,
    base.base_arr::numeric(14, 2) as base_arr,
    sum(history.arr_usd)::numeric(14, 2) as arr_usd,
    round(sum(history.arr_usd) / nullif(base.base_arr, 0), 4) as nrr
from firsts
inner join base
    on base.cohort_date = firsts.cohort_date
inner join history
    on history.customer_id = firsts.customer_id
    and history.snapshot_date >= firsts.cohort_date
group by
    firsts.cohort_date,
    history.snapshot_date,
    base.logos,
    base.base_arr
