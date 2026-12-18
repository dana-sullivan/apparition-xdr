-- Peak daily active devices over the trailing 28 days, divided by current
-- licensed seats. Customer rows use the active direct or msp_customer contract.
-- MSP pool rows compare the sum of those customers' peaks with the wholesale
-- commit. The book row uses Apparition-sold seats (direct plus wholesale), which
-- is the denominator behind the app's overall utilization.
with as_of as (
    select max(device_days.upload_date) as as_of_date
    from {{ ref('int_apparition_device_days') }} as device_days
),

daily as (
    select
        device_days.upload_date,
        device_days.customer_id,
        count(distinct device_days.device_id) as active_devices
    from {{ ref('int_apparition_device_days') }} as device_days
    cross join as_of
    where device_days.upload_date >= as_of.as_of_date - 27
        and device_days.upload_date <= as_of.as_of_date
    group by 1, 2
),

peaks as (
    select
        daily.customer_id,
        max(daily.active_devices) as peak_active_devices
    from daily
    group by 1
),

entitled as (
    select distinct on (contracts.buyer)
        contracts.buyer as customer_id,
        contracts.contract_id,
        contracts.contract_type,
        contracts.seller,
        contracts.licensed_seats
    from {{ ref('stg_apparition_contracts') }} as contracts
    where contracts.status = 'active'
        and contracts.contract_type in ('direct', 'msp_customer')
    order by contracts.buyer, contracts.start_date desc
),

customers as (
    select
        'customer'::text as entity_level,
        entitled.customer_id as entity_id,
        entitled.customer_id,
        entitled.seller as msp_id,
        entitled.contract_id,
        entitled.contract_type,
        coalesce(peaks.peak_active_devices, 0) as active_devices,
        entitled.licensed_seats
    from entitled
    left join peaks
        on peaks.customer_id = entitled.customer_id
),

pools as (
    select
        'msp_pool'::text as entity_level,
        contracts.buyer as entity_id,
        null::text as customer_id,
        contracts.buyer as msp_id,
        contracts.contract_id,
        contracts.contract_type,
        coalesce(sum(customers.active_devices) filter (
            where customers.msp_id = contracts.buyer
                and customers.contract_type = 'msp_customer'
        ), 0) as active_devices,
        contracts.licensed_seats
    from {{ ref('stg_apparition_contracts') }} as contracts
    left join customers
        on customers.msp_id = contracts.buyer
        and customers.contract_type = 'msp_customer'
    where contracts.status = 'active'
        and contracts.contract_type = 'msp_partner'
    group by
        contracts.buyer,
        contracts.contract_id,
        contracts.contract_type,
        contracts.licensed_seats
),

book as (
    select
        'book'::text as entity_level,
        'apparition'::text as entity_id,
        null::text as customer_id,
        null::text as msp_id,
        null::text as contract_id,
        null::text as contract_type,
        coalesce(sum(customers.active_devices), 0) as active_devices,
        book_arr.apparition_licensed_seats as licensed_seats
    from {{ ref('int_apparition_book_arr') }} as book_arr
    left join customers on true
    group by book_arr.apparition_licensed_seats
),

combined as (
    select * from customers
    union all
    select * from pools
    union all
    select * from book
)

select
    combined.entity_level || '|' || combined.entity_id as utilization_id,
    as_of.as_of_date,
    as_of.as_of_date - 27 as window_start,
    combined.entity_level,
    combined.entity_id,
    combined.customer_id,
    combined.msp_id,
    combined.contract_id,
    combined.contract_type,
    combined.active_devices,
    combined.licensed_seats,
    round(combined.active_devices::numeric / nullif(combined.licensed_seats, 0), 4) as utilization,
    case
        when combined.licensed_seats is null or combined.licensed_seats = 0 then null
        when combined.active_devices::numeric / combined.licensed_seats > 1 then 'over'
        when combined.active_devices::numeric / combined.licensed_seats < 0.85 then 'shelfware'
        else 'within'
    end as position
from combined
cross join as_of
