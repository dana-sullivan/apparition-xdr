-- Customer-day COGS and the subscription ARR used to recognize revenue.
-- Days with no upload and no in-force Apparition ARR are omitted, matching the
-- simulator, which does not keep a storage charge for a fully dark tenant.
with operating as (
    select
        device_days.upload_date,
        device_days.customer_id,
        max(device_days.operating_msp_id) as operating_msp_id
    from {{ ref('int_apparition_device_days') }} as device_days
    group by 1, 2
)

select
    cogs.usage_date::text || '|' || cogs.customer_id as customer_day_id,
    cogs.usage_date,
    cogs.customer_id,
    customers.industry,
    customers.region,
    customers.plan,
    operating.operating_msp_id,
    arr.billing_msp_id,
    case when arr.billing_msp_id is null then 'direct' else 'msp' end as billing_channel,
    cogs.devices_active,
    meters.gb_ingested,
    meters.gb_hot,
    meters.gb_cold,
    meters.events,
    cogs.ingest_cost,
    cogs.hot_storage_cost,
    cogs.cold_storage_cost,
    cogs.compute_cost,
    cogs.query_scan_cost,
    cogs.egress_cost,
    cogs.allocated_cost,
    cogs.total_cogs,
    (cogs.total_cogs - cogs.egress_cost) as total_cogs_ex_egress,
    coalesce(arr.apparition_arr_unrounded, 0) as apparition_arr_unrounded,
    coalesce(arr.apparition_arr_unrounded, 0) / rates.year_days as subscription_revenue,
    coalesce(meters.overage_revenue, 0) as usage_revenue
from {{ ref('int_apparition_cogs_components') }} as cogs
inner join {{ ref('int_apparition_customer_day_meters') }} as meters
    on meters.usage_date = cogs.usage_date
    and meters.customer_id = cogs.customer_id
inner join {{ ref('stg_apparition_customers') }} as customers
    on customers.customer_id = cogs.customer_id
cross join {{ ref('int_apparition_rates') }} as rates
left join {{ ref('int_apparition_customer_arr_day') }} as arr
    on arr.usage_date = cogs.usage_date
    and arr.customer_id = cogs.customer_id
left join operating
    on operating.upload_date = cogs.usage_date
    and operating.customer_id = cogs.customer_id
where cogs.devices_active > 0
    or coalesce(arr.apparition_arr_unrounded, 0) > 0
