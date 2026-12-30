# AI Marketing Analytics Application

🚀 Live Demo:

- https://campaign-analytics-ai.streamlit.app (Streamlit UI)
- https://marketing-analytics-chainlit.onrender.com (Chainlit UI)

An AI-powered analytics application that enables business users to explore marketing campaign performance and governed business knowledge using natural language. Generate executive summaries, compare campaigns, visualize key metrics, ask analytical questions, and retrieve trusted business definitions and metric logic through an interactive Streamlit interface.

This portfolio project demonstrates an end-to-end Business-Ready Data and AI workflow, from data transformation, modeling, testing, and governance through analytics and AI-assisted analysis. It combines PostgreSQL, dbt, Python, SQL, pgvector, Tableau, Streamlit, and the OpenAI API to support both structured analytics and retrieval-augmented generation (RAG).

## Quick start (no database needed)

The repo ships CSV snapshots of the dbt marts, so you can run the app with only an OpenAI key:

```bash
git clone https://github.com/drekicks/ai-marketing-analytics.git
cd ai-marketing-analytics
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                  # then set OPENAI_API_KEY and OPENAI_MODEL
streamlit run streamlit_app.py
```

`DATA_SOURCE=csv` (the default) reads `data/demo/`. Campaign, segment, comparison, chart and
definition questions all work offline; customer-level questions need the Postgres setup below.
The test suite needs no key at all: `pytest`.

## Application Screenshots
<h6>Home Screen</h6>
<p align="center">
  <img src="assets/app_screenshot.png" width="900">
</p>

<h6>AI Analytics Example</h6>
<p align="center">
  <img src="assets/ai_example.png" width="900">
</p>

<h6>RAG Business Knowledge Example</h6>
<p align="center">
  <img src="assets/rag_example.png" width="900">
</p>

## Key Features

- AI-generated executive campaign summaries
- Natural language "Ask Analyst" experience
- Campaign comparison and performance insights
- Interactive visualizations
- Neon (serverless PostgreSQL) as the data source, with a CSV fallback for offline use
- Guarded text-to-SQL for customer-level questions
- Comparison answers laid out as tables
- Configurable OpenAI model (one setting for the whole app)

## Project Architecture

```mermaid
flowchart LR
    A[Data Sources]
    B[Business-Ready Data Layer]
    C[Knowledge / RAG Layer]
    D[Application / Orchestration Layer]
    E[AI Layer]
    F[Presentation Layer]
    A --> B
    B --> C
    B --> D
    C --> D
    D --> E
    E --> F
    E -.->|customer SQL| D
    D -.->|validated read-only query| B
    D -->|charts| F
```

The dotted arrows are the customer text-to-SQL loop: the AI layer writes a query, and the application validates it
and runs it as a read-only database role against the business-ready layer.

Data Sources
- Neon (serverless PostgreSQL): dvdrental sample data plus the campaign tables
- Fivetran replication from Neon (logical publication)

Business-Ready Data Layer
- dbt Staging Models
- dbt Marts
- dbt Model: Campaign Goals (raw `public.campaign_goals`, written by the weekly campaign generator)
- Data Quality Tests
- Business Rules
- SQL Extracts / Retrieval Queries
- CSV Snapshots of the Marts (offline fallback)
- Read-Only Role for Customer Queries

Knowledge / RAG Layer
- Markdown Business Knowledge
- Chunking
- Embedding
- pgvector
- Knowledge Retrieval

Application / Orchestration Layer
- Analyst Service (orchestrator)
- Router
- Context Builder
- Session Manager
- Visualization Service
- RAG Service
- Customer SQL Service + SQL Validator (sqlglot)
- User-Facing Error Handling

AI Layer
- Prompt Templates
- OpenAI API
- Structured Output (customer SQL)

Presentation Layer
- CLI
- Streamlit
- Chainlit (chat app, hosted always-on)
- Matplotlib

## Project Workflow

