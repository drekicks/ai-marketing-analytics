# Marketing Analytics dbt

Staging views and mart tables for the AI Marketing Analytics Assistant, built on the
DVD-rental (Sakila) sample database plus synthetic campaign results.

## Build

Run from this directory with a profile configured (copy `profiles.example.yml`).

| Purpose | Command |
| --- | --- |
| Build and test everything | `dbt build --selector crm --target neon` |
| Inspect the selection | `dbt ls --selector crm` |

## Layout

- `models/staging/`: one view per raw table (`stg_<table>.sql`), renaming raw abbreviations.
- `models/marts/`: campaign, segment, goal and customer-level tables the app reads.
- `tests/`: singular data tests (`assert_<model>_<check>.sql`).
- `knowledge/`: markdown definitions loaded into pgvector for the app's RAG answers.
- `macros/ratio.sql`: null-safe float division.
