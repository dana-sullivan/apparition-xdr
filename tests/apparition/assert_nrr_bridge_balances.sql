-- Ending ARR is starting plus new plus expansion, minus contraction and churn.
select
    month,
    starting_arr,
    new_arr,
    expansion_arr,
    contraction_arr,
    churned_arr,
    ending_arr
from {{ ref('mart_apparition_nrr_grr') }}
where abs(
    ending_arr
    - (starting_arr + new_arr + expansion_arr - contraction_arr - churned_arr)
) > 0.05
