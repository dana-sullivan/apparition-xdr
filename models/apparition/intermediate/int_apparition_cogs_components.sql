-- Price one customer-day. Each component is rounded to the cent, then summed,
-- so the parts equal the total. Fixed pools are split only across tenants
-- that uploaded that day. A day with no active devices gets no allocation.
with measured as (
    select
        meters.usage_date,
        meters.customer_id,
        meters.devices_active,
        meters.gb_ingested,
        meters.events,
        meters.gb_hot,
        meters.gb_cold,
        meters.weighted_scanned_gb,
        meters.egress_gb,
        count(*) filter (where meters.devices_active > 0) over (
            partition by meters.usage_date
        ) as day_logos,
        sum(meters.devices_active) over (partition by meters.usage_date) as day_devices,
        extract(
            day from (date_trunc('month', meters.usage_date) + interval '1 month' - interval '1 day')
        )::int as days_in_month
    from {{ ref('int_apparition_customer_day_meters') }} as meters
),

priced as (
    select
        measured.*,
        rates.ingest_usd_per_gb,
        rates.hot_storage_usd_per_gb_month,
        rates.cold_storage_usd_per_gb_month,
        rates.compute_usd_per_million_events,
        rates.support_monthly,
        rates.soc_tooling_monthly,
        rates.threat_intel_monthly,
        rates.support_by_customer,
        rates.support_by_device,
        rates.soc_tooling_by_device,
        rates.threat_intel_by_customer,
        rates.query_usd_per_gb,
        rates.egress_usd_per_gb
    from measured
    cross join {{ ref('int_apparition_rates') }} as rates
),

components as (
    select
        priced.usage_date,
        priced.customer_id,
        priced.devices_active,
        round(priced.gb_ingested * priced.ingest_usd_per_gb, 2) as ingest_cost,
        round(priced.gb_hot * priced.hot_storage_usd_per_gb_month / priced.days_in_month, 2) as hot_storage_cost,
        round(priced.gb_cold * priced.cold_storage_usd_per_gb_month / priced.days_in_month, 2) as cold_storage_cost,
        round(priced.events::numeric / 1000000 * priced.compute_usd_per_million_events, 2) as compute_cost,
        round(priced.weighted_scanned_gb * priced.query_usd_per_gb, 2) as query_scan_cost,
        round(priced.egress_gb * priced.egress_usd_per_gb, 2) as egress_cost,
        case
            when priced.devices_active > 0 and priced.day_logos > 0 and priced.day_devices > 0 then round(
                (priced.threat_intel_monthly / priced.days_in_month) * priced.threat_intel_by_customer / priced.day_logos
                + (priced.support_monthly / priced.days_in_month) * priced.support_by_customer / priced.day_logos
                + (priced.support_monthly / priced.days_in_month) * priced.support_by_device
                    * priced.devices_active::numeric / priced.day_devices
                + (priced.soc_tooling_monthly / priced.days_in_month) * priced.soc_tooling_by_device
                    * priced.devices_active::numeric / priced.day_devices,
                2
            )
            else 0::numeric
        end as allocated_cost
    from priced
)

select
    components.usage_date,
    components.customer_id,
    components.devices_active,
    components.ingest_cost,
    components.hot_storage_cost,
    components.cold_storage_cost,
    components.compute_cost,
    components.query_scan_cost,
    components.egress_cost,
    components.allocated_cost,
    (
        components.ingest_cost
        + components.hot_storage_cost
        + components.cold_storage_cost
        + components.compute_cost
        + components.query_scan_cost
        + components.egress_cost
        + components.allocated_cost
    ) as total_cogs
from components
