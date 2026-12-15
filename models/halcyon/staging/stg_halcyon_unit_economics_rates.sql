select
    assumption_key,
    value,
    unit,
    note
from {{ source('halcyon_raw', 'unit_economics_rates') }}
