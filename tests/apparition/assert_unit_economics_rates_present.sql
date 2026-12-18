-- dbt prices COGS from these keys. A missing key becomes a null rate and a silent zero.
select required.assumption_key
from (
    values
        ('ingest_usd_per_gb'),
        ('hot_storage_usd_per_gb_month'),
        ('cold_storage_usd_per_gb_month'),
        ('compute_usd_per_million_events'),
        ('support_monthly'),
        ('soc_tooling_monthly'),
        ('threat_intel_monthly'),
        ('support_by_customer'),
        ('support_by_device'),
        ('soc_tooling_by_device'),
        ('threat_intel_by_customer'),
        ('query_usd_per_gb'),
        ('egress_usd_per_gb'),
        ('query_tier_hot'),
        ('query_tier_warm'),
        ('query_tier_cold'),
        ('query_tier_archive'),
        ('year_days'),
        ('fx_usd'),
        ('fx_gbp'),
        ('fx_eur'),
        ('fx_cad'),
        ('fx_sgd')
) as required (assumption_key)
left join {{ ref('stg_apparition_unit_economics_rates') }} as rates
    on rates.assumption_key = required.assumption_key
where rates.assumption_key is null
