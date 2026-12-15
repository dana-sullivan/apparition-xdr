select
    source_id,
    customer_id,
    source_type,
    name,
    description
from {{ source('halcyon_raw', 'datalake_sources') }}
