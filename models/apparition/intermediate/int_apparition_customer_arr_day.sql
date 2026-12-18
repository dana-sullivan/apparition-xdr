-- Apparition ARR allocated to the customer who consumes the seats.
-- Direct paper stays with the buyer. An MSP wholesale pool is spread across
-- that MSP's in-force resale contracts in proportion to resale seats.
-- An unsold pool (no resale seats that day) is not assigned to a customer.
with priced as (
    select * from {{ ref('int_apparition_priced_contract_day') }}
),

weights as (
    select
        priced.usage_date,
        priced.seller as msp_id,
        sum(priced.seats) as seat_total
    from priced
    where priced.contract_type = 'msp_customer'
    group by 1, 2
),

parts as (
    select
        priced.usage_date,
        priced.buyer as customer_id,
        priced.arr_usd as direct_arr_usd,
        0::numeric as wholesale_arr_usd,
        null::text as billing_msp_id
    from priced
    where priced.contract_type = 'direct'

    union all

    select
        resale.usage_date,
        resale.buyer as customer_id,
        0::numeric as direct_arr_usd,
        pool.arr_usd * resale.seats / nullif(weights.seat_total, 0) as wholesale_arr_usd,
        pool.buyer as billing_msp_id
    from priced as resale
    inner join priced as pool
        on pool.usage_date = resale.usage_date
        and pool.contract_type = 'msp_partner'
        and pool.buyer = resale.seller
    inner join weights
        on weights.usage_date = resale.usage_date
        and weights.msp_id = resale.seller
    where resale.contract_type = 'msp_customer'
        and weights.seat_total > 0
)

select
    parts.usage_date,
    parts.customer_id,
    sum(parts.direct_arr_usd) as direct_arr_usd,
    sum(parts.wholesale_arr_usd) as wholesale_arr_usd,
    sum(parts.direct_arr_usd) + sum(parts.wholesale_arr_usd) as apparition_arr_unrounded,
    round(sum(parts.direct_arr_usd) + sum(parts.wholesale_arr_usd), 2) as apparition_arr_usd,
    max(parts.billing_msp_id) as billing_msp_id
from parts
group by 1, 2
