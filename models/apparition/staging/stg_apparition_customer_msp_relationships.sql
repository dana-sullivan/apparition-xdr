select
    relationship_id,
    customer_id,
    msp_id,
    relationship_type,
    start_date,
    end_date,
    billing
from {{ source('apparition_raw', 'customer_msp_relationships') }}
