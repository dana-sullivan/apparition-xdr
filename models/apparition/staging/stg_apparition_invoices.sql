select
    invoice_id,
    contract_id,
    invoice_date,
    due_date,
    amount,
    currency,
    paid_date,
    status
from {{ source('apparition_raw', 'invoices') }}
