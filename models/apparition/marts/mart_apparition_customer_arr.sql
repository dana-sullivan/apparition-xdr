-- Current ARR and MRR for the contract the customer is consuming.
-- contract_arr_usd is what the buyer pays (direct to Apparition, or resale to an MSP).
-- apparition_arr_usd is the portion of Apparition's own ARR allocated to that customer
-- on the last day of the extract (direct paper, or a seat-weighted share of wholesale).
with as_of as (
    select max(uploads.upload_date) as as_of_date
    from {{ ref('stg_apparition_device_daily_uploads') }} as uploads
),

rates as (
    select * from {{ ref('int_apparition_rates') }}
),

entitled as (
    select distinct on (contracts.buyer)
        contracts.buyer as customer_id,
        contracts.contract_id,
        contracts.contract_type,
        contracts.seller,
        contracts.currency,
        contracts.plan,
        contracts.licensed_seats,
        contracts.price_per_seat_per_month,
        contracts.annual_recurring_revenue,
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
        ) as contract_arr_usd
    from {{ ref('stg_apparition_contracts') }} as contracts
    cross join rates
    where contracts.status = 'active'
        and contracts.contract_type in ('direct', 'msp_customer')
    order by contracts.buyer, contracts.start_date desc
),

allocated as (
    select
        arr.customer_id,
        arr.apparition_arr_usd,
        arr.billing_msp_id,
        arr.direct_arr_usd,
        arr.wholesale_arr_usd
    from {{ ref('int_apparition_customer_arr_day') }} as arr
    cross join as_of
    where arr.usage_date = as_of.as_of_date
)

select
    entitled.customer_id,
    customers.name as customer_name,
    customers.industry,
    customers.region,
    entitled.contract_id,
    entitled.contract_type,
    entitled.seller,
    entitled.currency,
    entitled.plan,
    entitled.licensed_seats,
    entitled.contract_arr_usd,
    round(entitled.contract_arr_usd / 12, 2) as contract_mrr_usd,
    coalesce(allocated.apparition_arr_usd, 0) as apparition_arr_usd,
    round(coalesce(allocated.apparition_arr_usd, 0) / 12, 2) as apparition_mrr_usd,
    allocated.billing_msp_id,
    as_of.as_of_date
from entitled
inner join {{ ref('stg_apparition_customers') }} as customers
    on customers.customer_id = entitled.customer_id
cross join as_of
left join allocated
    on allocated.customer_id = entitled.customer_id