```mermaid
flowchart TD

    A[User Question]
    S[Analyst Service]
    B[Router]
    C[Session Manager]

    D[Context Builder]
    E[Visualization Service]
    K[Customer SQL Service]
    V[SQL Validator<br/>one read-only SELECT]
    J[RAG Service]

    M[(dbt marts<br/>Neon or CSV)]
    N[(Neon read-only role<br/>customer_analytics_approved)]
    P[(Neon pgvector<br/>knowledge chunks)]

    G[Matplotlib]
    H[OpenAI API]
    I[Presentation Layer]

    A --> S
    S --> B
    S --> C

    B -->|campaign, segment,<br/>comparison, insight| D
    B -->|chart| E
    B -->|customer question| K
    B -->|definition| J

    M --> D
    M --> E
    D -->|prepared context| H
    E --> G
    E -->|chart data| H

    K -->|write SQL| H
    H -->|SQL| V
    V --> N
    N -->|result table| K
    K -->|explain result| H

    P --> J
    J -->|retrieved definitions| H

    G --> I
    H --> I
```

The Analyst Service routes each question once. Campaign, segment, comparison and insight questions use
context prepared from the dbt marts. Charts are drawn with Matplotlib, and the same numbers are sent to
the model to explain. Definition questions retrieve business knowledge from pgvector. Customer-level
questions are the only path where the model writes SQL: the query must pass the validator and runs as the
read-only `app_readonly` role, and only the small result table goes back to the model to explain.

### SQL Analysis

Reusable SQL files are used to create campaign, customer, segment, and analytical summaries. SQL handles the primary filtering, aggregation, joins, and business logic before results are loaded into Python.

### Campaign Data

The project includes simulated campaign-result data loaded into PostgreSQL. These results support analysis such as:

- Campaign performance
- Customer response
- Segment performance
- Revenue and conversion metrics
- Engagement and recency patterns
- Campaign targeting opportunities

### Ask Analyst

Ask Analyst provides a conversational interface for exploring curated
campaign data.

Current capabilities include:

- Campaign performance summaries
- Segment-level performance analysis
- Campaign-to-campaign comparisons
- Customer-level campaign analysis (guarded text-to-SQL, see below)
- Portfolio-level insights and derived signals
- Session-aware follow-up questions
- Active-campaign switching
- Campaign and segment visualizations
- AI interpretation grounded in the same data used to create each chart

### Visual Analytics

Ask Analyst can generate and interpret bar charts for:

- Campaign revenue
- Campaign conversion rate
- Segment revenue
- Segment conversion rate

Example questions:

- `Chart conversion rate by segment`
- `Plot campaign revenue`

### CRM Customer Cohorts

The model proposes a filter on approved cohort dimensions. Application SQL calculates the selected
counts, rates, or campaign-attributed revenue against `customer_analytics_approved` for the selected
campaigns. Customer IDs are available to the fixed aggregates for distinct counts. Individual
lookups and lists are unavailable.

The app displays up to 20 aggregate rows directly. Each group must include at least five distinct
customers, and a revenue total requires at least five customers with nonzero revenue. The app keeps
generated SQL, database diagnostics, and source rows out of the answer and out of model interpretation.
A request has a shared 14-second budget, at most two attempts, and a three-second ceiling for each
database statement. Timeouts and connection failures end the request.

Example questions:

- `How many High Value customers converted in the test group?`
- `Which countries had the most converters?` and then `What about Canada?`

### Data Validation

Validation is performed before Tableau extracts are created.

Current validation includes:

- Customer-level campaign-result checks
- Campaign-performance checks
- Dataset shape summaries
- Prevention of exports when critical validation errors are found

### Tableau Extracts

The Tableau extracts are refreshed through a separate export script rather than automatically through `main.py`. 
This keeps the dashboard data stable and prevents the underlying CSV files from being overwritten whenever the Ask Analyst application is run.

The extract workflow creates curated CSV files such as:

