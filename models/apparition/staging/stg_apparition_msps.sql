select
    msp_id,
    name,
    msp_type,
    region,
    country,
    city,
    employee_count,
    services,
    partner_tier,
    signup_date,
    description
from {{ source('apparition_raw', 'msps') }}
