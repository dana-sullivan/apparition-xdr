select
    customer_id,
    contract_id,
    plan,
    base_retention_days,
    addon_retention_days,
    retention_days,
    hot_days,
    addon_usd_per_seat_month,
    allowance_gb_per_seat_day,
    overage_usd_per_gb
from {{ source('apparition_raw', 'datalake_entitlements') }}
