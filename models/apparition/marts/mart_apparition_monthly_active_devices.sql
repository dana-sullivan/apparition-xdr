-- Monthly active devices. A device counts once in the calendar month if it
-- uploaded on any day. The last month of the extract is partial when the
-- window does not end on a month boundary.
with rolled as (
    select
        date_trunc('month', device_days.upload_date)::date as month_start,
        device_days.customer_id,
        count(distinct device_days.device_id) as active_devices,
        (array_agg(device_days.operating_msp_id order by device_days.upload_date desc))[1] as operating_msp_id
    from {{ ref('int_apparition_device_days') }} as device_days
    group by 1, 2
)

select
    to_char(rolled.month_start, 'YYYY-MM') || '|' || rolled.customer_id as customer_month_id,
    to_char(rolled.month_start, 'YYYY-MM') as month,
    rolled.month_start,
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
