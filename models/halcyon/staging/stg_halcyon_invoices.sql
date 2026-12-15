select
    invoice_id,
    contract_id,
    invoice_date,
    due_date,
    amount,
    currency,
    paid_date,
    status
from {{ source('halcyon_raw', 'invoices') }}
