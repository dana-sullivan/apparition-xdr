select
    usage_date,
    customer_id,
    retention_days,
    hot_days,
    gb_ingested,
    gb_hot,
    gb_cold,
    gb_stored,
    events,
    allowance_gb,
    overage_gb,
    ingest_cost,
    storage_cost,
    query_cost,
    egress_cost,
    overage_revenue
from {{ source('apparition_raw', 'datalake_storage_daily') }}
