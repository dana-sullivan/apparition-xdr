-- One row of planning rates. Values come from the loader, which reads
-- config/unit_economics.toml and the app's fixed FX table.
select
    max(value) filter (where assumption_key = 'ingest_usd_per_gb') as ingest_usd_per_gb,
    max(value) filter (where assumption_key = 'hot_storage_usd_per_gb_month') as hot_storage_usd_per_gb_month,
    max(value) filter (where assumption_key = 'cold_storage_usd_per_gb_month') as cold_storage_usd_per_gb_month,
    max(value) filter (where assumption_key = 'compute_usd_per_million_events') as compute_usd_per_million_events,
    max(value) filter (where assumption_key = 'support_monthly') as support_monthly,
    max(value) filter (where assumption_key = 'soc_tooling_monthly') as soc_tooling_monthly,
    max(value) filter (where assumption_key = 'threat_intel_monthly') as threat_intel_monthly,
    max(value) filter (where assumption_key = 'support_by_customer') as support_by_customer,
    max(value) filter (where assumption_key = 'support_by_device') as support_by_device,
    max(value) filter (where assumption_key = 'soc_tooling_by_device') as soc_tooling_by_device,
    max(value) filter (where assumption_key = 'threat_intel_by_customer') as threat_intel_by_customer,
    max(value) filter (where assumption_key = 'query_usd_per_gb') as query_usd_per_gb,
    max(value) filter (where assumption_key = 'egress_usd_per_gb') as egress_usd_per_gb,
    max(value) filter (where assumption_key = 'overage_usd_per_gb') as overage_usd_per_gb,
    max(value) filter (where assumption_key = 'query_tier_hot') as query_tier_hot,
    max(value) filter (where assumption_key = 'query_tier_warm') as query_tier_warm,
    max(value) filter (where assumption_key = 'query_tier_cold') as query_tier_cold,
    max(value) filter (where assumption_key = 'query_tier_archive') as query_tier_archive,
    max(value) filter (where assumption_key = 'year_days') as year_days,
    max(value) filter (where assumption_key = 'fx_usd') as fx_usd,
    max(value) filter (where assumption_key = 'fx_gbp') as fx_gbp,
    max(value) filter (where assumption_key = 'fx_eur') as fx_eur,
    max(value) filter (where assumption_key = 'fx_cad') as fx_cad,
    max(value) filter (where assumption_key = 'fx_sgd') as fx_sgd
from {{ ref('stg_apparition_unit_economics_rates') }} as rates
