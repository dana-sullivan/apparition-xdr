-- Run-rate ARR Apparition bills today: active contracts sold by Apparition
-- (direct paper plus MSP wholesale), converted at the demo FX rates.
-- Resale contracts are what customers pay an MSP and are not in this total.
with contracts as (
    select * from {{ ref('stg_apparition_contracts') }}
),

rates as (
    select * from {{ ref('int_apparition_rates') }}
),

converted as (
    select
        contracts.contract_id,
        contracts.contract_type,
        contracts.seller,
        contracts.buyer,
        contracts.licensed_seats,
        round(
            contracts.annual_recurring_revenue * case contracts.currency
                when 'USD' then rates.fx_usd
                when 'GBP' then rates.fx_gbp
                when 'EUR' then rates.fx_eur
                when 'CAD' then rates.fx_cad
                when 'SGD' then rates.fx_sgd
                else 1
            end,
            2
        ) as arr_usd
    from contracts
    cross join rates
    where contracts.status = 'active'
)

select
    coalesce(sum(converted.arr_usd) filter (where converted.seller = 'apparition'), 0)::numeric(14, 2) as apparition_arr_usd,
    coalesce(sum(converted.arr_usd) filter (where converted.contract_type = 'msp_customer'), 0)::numeric(14, 2) as resale_arr_usd,
    coalesce(
        sum(converted.licensed_seats) filter (
            where converted.seller = 'apparition'
                and converted.contract_type in ('direct', 'msp_partner')
        ),
        0
    ) as apparition_licensed_seats
from converted
