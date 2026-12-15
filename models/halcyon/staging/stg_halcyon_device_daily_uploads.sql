select
    upload_date,
    uploaded_at,
    customer_id,
    device_id,
    bytes_uploaded,
    event_count,
    sensor_version
from {{ source('halcyon_raw', 'device_daily_uploads') }}
