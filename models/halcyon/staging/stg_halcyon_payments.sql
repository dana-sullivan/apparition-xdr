select
    payment_id,
    invoice_id,
    payment_date,
    amount,
    currency
from {{ source('halcyon_raw', 'payments') }}
