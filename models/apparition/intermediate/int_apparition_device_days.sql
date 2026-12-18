-- A device is active on a day when at least one upload row exists.
-- Resale-only relationships do not operate the tenant, so those devices stay direct.
-- When two operating relationships overlap, the one with the later start date wins.
with uploads as (
    select distinct
        uploads.upload_date,
        uploads.customer_id,
        uploads.device_id
    from {{ ref('stg_apparition_device_daily_uploads') }} as uploads
),

ranked as (
    select
        uploads.upload_date,
        uploads.customer_id,
        uploads.device_id,
        relationships.msp_id as operating_msp_id,
        row_number() over (
            partition by uploads.upload_date, uploads.device_id
            order by relationships.start_date desc nulls last, relationships.relationship_id desc nulls last
        ) as coverage_rank
    from uploads
    left join {{ ref('stg_apparition_customer_msp_relationships') }} as relationships
        on relationships.customer_id = uploads.customer_id
        and relationships.relationship_type <> 'resale_only'
        and relationships.start_date <= uploads.upload_date
        and (relationships.end_date is null or relationships.end_date > uploads.upload_date)
)

select
    ranked.upload_date,
    ranked.customer_id,
    ranked.device_id,
    ranked.operating_msp_id
from ranked
where ranked.coverage_rank = 1
