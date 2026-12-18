-- ARR Apparition bills each MSP (the wholesale pool) and the resale ARR the MSP
-- bills its customers. Resale is not Apparition revenue. An MSP with no pool,
-- such as a pure operator, is omitted.
with rates as (
    select * from {{ ref('int_apparition_rates') }}
),

converted as (
    select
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
    from {{ ref('stg_apparition_contracts') }} as contracts
    cross join rates
    where contracts.status = 'active'
        and contracts.contract_type in ('msp_partner', 'msp_customer')
)

select
    msps.msp_id,
    msps.name as msp_name,
    msps.partner_tier,
    msps.msp_type,
    coalesce(sum(converted.arr_usd) filter (
        where converted.contract_type = 'msp_partner' and converted.buyer = msps.msp_id
    ), 0)::numeric(14, 2) as apparition_arr_usd,
    round(coalesce(sum(converted.arr_usd) filter (
        where converted.contract_type = 'msp_partner' and converted.buyer = msps.msp_id
    ), 0) / 12, 2) as apparition_mrr_usd,
    coalesce(sum(converted.arr_usd) filter (
        where converted.contract_type = 'msp_customer' and converted.seller = msps.msp_id
    ), 0)::numeric(14, 2) as resale_arr_usd,
    coalesce(sum(converted.licensed_seats) filter (
        where converted.contract_type = 'msp_partner' and converted.buyer = msps.msp_id
    ), 0) as pooled_seats
from {{ ref('stg_apparition_msps') }} as msps
left join converted
    on (converted.contract_type = 'msp_partner' and converted.buyer = msps.msp_id)
    or (converted.contract_type = 'msp_customer' and converted.seller = msps.msp_id)
group by msps.msp_id, msps.name, msps.partner_tier, msps.msp_type
having coalesce(sum(converted.arr_usd), 0) > 0
