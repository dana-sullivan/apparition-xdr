-- Weekly active devices. The week starts Monday, labeled as an ISO week.
-- A device counts once if it uploaded on any day of the week.
-- operating_msp_id is the partner covering the customer on the last active day of that week.
with device_days as (
    select * from {{ ref('int_apparition_device_days') }}
),

rolled as (
    select
        date_trunc('week', device_days.upload_date)::date as week_start,
        device_days.customer_id,
        count(distinct device_days.device_id) as active_devices,
        (array_agg(device_days.operating_msp_id order by device_days.upload_date desc))[1] as operating_msp_id
    from device_days
    group by 1, 2
)

select
    rolled.week_start::text || '|' || rolled.customer_id as customer_week_id,
    rolled.week_start,
    to_char(rolled.week_start, 'IYYY-"W"IW') as iso_week,
    rolled.customer_id,
    customers.name as customer_name,
    customers.industry,
    customers.region,
    customers.plan,
    rolled.operating_msp_id,
    msps.name as operating_msp_name,
    rolled.active_devices
from rolled
inner join {{ ref('stg_apparition_customers') }} as customers
    on customers.customer_id = rolled.customer_id
left join {{ ref('stg_apparition_msps') }} as msps
    on msps.msp_id = rolled.operating_msp_id
