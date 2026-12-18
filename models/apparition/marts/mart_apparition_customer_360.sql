-- One row per customer joining identity, the latest usage window, the current
-- contract, and margin on the latest complete month (or the open month when
-- the extract has not yet covered a full prior month).
with as_of as (
    select max(daily.upload_date) as as_of_date
    from {{ ref('mart_apparition_daily_active_devices') }} as daily
),

last_day as (
    select
        daily.customer_id,
        daily.active_devices as last_day_active_devices,
        daily.operating_msp_id,
        daily.operating_msp_name
    from {{ ref('mart_apparition_daily_active_devices') }} as daily
    cross join as_of
    where daily.upload_date = as_of.as_of_date
),

latest_complete_month as (
    select case
        when date_trunc('month', as_of.as_of_date) = as_of.as_of_date
            then to_char(as_of.as_of_date, 'YYYY-MM')
        else to_char((date_trunc('month', as_of.as_of_date) - interval '1 day')::date, 'YYYY-MM')
    end as month
    from as_of
),

margin as (
    select monthly.*
    from {{ ref('mart_apparition_monthly_margin') }} as monthly
    inner join latest_complete_month
        on monthly.month = latest_complete_month.month
),

open_late as (
    select
        contracts.buyer as customer_id,
        count(*) as open_late_invoices
    from {{ ref('stg_apparition_invoices') }} as invoices
    inner join {{ ref('stg_apparition_contracts') }} as contracts
        on contracts.contract_id = invoices.contract_id
    where invoices.status = 'late'
        and invoices.paid_date is null
    group by 1
)

select
    customers.customer_id,
    customers.name as customer_name,
    customers.industry,
    customers.region,
    customers.country,
    customers.plan,
    customers.status,
    customers.employee_count,
    customers.signup_date,
    customers.churned_date,
    coalesce(last_day.operating_msp_id, margin.operating_msp_id) as operating_msp_id,
    last_day.operating_msp_name,
    arr.billing_msp_id,
    arr.contract_id,
    arr.contract_type,
    arr.seller as contract_seller,
    arr.licensed_seats,
    arr.contract_arr_usd,
    arr.contract_mrr_usd,
    arr.apparition_arr_usd,
    arr.apparition_mrr_usd,
    coalesce(last_day.last_day_active_devices, 0) as last_day_active_devices,
    coalesce(utilization.active_devices, 0) as peak_active_devices_28d,
    utilization.utilization,
    utilization.position as utilization_position,
    margin.month as margin_month,
    margin.recognized_revenue,
    margin.total_cogs,
    margin.gross_margin,
    margin.gross_margin_pct,
    coalesce(open_late.open_late_invoices, 0) as open_late_invoices,
    case
        when customers.status = 'churned' then 'churned'
        when utilization.position = 'over' then 'over_deployed'
        when margin.gross_margin_pct < 0 then 'unprofitable'
        when utilization.position = 'shelfware' then 'shelfware'
        else 'healthy'
    end as health_flag
from {{ ref('stg_apparition_customers') }} as customers
left join last_day
    on last_day.customer_id = customers.customer_id
left join {{ ref('mart_apparition_customer_arr') }} as arr
    on arr.customer_id = customers.customer_id
left join {{ ref('mart_apparition_license_utilization') }} as utilization
    on utilization.entity_level = 'customer'
    and utilization.customer_id = customers.customer_id
left join margin
    on margin.customer_id = customers.customer_id
left join open_late
    on open_late.customer_id = customers.customer_id
