-- Month by customer: COGS components, recognized revenue, and gross margin.
-- Recognized revenue is the sum of daily Apparition ARR / 365 plus lake overage
-- and retention add-on already stored on the storage meter. The MSP columns
-- are the billing and operating partners on the last day of the month in the
-- extract, so a partial final month still has a partner.
with ranked as (
    select
        daily.*,
        row_number() over (
            partition by date_trunc('month', daily.usage_date), daily.customer_id
            order by daily.usage_date desc
        ) as day_rank
    from {{ ref('mart_apparition_daily_cogs') }} as daily
)

select
    to_char(date_trunc('month', ranked.usage_date), 'YYYY-MM') || '|' || ranked.customer_id as customer_month_id,
    to_char(date_trunc('month', ranked.usage_date), 'YYYY-MM') as month,
    ranked.customer_id,
    max(customers.name) as customer_name,
    max(customers.industry) as industry,
    max(customers.region) as region,
    max(customers.plan) as plan,
    max(case when ranked.day_rank = 1 then ranked.operating_msp_id end) as operating_msp_id,
    max(case when ranked.day_rank = 1 then ranked.billing_msp_id end) as billing_msp_id,
    max(case when ranked.day_rank = 1 then ranked.billing_channel end) as billing_channel,
    count(*) as days,
    sum(ranked.devices_active) as device_days,
    round(sum(ranked.devices_active)::numeric / nullif(count(*), 0), 2) as avg_active_devices,
    sum(ranked.gb_ingested) as gb_ingested,
    sum(ranked.events) as events,
    sum(ranked.ingest_cost) as ingest_cost,
    sum(ranked.hot_storage_cost) as hot_storage_cost,
    sum(ranked.cold_storage_cost) as cold_storage_cost,
    sum(ranked.compute_cost) as compute_cost,
    sum(ranked.query_scan_cost) as query_scan_cost,
    sum(ranked.egress_cost) as egress_cost,
    sum(ranked.allocated_cost) as allocated_cost,
    sum(ranked.total_cogs) as total_cogs,
    sum(ranked.total_cogs_ex_egress) as total_cogs_ex_egress,
    round(sum(ranked.subscription_revenue), 2) as subscription_revenue,
    round(sum(ranked.usage_revenue), 2) as usage_revenue,
    round(sum(ranked.subscription_revenue) + sum(ranked.usage_revenue), 2) as recognized_revenue,
    round(sum(ranked.subscription_revenue) + sum(ranked.usage_revenue) - sum(ranked.total_cogs), 2) as gross_margin,
    case
        when round(sum(ranked.subscription_revenue) + sum(ranked.usage_revenue), 2) = 0 then null
        else round(
            (sum(ranked.subscription_revenue) + sum(ranked.usage_revenue) - sum(ranked.total_cogs))
            / nullif(sum(ranked.subscription_revenue) + sum(ranked.usage_revenue), 0),
            4
        )
    end as gross_margin_pct,
    case
        when round(sum(ranked.subscription_revenue) + sum(ranked.usage_revenue), 2) = 0 then null
        else round(
            (sum(ranked.subscription_revenue) + sum(ranked.usage_revenue) - sum(ranked.total_cogs_ex_egress))
            / nullif(sum(ranked.subscription_revenue) + sum(ranked.usage_revenue), 0),
            4
        )
    end as gross_margin_pct_ex_egress
from ranked
inner join {{ ref('stg_apparition_customers') }} as customers
    on customers.customer_id = ranked.customer_id
group by date_trunc('month', ranked.usage_date), ranked.customer_id
