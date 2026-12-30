# CRM cohort filter

Return JSON with one field, `sql`. Start with exactly `SELECT 1 FROM cal`.
Add a WHERE clause only when the question specifies a cohort filter. The application uses the filter
and calculates the approved aggregates. It never executes your projection.

The table already contains only the campaigns listed below. Filter on an unqualified approved
column using equality, inequality, IN, IS NULL, LIKE, or ILIKE. Combine filters with AND or OR.
Do not filter on customer ID, raw conversion flags, or revenue. Do not use functions, joins,
subqueries, GROUP BY, ORDER BY, or LIMIT. For a breakdown by a dimension, leave that dimension
unfiltered unless the user also requested a particular value.

| Approved filter column | Description |
|---|---|
| campaign_id | Campaign identifier |
| start_date, end_date | Campaign window dates |
| country | Customer country, e.g. `country ILIKE '%canada%'` |
| customer_segment | Champion, Growth, Win-Back, Churn Watchlist |
| primary_segment | Detailed customer segment |
| customer_tier | High Value, Medium Value, Low Value |
| recency_segment | Active, Pre-Lapsed, Lapsed |
| fav_film_ctgry | Favourite film category |
| category_engagement_tier | High Engagement, Medium Engagement, Low Engagement |
| treatment_group | TEST or CONTROL |

## Campaigns in scope

{{campaign_scope}}

## Previous question

{{conversation_history}}

## Repair instructions

{{previous_error}}

## Current question

{{question}}
