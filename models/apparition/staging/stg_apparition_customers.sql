select
    customer_id,
    name,
    industry,
    region,
    country,
    city,
    employee_count,
    plan,
    signup_date,
    status,
    churned_date,
    description,
    device_count
from {{ source('apparition_raw', 'customers') }}
