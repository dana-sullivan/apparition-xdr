select
    device_id,
    customer_id,
    hostname,
    os,
    form_factor,
    sensor_version,
    status,
    enrolled_at,
    decommissioned_at,
    first_seen,
    last_seen
from {{ source('apparition_raw', 'devices') }}