```text
campaign_summary.csv
campaign_segment_summary.csv
campaign_analytic_layer.csv
campaign_tableau_summary.csv
campaign_goals.csv
unique_campaigns.csv
```

The same files in `data/demo/` are the app's offline fallback (`DATA_SOURCE=csv`), so they always
use the same column names as the dbt marts.

These files are intended to serve as controlled Tableau data sources.



## Technology Stack

- **Database:** PostgreSQL on Neon (serverless), pgvector
- **Transformation / Analytics Engineering:** dbt Core, SQL
- **SQL client:** DBeaver
- **Programming language:** Python
- **Data processing:** pandas
- **Database access:** SQLAlchemy, psycopg 3
- **SQL validation (text-to-SQL guardrails):** sqlglot
- **Dashboarding:** Tableau
- **Python visualization:** Matplotlib
- **AI integration:** OpenAI API
- **Application interface:** Chainlit chat app; Streamlit web app; Python CLI
- **Development environment:** PyCharm
- **Testing:** pytest
- **Version control:** Git and GitHub

## Project Structure

```text
ai-marketing-analytics/
├── streamlit_app.py          Streamlit web app
├── chainlit_app.py           Chainlit chat app (deployed on Render via render.yaml)
├── main.py                   CLI entry point
├── app/
│   ├── ai/                   prompts, context building, OpenAI calls, session state
│   ├── config/               settings, paths, question router
│   ├── services/             analyst orchestration, RAG, customer text-to-SQL
│   ├── sql/                  SQL extracts read from the dbt marts
│   ├── ui/                   CLI and shared user-facing error messages
│   ├── utils/                database, data loading, knowledge ingestion/search
│   ├── visualization/        matplotlib charts and their text equivalents
│   └── extracts/             validated CSV exports (Tableau + offline fallback)
├── prompts/                  prompt templates
├── marketing_analytics_dbt/  dbt project (staging, marts, tests, knowledge docs)
├── data/demo/                CSV snapshots of the marts
├── tests/                    pytest suite
├── tools/synthetic_data_creation/  weekly synthetic campaign generator
├── tableau/                  Tableau workbook built on the CSV extracts
├── requirements.txt          app dependencies
├── requirements-dev.txt      app dependencies + pytest
└── .env.example              environment variable template
```

See `ARCHITECTURE.md` for a detailed walkthrough of every module and the request flow.

## Retrieval-Augmented Generation (RAG)

The application supports business-knowledge questions using a Retrieval-Augmented Generation (RAG) workflow.

Structured analytics questions, such as campaign or segment performance, continue to use governed dbt marts and the existing context-building workflow.

Knowledge questions, such as:

- What does Churn Watchlist mean?
- How is Marketing ROI calculated?
- What quality checks apply to campaign performance?

are routed to the RAG service.

Business definitions, metric documentation, data-product descriptions, and data-quality rules are maintained as Markdown knowledge documents. These documents are chunked by business concept, converted to embeddings, and stored in PostgreSQL using pgvector.

Postgres mode limits both category lookups and semantic matches to the Markdown sources listed in
`app/utils/knowledge_loader.py`. Answers list the source files supplied to the model. In CSV mode, the app
matches glossary terms against the bundled Markdown and returns the relevant definitions directly,
without a database, embeddings, or a model call.

This design separates structured analytical retrieval from business-knowledge retrieval while allowing both paths to support the same AI assistant.

### RAG Knowledge Store

The `ai.knowledge_chunks` table stores the business knowledge used by the RAG workflow.

| Column | Description |
|---|---|
| `id` | Unique identifier for the stored knowledge chunk |
| `source` | Markdown source file, such as `segments.md` or `metrics.md` |
| `title` | Business concept represented by the chunk |
| `category` | Top-level `#` heading the chunk belongs to (used for category lookups) |
| `content` | Full Markdown content for the business concept |
| `embedding` | 1536-dimensional vector representation generated by the embedding model |

The table is stored in the `ai` PostgreSQL schema rather than the dbt-managed `dbt_dev_analytics` schema because the table is populated by the AI knowledge-ingestion process rather than by dbt.

