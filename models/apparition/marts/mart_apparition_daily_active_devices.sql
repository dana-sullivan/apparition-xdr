-- One row per customer per day with at least one uploading device.
-- Summing active_devices across customers is the company DAD: a device belongs
-- to one customer. Industry, region, and operating MSP are dimensions on the row.
with coverage as (
    select
        device_days.upload_date,
        device_days.customer_id,
        max(device_days.operating_msp_id) as operating_msp_id,
        count(distinct device_days.device_id) as active_devices
    from {{ ref('int_apparition_device_days') }} as device_days
    group by 1, 2
)

select
    coverage.upload_date::text || '|' || coverage.customer_id as customer_day_id,
    coverage.upload_date,
    extract(isodow from coverage.upload_date) < 6 as is_weekday,
    coverage.customer_id,
    customers.name as customer_name,
    customers.industry,
    customers.region,
    customers.country,
    customers.plan,
    customers.status as customer_status,
    coverage.operating_msp_id,
    msps.name as operating_msp_name,
    coverage.active_devices
from coverage
inner join {{ ref('stg_apparition_customers') }} as customers
    on customers.customer_id = coverage.customer_id
left join {{ ref('stg_apparition_msps') }} as msps
    on msps.msp_id = coverage.operating_msp_id
