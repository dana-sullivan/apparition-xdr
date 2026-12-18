select
    assumption_key,
    value,
    unit,
    note
from {{ source('apparition_raw', 'unit_economics_rates') }}