### Knowledge Ingestion Flow

Knowledge lives in `marketing_analytics_dbt/knowledge/`: `segments.md`, `metrics.md`,
`data_products.md`, and `data_quality.md`. Add each new file to `KNOWLEDGE_SOURCES` in
`app/utils/knowledge_loader.py`.

The ingestion workflow is:

Markdown documents  
→ load documents  
→ split into semantic chunks using Markdown `##` headings  
→ generate embeddings  
→ store chunk text, metadata, and vectors in `ai.knowledge_chunks`

To refresh one indexed file after editing it, run
`python -m app.utils.knowledge_ingestion --source metrics.md` with the database and
embedding configuration in place. The CSV glossary reads the Markdown bundled with the app.

## Setup

### 1. Clone the repository

```bash
git clone https://github.com/drekicks/ai-marketing-analytics.git
cd ai-marketing-analytics
```

### 2. Create and activate a virtual environment

Windows:

```bash
python -m venv .venv
.venv\Scripts\activate
```

macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements-dev.txt
```

`requirements-dev.txt` installs the app dependencies plus pytest. Deployments use `requirements.txt`.

### 4. Configure environment variables

Copy `.env.example` to `.env` in the project root and fill in the values:

```env
OPENAI_API_KEY=...
OPENAI_MODEL=...                  # routine answers (e.g. gpt-5.4-mini)
OPENAI_SQL_MODEL=...              # optional: customer SQL (a stronger model)
OPENAI_SUMMARY_MODEL=...          # optional: executive summary
OPENAI_REASONING_EFFORT=low       # optional; lower = faster

DATA_SOURCE=csv                   # csv = offline snapshots in data/demo/; postgres = Neon
ANALYTICS_SCHEMA=dbt_dev_analytics

DB_HOST=your-endpoint.region.aws.neon.tech
DB_PORT=5432
DB_NAME=...
DB_USER=...
DB_PASSWORD=...
DB_SSLMODE=require

