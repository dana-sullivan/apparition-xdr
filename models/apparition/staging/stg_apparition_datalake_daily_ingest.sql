select
    usage_date,
    customer_id,
    source_type,
    gb_ingested,
    events
from {{ source('apparition_raw', 'datalake_daily_ingest') }}
