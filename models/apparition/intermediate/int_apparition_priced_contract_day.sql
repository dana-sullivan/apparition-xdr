-- One row per in-force contract per day from the first signed start through the
-- extract's last upload, plus the day before the first calendar month so the
-- ARR bridge has an opening balance. Quotes (in_negotiation) are excluded.
-- Seats follow the app: before any amendment, use the earliest seats_before;
-- after an amendment, use the latest seats_after whose effective date has arrived.
with contracts as (
    select * from {{ ref('stg_apparition_contracts') }}
),

changes as (
    select * from {{ ref('stg_apparition_contract_seat_changes') }}
),

rates as (
    select * from {{ ref('int_apparition_rates') }}
),

bounds as (
    select
        min(contracts.start_date) filter (where contracts.status <> 'in_negotiation') as first_start,
        (select max(uploads.upload_date) from {{ ref('stg_apparition_device_daily_uploads') }} as uploads) as as_of
    from contracts
),

dates as (
    select generated.usage_date
    from bounds
    cross join lateral (
        select series.gs::date as usage_date
        from generate_series(bounds.first_start, bounds.as_of, interval '1 day') as series (gs)
        union
        select (date_trunc('month', bounds.first_start)::date - 1) as usage_date
    ) as generated
    where bounds.first_start is not null
        and bounds.as_of is not null
),

in_force as (
    select
        dates.usage_date,
        contracts.contract_id,
        contracts.contract_type,
        contracts.seller,
        contracts.buyer,
        contracts.currency,
        contracts.price_per_seat_per_month,
        case
            when exists (
                select 1
                from changes
                where changes.contract_id = contracts.contract_id
                    and changes.effective_date <= dates.usage_date
            ) then (
                select changes.seats_after
                from changes
                where changes.contract_id = contracts.contract_id
                    and changes.effective_date <= dates.usage_date
                order by changes.effective_date desc, changes.change_id desc
                limit 1
            )
            when exists (
                select 1
                from changes
                where changes.contract_id = contracts.contract_id
            ) then (
                select changes.seats_before
                from changes
                where changes.contract_id = contracts.contract_id
                order by changes.effective_date asc, changes.change_id asc
                limit 1
            )
            else contracts.licensed_seats
        end as seats
    from dates
    inner join contracts
        on contracts.status <> 'in_negotiation'
        and dates.usage_date >= contracts.start_date
        and (contracts.end_date is null or dates.usage_date < contracts.end_date)
)

select
    in_force.usage_date,
    in_force.contract_id,
    in_force.contract_type,
    in_force.seller,
    in_force.buyer,
    in_force.currency,
    in_force.seats,
    round(
        in_force.seats * in_force.price_per_seat_per_month * 12 * case in_force.currency
            when 'USD' then rates.fx_usd
            when 'GBP' then rates.fx_gbp
            when 'EUR' then rates.fx_eur
            when 'CAD' then rates.fx_cad
            when 'SGD' then rates.fx_sgd
            else 1
        end,
        2
    ) as arr_usd
from in_force
cross join rates
