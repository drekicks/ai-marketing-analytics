# Architecture: AI Marketing Analytics Assistant

How the app is put together: where the data comes from, how a question is answered, and where
the AI is (and is not) allowed to touch the data.

## 1. What the app does

A business user picks a marketing campaign and can ask for an AI-written executive summary, or
type questions such as "Which segment performed best?", "Compare to CMP-2026-003", "Chart revenue
by segment", "Which countries had the most converters?" or "What does Churn Watchlist mean?".

The campaigns are offer tests with test and control groups. The data is synthetic campaign results
layered on the PostgreSQL `dvdrental` (Sakila) sample database. A dbt project turns the raw results
into summary tables (marts). The app answers from those marts, so the model interprets numbers
that were already calculated in SQL.

## 2. Project map

```
ai-marketing-analytics/
├── streamlit_app.py        Streamlit web app
├── chainlit_app.py         Chainlit chat app (render.yaml deploys it to Render)
├── main.py                 CLI (app/ui/cli.py)
├── prompts/                Prompt templates with {{placeholders}}
│   ├── analyst_guidelines.md    Ask Analyst answers
│   ├── executive_summary.md     Executive summary
│   └── customer_sql.md          Customer text-to-SQL (virtual table `cal`, JSON {sql, explanation})
├── app/
│   ├── errors.py           ConfigurationError, LLMServiceError
│   ├── config/             settings.py (env vars, SessionState), paths.py, router.py (question routing)
│   ├── ai/                 analyst_chat.py, context_builder.py, insight_signals.py, llm_client_api.py,
│   │                       prompt_loader.py / prompt_builder.py, session_state_manager.py
│   ├── services/           analyst_service.py (orchestrator), summary_service.py, rag_service.py,
│   │                       customer_sql_service.py, customer_metrics.py
│   ├── visualization/      chart_dispatcher.py, campaign_charts.py, segment_charts.py, chart_builder.py
│   ├── utils/              data_loader.py, database.py, file_utils.py, data_validation.py,
│   │                       knowledge_loader/chunker/ingestion/search.py, embedding_service.py
│   ├── extracts/           campaign_extract.py, customer_extract.py (validated CSV exports)
│   ├── sql/                One static query per file, schema from {{analytics_schema}}
│   └── ui/                 cli.py, campaign_selector.py, chainlit_support.py, errors.py
├── marketing_analytics_dbt/  dbt project: staging views, mart tables, singular tests, knowledge/*.md
├── data/demo/              CSV snapshots of the marts (offline mode)
├── tableau/                Tableau workbook built on the CSV extracts
├── tools/                  Synthetic data scripts and the weekly campaign generator
└── tests/                  pytest suite (no network, no database)
```

UIs stay thin. All logic lives in `app/services/`, so Streamlit, Chainlit and the CLI behave the same.

## 3. Request flow

```mermaid
flowchart TD
    Q[User question] --> S[analyst_service.process_analyst_question]
    S --> R{router.route_question}
    R -->|campaign, segment,<br/>comparison, insight| C[context_builder<br/>+ insight_signals]
    R -->|chart| V[chart_dispatcher<br/>+ chart_builder]
    R -->|definition| K[rag_service]
    R -->|customer cohort| X[customer_sql_service]
    R -->|executive summary| E[summary_service]
    R -->|web / paid-media terms| O[Out-of-scope reply<br/>no model call]

    M[(dbt marts<br/>Postgres or CSV)] --> C
    M --> V
    M --> E
    P[(pgvector<br/>ai.knowledge_chunks)] --> K
    A[(customer_analytics_approved<br/>read-only role)] --> X

    C --> L[OpenAI]
    V --> L
    E --> L
    K --> L
    X -->|filter proposal| L
```

1. **Routing.** `route_question` runs once per question. It pulls campaign IDs (`CMP-YYYY-NNN`)
   and applies ordered keyword rules: comparison, visualization, insight, definition, customer
   cohort, segment, then campaign summary. Scope words ("overall", "across all") widen a
   question to every campaign. Questions about metrics this dataset doesn't have (GA4
   sessions, CPC, attribution and so on) get a short "not in this data" reply instead of an
   answer built from the wrong numbers.
2. **Active campaign.** `session_state_manager` keeps the campaign the user is on. An explicit ID
   in a question becomes active, and "Compare to CMP-…" pairs it with the previous one.
