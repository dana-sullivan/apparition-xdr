-- Meters for one customer-day. Retained hot and cold gigabytes already
-- reflect plan retention plus paid add-ons. Scan gigabytes are weighted by
-- the storage tier before the query rate is applied.
with active as (
    select
        device_days.upload_date as usage_date,
        device_days.customer_id,
        count(distinct device_days.device_id) as devices_active
    from {{ ref('int_apparition_device_days') }} as device_days
    group by 1, 2
),

transfer_day as (
    select
        left(transfers.bucket_start, 10)::date as usage_date,
        transfers.customer_id,
        sum(case when transfers.direction = 'egress' then transfers.gb else 0 end) as egress_gb,
        sum(
            case
                when transfers.direction = 'egress' then transfers.scanned_gb * case transfers.storage_tier
                    when 'hot' then rates.query_tier_hot
                    when 'warm' then rates.query_tier_warm
                    when 'cold' then rates.query_tier_cold
                    when 'archive' then rates.query_tier_archive
                    else 1
                end
                else 0
            end
        ) as weighted_scanned_gb
    from {{ ref('stg_apparition_datalake_transfers') }} as transfers
    cross join {{ ref('int_apparition_rates') }} as rates
    group by 1, 2
)

select
    storage.usage_date,
    storage.customer_id,
    coalesce(active.devices_active, 0) as devices_active,
    storage.gb_ingested,
    storage.events,
    storage.gb_hot,
    storage.gb_cold,
    storage.overage_revenue,
    coalesce(transfer_day.weighted_scanned_gb, 0) as weighted_scanned_gb,
    coalesce(transfer_day.egress_gb, 0) as egress_gb
from {{ ref('stg_apparition_datalake_storage_daily') }} as storage
left join active
    on active.usage_date = storage.usage_date
    and active.customer_id = storage.customer_id
left join transfer_day
    on transfer_day.usage_date = storage.usage_date
    and transfer_day.customer_id = storage.customer_id
