select
    change_id,
    contract_id,
    effective_date,
    seats_before,
    seats_after,
    reason
from {{ source('halcyon_raw', 'contract_seat_changes') }}
