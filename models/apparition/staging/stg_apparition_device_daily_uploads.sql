select
    upload_date,
    uploaded_at,
    customer_id,
    device_id,
    bytes_uploaded,
    event_count,
    sensor_version
from {{ source('apparition_raw', 'device_daily_uploads') }}
