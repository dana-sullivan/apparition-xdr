select
    bridge.month,
    bridge.starting_arr,
    bridge.new_arr,
    bridge.expansion_arr,
    bridge.contraction_arr,
    bridge.churned_arr,
    bridge.ending_arr,
    bridge.nrr,
    bridge.grr,
    bridge.starting_logos,
    bridge.new_logos,
    bridge.churned_logos,
    bridge.ending_logos,
    bridge.logo_churn
from {{ ref('int_apparition_arr_bridge') }} as bridge
