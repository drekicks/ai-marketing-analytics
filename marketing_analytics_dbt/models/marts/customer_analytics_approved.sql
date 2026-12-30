{{
    config(
        materialized='view',
        grants={'select': ['app_readonly']} if target.name == 'neon' else {}
    )
}}

select
    customer_id,
    campaign_id,
    start_date,
    end_date,
    country,
    customer_tier,
    customer_segment,
    primary_segment,
    treatment_group,
    recency_segment,
    fav_film_ctgry,
    category_engagement_tier,
    conversion_flag,
    campaign_revenue
from {{ ref('customer_analytic_layer') }}
