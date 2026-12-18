select
    source_id,
    customer_id,
    source_type,
    name,
    description
from {{ source('apparition_raw', 'datalake_sources') }}