DB_READONLY_USER=app_readonly     # customer text-to-SQL only (see below)
DB_READONLY_PASSWORD=...
```

CSV mode serves business definitions from the bundled glossary.

Do not commit the `.env` file to GitHub.

### 5. Load the database

Restore the `dvdrental` sample database (plus the `campaign_results` and `customer_segment` tables) into the
`public` schema of your Neon (or local PostgreSQL) database, then build the dbt project (below).

Create the read-only role used for customer text-to-SQL (once, in the Neon SQL editor):

```sql
CREATE ROLE app_readonly LOGIN PASSWORD '<strong password>';
GRANT USAGE ON SCHEMA dbt_dev_analytics TO app_readonly;
ALTER ROLE app_readonly SET default_transaction_read_only = on;
ALTER ROLE app_readonly SET statement_timeout = '3s';
```

## dbt Setup

The application uses dbt Core with the PostgreSQL adapter to build and validate the business-ready analytical layer.

Install:

```bash
pip install dbt-postgres
```

Copy the `neon` output from `marketing_analytics_dbt/profiles.example.yml` into `~/.dbt/profiles.yml`
and set `NEON_DB_HOST`, `NEON_DB_USER`, `NEON_DB_PASSWORD` and `NEON_DB_NAME`. Then:

```bash
cd marketing_analytics_dbt
dbt build --target neon
```

Models build into `dbt_dev_staging` and `dbt_dev_analytics`. The Neon target grants `app_readonly`
access to `customer_analytics_approved` and sets replica identity on the customer mart for logical
replication. In an existing deployment, build the approved view with
`dbt build --target neon --select customer_analytics_approved` before deploying the app. After the
app moves to the view, remove the previous direct mart grant as the database owner.

```sql
REVOKE SELECT ON dbt_dev_analytics.customer_analytic_layer FROM app_readonly;
```

Verify that `app_readonly` can read the approved view and has no direct access to the mart through
other grants or role memberships.
## pgvector Setup

The RAG workflow uses the pgvector PostgreSQL extension to store and search embedding vectors.

After installing pgvector for the local PostgreSQL instance, enable the extension in the application database:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

```sql
CREATE TABLE ai.knowledge_chunks (
    id bigserial primary key,
    source text not null,
    category text,
    title text not null,
    content text not null,
    embedding vector(1536) not null
);
```

Load or refresh the knowledge store (rebuilds the table):

```bash
python -m app.utils.knowledge_ingestion
```

## Running the Project

### Run the Streamlit app

From the project root:

```bash
streamlit run streamlit_app.py
```

### Run the Chainlit chat app

```bash
pip install -r requirements-chainlit.txt
chainlit run chainlit_app.py
```

Use Python 3.12 or 3.13 for Chainlit (Render uses 3.12). On Python 3.14, Chainlit's `nest_asyncio` patch breaks
static files and the page logs `anyio.NoEventLoopError`. If your main `.venv` is 3.14, make a separate one, for
example on Windows:

```bash
py -3.13 -m venv .venv-chainlit
.venv-chainlit\Scripts\pip install -r requirements-chainlit.txt
.venv-chainlit\Scripts\chainlit run chainlit_app.py
```

Opens at http://localhost:8000. The Chainlit app uses the same back end as Streamlit: campaign picker
(campaign menu at the top left of the header), example-question buttons, executive summary, refresh data, charts,
and a "SQL used" panel for customer questions.

### Run the CLI

```bash
python main.py
```

None of these commands refreshes the Tableau CSV extracts.

### Deploy the Chainlit app to Render

Free hosting (including Streamlit Community Cloud) puts an idle app to sleep, so the first visitor waits for a
cold start. The Chainlit app is set up for an always-on Render service instead:

1. Render dashboard: **New → Blueprint**, then select this repository. Render reads `render.yaml`.
2. Enter the secret values (`OPENAI_API_KEY`, `OPENAI_MODEL`, optionally `OPENAI_SQL_MODEL` and `OPENAI_SUMMARY_MODEL`, `DB_HOST`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`,
   `DB_READONLY_USER`, `DB_READONLY_PASSWORD`). `DATA_SOURCE`, `ANALYTICS_SCHEMA`, `DB_PORT` and
   `DB_SSLMODE` are preset.
3. Keep the **Starter** plan (about $7/month); the free plan also sleeps when idle.

The app loads the campaign data when it starts, so the first visitor doesn't wait for the database. Neon's
free compute still pauses after a few idle minutes; the first query after that takes a little longer.
The app is public; Chainlit's password login (`@cl.password_auth_callback` + `CHAINLIT_AUTH_SECRET`) can be
added if access should be restricted.

### Compare models before switching

Answer time is mostly the OpenAI calls, so the model and reasoning effort matter most. A typical setup is a fast
model for routine answers (`OPENAI_MODEL`), a stronger one for customer SQL (`OPENAI_SQL_MODEL`, where a wrong
query means wrong numbers) and the executive summary (`OPENAI_SUMMARY_MODEL`), with `OPENAI_REASONING_EFFORT=low`.
To compare options on the app's own questions (real API calls, small cost):

```bash
python -m scripts.compare_models --models gpt-5.4,gpt-5.4-mini --efforts low,medium --sql-model gpt-5.4
```

It writes `output/model_comparison/<timestamp>.md` with a speed table and the answers side by side. Use
`DATA_SOURCE=postgres` to include customer SQL questions, and `--questions file.txt` for your own list.

### Run the tests

```bash
pytest
```

Tests use the demo CSVs and dummy OpenAI settings. The optional customer SQL tests create a synthetic
view and dedicated restricted role in a disposable local Postgres instance. Connect with a fixture
owner who can create roles.

```bash
CUSTOMER_SQL_FIXTURE_DSN=postgresql+psycopg2://fixture_owner@127.0.0.1:5432/fixture pytest tests/test_customer_sql_postgres.py
```

