-- One row for the extract: the numbers Dana sanity-checks against the app.
-- last_day_active_devices follows the calendar end of the extract, which is
-- low on a weekend. latest_weekday_active_devices is the comparison point
-- for the app's ~18.8k weekday figure. Gross margin covers the whole extract.
with daily as (
    select
        daily.upload_date,
        daily.is_weekday,
        sum(daily.active_devices) as active_devices
    from {{ ref('mart_apparition_daily_active_devices') }} as daily
    group by 1, 2
),

bounds as (
    select
        max(daily.upload_date) as as_of_date,
        max(daily.upload_date) filter (where daily.is_weekday) as latest_weekday
    from daily
),

margin as (
    select
        sum(monthly.recognized_revenue) as recognized_revenue,
        sum(monthly.total_cogs) as total_cogs,
        sum(monthly.total_cogs_ex_egress) as total_cogs_ex_egress,
        sum(monthly.egress_cost) as egress_cost
    from {{ ref('mart_apparition_monthly_margin') }} as monthly
)

select
    bounds.as_of_date,
    bounds.latest_weekday,
    (select daily.active_devices from daily where daily.upload_date = bounds.as_of_date) as last_day_active_devices,
    (select daily.active_devices from daily where daily.upload_date = bounds.latest_weekday) as latest_weekday_active_devices,
    book.apparition_arr_usd,
    round(book.apparition_arr_usd / 12, 2) as apparition_mrr_usd,
    book.resale_arr_usd,
    utilization.licensed_seats,
    utilization.active_devices as peak_active_devices_28d,
    utilization.utilization,
    margin.recognized_revenue,
    margin.total_cogs,
    margin.egress_cost,
    margin.total_cogs_ex_egress,
    round(margin.recognized_revenue - margin.total_cogs, 2) as gross_margin,
    round(
        (margin.recognized_revenue - margin.total_cogs) / nullif(margin.recognized_revenue, 0),
        4
    ) as gross_margin_pct,
    round(
        (margin.recognized_revenue - margin.total_cogs_ex_egress) / nullif(margin.recognized_revenue, 0),
        4
    ) as gross_margin_pct_ex_egress
from bounds
cross join {{ ref('int_apparition_book_arr') }} as book
cross join margin
inner join {{ ref('mart_apparition_license_utilization') }} as utilization
    on utilization.entity_level = 'book'
