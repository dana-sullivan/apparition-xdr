-- The cent-rounded components are the total. A drift here means a component
-- was added to the mart and not to total_cogs.
select
    customer_day_id,
    total_cogs,
    ingest_cost,
    hot_storage_cost,
    cold_storage_cost,
    compute_cost,
    query_scan_cost,
    egress_cost,
    allocated_cost
from {{ ref('mart_apparition_daily_cogs') }}
where abs(
    total_cogs
    - (
        ingest_cost
        + hot_storage_cost
        + cold_storage_cost
        + compute_cost
        + query_scan_cost
        + egress_cost
        + allocated_cost
    )
) > 0.02