### Continuous integration

`.github/workflows/tests.yml` runs `pytest` on every push and pull request. It needs no secrets:
`tests/conftest.py` sets dummy OpenAI settings and CSV mode.

`.github/workflows/weekly_campaign.yml` generates a synthetic campaign into Neon and rebuilds the
dbt models. It runs manually from the Actions tab once the `DB_*` repository secrets are set.

### Refresh Tableau Extracts

Run the campaign extract workflow separately:

```bash
python -m app.extracts.campaign_extract
```

## Example Extract Logic

```python
extracts = load_sql_extracts(
    [
        "campaign_summary",
        "campaign_segment_summary",
        "analytic_layer",
    ]
)

performance_df = extracts["campaign_summary"]
segment_df = extracts["campaign_segment_summary"]
analytic_df = extracts["analytic_layer"]
```

The DataFrames are loaded directly from SQL (the dbt marts, schema set by `ANALYTICS_SCHEMA`). CSV is used as a downstream reporting format rather than as the primary source for the Python analysis.

## Design Decisions

### SQL as the primary analytical source

SQL is used to create the analytical datasets because it keeps business logic centralized, reusable, and close to the database.

### CSV as a controlled reporting artifact

CSV files are used for Tableau compatibility, portability, and point-in-time snapshots. They are not automatically regenerated each time the main application runs.

### Separate Tableau and Ask Analyst execution

The Tableau export script is intentionally separate from `main.py`. This allows a user to begin with a stable Tableau dashboard and then continue the analysis in Ask Analyst using the same approved data context.

### Validation before export

Tableau outputs are only created after the underlying campaign data passes validation. This reduces the risk of publishing incomplete or inconsistent reporting datasets.

## Versioning

The project uses Git tags and GitHub Releases for meaningful milestones.

Version sequence:

- v0.5.0  Initial Ask Analyst integration
- v0.6.0  Campaign and segment analysis
- v0.7.0  Insight Explorer and derived signals
- v0.8.0  Session management and conversational context
- v0.9.0  Visual analytics
- v1.0.0  Hosted Streamlit portfolio demo
- v1.1.0  Business-Ready Data + RAG
- v1.2.0  Neon data layer + guarded text-to-SQL for customer questions

Normal development changes should use descriptive commit messages. Tags should be reserved for meaningful project versions.

## Business Value

This project reflects a practical analytics workflow rather than a single dashboard or isolated script. It demonstrates the ability to:

- Translate business questions into analytical logic
- Build reusable SQL and Python components
- Validate data before publishing results
- Support both dashboard and conversational analysis
- Separate operational workflows to protect reporting consistency
- Communicate technical outputs in a business-friendly format

## Data Source
The project extends the PostgreSQL dvdrental sample database with simulated marketing campaign data, customer segmentation, reusable SQL extracts, validation checks, Tableau-ready datasets, and an AI-powered conversational analysis layer. It was designed to demonstrate an end-to-end analytics solution, from source data and transformation through reporting, validation, visualization, and natural-language insight generation.
The dbt project supports both PostgreSQL and Snowflake targets. Source configuration and transformation SQL were standardized for cross-platform compatibility. Snowflake implementation includes raw-data ingestion, staging and mart models, automated data-quality tests, lineage, and warehouse query inspection.

## Future Vision

- [ ] Cross-object analytical datasets
- [ ] Data-quality assistant
- [ ] AI-generated explanations aligned with visualization datasets
- [ ] Tableau dashboard integration with AI drill-through
- [ ] Additional visualization types (trend, distribution, composition)
- [ ] Retrieval-Augmented Generation (RAG) for customer-level analysis
- [ ] Multi-agent architecture for specialized analytics workflows
- [ ] Scenario planning and forecasting capabilities

## License

Copyright © 2026 Andre Ferree. All rights reserved. This repository is provided for portfolio and demonstration purposes only. No permission is granted to copy, modify, distribute, or use the source code for commercial purposes without prior written permission.