3. **Prepared context.** `context_builder` turns DataFrame rows into labelled text ("Campaign
   Revenue: $10,282.98"). `insight_signals` pre-computes rankings so the model never has to do
   arithmetic. The model sees no table or column names on this path.
4. **Charts.** Matplotlib draws the PNG. `chart_builder` sends the same numbers to the model as
   text, so the explanation matches the chart.
5. **Definitions (RAG).** See section 5.
6. **Customer cohorts.** See section 6.
7. **Answer.** `AnalystResult(answer, campaign_id, chart_path, sql)` goes back to the UI.

## 4. Data layer (dbt)

```
campaign_results ─► stg_campaign_results ─┬─► campaign_performance_summary   (1 row / campaign)
                                           ├─► segment_performance_summary    (1 row / campaign × segment)
customer_segment ─► stg_customer_segment ─┴─► customer_analytic_layer        (1 row / customer × campaign, incremental)
                                                 └─► customer_analytics_approved (view for text-to-SQL)
campaign_goals ─────────────────────────────────► campaign_goals             (target KPI per campaign)
customer / rental / payment ─► stg_* ──────────► customer_summary
```

- **Staging** views rename raw abbreviations (`cnvrsn_flg` → `conversion_flag`, `cmpgn_rvn` →
  `campaign_revenue`).
- **Marts** calculate test and control rates separately, then lift, incremental conversions,
  incremental revenue and marketing ROI.
- **Segments** are the 4-value market segment: Champion, Growth, Win-Back and Churn Watchlist.
- **Tests:** generic tests in `staging.yml` and `marts.yml`, plus singular tests in `tests/`
  (grain uniqueness, rates between 0 and 1, conversions ≤ audience, goal coverage).
- SQL avoids Postgres-only syntax so the project also runs on Snowflake.

**What the app reads:**
- `DATA_SOURCE=csv` (default): `data/demo/*.csv`, exported by `python -m app.extracts.campaign_extract`.
  A test checks that the CSV columns match the dbt marts.
- `DATA_SOURCE=postgres`: the marts in `ANALYTICS_SCHEMA` (default `dbt_dev_analytics`), loaded
  into pandas by `data_loader.get_campaign_data()`. Results are cached for 10 minutes. The app
  also checks for new campaigns every 60 seconds, so a newly loaded campaign appears without a
  restart.

**New data:** `tools/synthetic_data_creation/campaign_generation.py` creates one random campaign
(at least 5,000 customers, 80/20 test/control, conversion rates from `conversion_rates.csv`) plus
its goal row, then `dbt build` refreshes the marts. `.github/workflows/weekly_campaign.yml` runs
it from GitHub Actions.

## 5. Business knowledge (RAG)

- Source documents are `marketing_analytics_dbt/knowledge/*.md`: metrics, segments, data products
  and data quality.
- `knowledge_ingestion` splits them on `#`/`##` headings, embeds each chunk with
  `text-embedding-3-small`, and stores it in `ai.knowledge_chunks` (pgvector).
- `knowledge_search` returns every chunk in a category when the question names one. Otherwise it
  runs a cosine-similarity search with a 0.35 cut-off. Both searches are limited to the files
  listed in `knowledge_loader.KNOWLEDGE_SOURCES`.
- In CSV mode, definitions come from the bundled Markdown with no database or model call.
- Answers list the source files used.

## 6. Customer questions: guarded text-to-SQL

This is the only path where the model writes SQL, so it has several layers of protection:

1. The model gets a description of one virtual table, `cal`, and returns structured JSON
   `{sql, explanation}` (`prompts/customer_sql.md`, `llm_client_api.generate_json`).
2. `validate_sql` (sqlglot) allows exactly one SELECT over `cal` or its own CTEs. It rejects DDL,
   DML, COPY, locking, schema-qualified tables and system functions (`pg_*`, `dblink`, `lo_*`, …).
   The SQL is then regenerated from the parse tree, so the validated text is the text that runs.
3. The query is wrapped in a campaign-scoped `cal` CTE over `customer_analytics_approved`, with a
   row limit.
4. It runs as `app_readonly` (SELECT on the approved view only) in a read-only transaction,
   with a 3-second statement timeout and a 14-second budget for the whole request.
5. Answers are aggregates only. Each group needs at least five distinct customers, and individual
   lookups and lists are refused.
6. The UI shows a display version of the SQL that runs as-is, so a reviewer can check the result.

`tests/test_customer_sql_validation.py` has a rejection test for each threat. The optional
`tests/test_customer_sql_postgres.py` exercises the role against a disposable Postgres instance.

## 7. AI layer

| Use | Model setting |
|---|---|
| Ask Analyst and RAG answers | `OPENAI_MODEL` (required) |
| Executive summary | `OPENAI_SUMMARY_MODEL`, falling back to `OPENAI_MODEL` |
| Customer SQL | `OPENAI_SQL_MODEL`, falling back to `OPENAI_MODEL` |
| Reasoning effort | `OPENAI_REASONING_EFFORT` (default `low`; retried once without it if a model rejects it) |
| Embeddings | `text-embedding-3-small` |

- All calls go through `app/ai/llm_client_api.py`, which uses one OpenAI client and the
  Responses API.
- Prompts are Markdown templates. `prompt_builder` raises an error if a `{{placeholder}}` is
  left unfilled.
- Response formats in `analyst_chat.py` put the conclusion first, then the evidence (a table
  when several items are compared), then the trade-offs.
- `python -m scripts.compare_models` compares models and reasoning efforts on the app's own
  questions.

## 8. Configuration

| Variable | Needed for |
|---|---|
| `OPENAI_API_KEY`, `OPENAI_MODEL` | Always (checked at start-up) |
| `DATA_SOURCE` | `csv` (default) or `postgres` |
| `ANALYTICS_SCHEMA` | Schema of the dbt marts (default `dbt_dev_analytics`) |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_SSLMODE` | Postgres mode, RAG ingestion and search, extracts |
| `DB_READONLY_USER`, `DB_READONLY_PASSWORD` | Customer questions (no fallback to `DB_USER`) |
| `NEON_DB_*` | dbt only (`marketing_analytics_dbt/profiles.example.yml`) |

`.env` is git-ignored, and `.env.example` holds placeholders. On Render, secrets are entered in
the dashboard (`render.yaml` marks them `sync: false`).

Read-only role for customer text-to-SQL (run once, then `dbt build --target neon` grants SELECT
on the approved view):

```sql
CREATE ROLE app_readonly LOGIN PASSWORD '<strong password>';
GRANT USAGE ON SCHEMA dbt_dev_analytics TO app_readonly;
ALTER ROLE app_readonly SET default_transaction_read_only = on;
ALTER ROLE app_readonly SET statement_timeout = '3s';
```

## 9. Error handling

- Business and data problems raise `ValueError` with a message the user can read.
- AI-service failures raise `LLMServiceError`, and missing settings raise `ConfigurationError`.
- The UIs catch every exception and show `app/ui/errors.py::user_message(error)`, never a
  traceback.
- If the data fails to load, Streamlit keeps the **Refresh data** button on screen so the user
  can retry.
