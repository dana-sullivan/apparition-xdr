select
    cohort.cohort_month || '|' || cohort.month as cohort_month_id,
    cohort.cohort_month,
    cohort.month,
    cohort.logos,
    cohort.base_arr,
    cohort.arr_usd,
    cohort.nrr
from {{ ref('int_apparition_cohort_nrr') }} as cohort
