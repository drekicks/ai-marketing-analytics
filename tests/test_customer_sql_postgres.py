"""Exercise the approved view using an isolated owner connection and a restricted test role."""

import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from app.services import customer_sql_service as service

OWNER_DSN = os.getenv("CUSTOMER_SQL_FIXTURE_DSN")
pytestmark = pytest.mark.skipif(not OWNER_DSN, reason="Set CUSTOMER_SQL_FIXTURE_DSN to a disposable local Postgres database.")
CAMPAIGN = "CMP-2026-004"


@pytest.fixture
def restricted_postgres(monkeypatch):
    from sqlalchemy.engine import make_url

    owner = create_engine(OWNER_DSN)
    assert make_url(OWNER_DSN).host in {"localhost", "127.0.0.1", "::1"}, "Use a local disposable fixture."
    suffix = uuid4().hex[:12]
    schema, role = f"customer_fixture_{suffix}", f"customer_reader_{suffix}"
    view_path = Path(__file__).resolve().parents[1] / "marketing_analytics_dbt/models/marts/customer_analytics_approved.sql"
    view_sql = view_path.read_text(encoding="utf-8").split("select\n", 1)[1]
    view_sql = "select\n" + view_sql.replace("{{ ref('customer_analytic_layer') }}", f"{schema}.customer_analytic_layer")
    with owner.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
        conn.exec_driver_sql(f"CREATE ROLE {role} LOGIN")
        conn.exec_driver_sql(f"""
            CREATE TABLE {schema}.customer_analytic_layer AS
            SELECT id AS customer_id, '{CAMPAIGN}'::text AS campaign_id,
                date '2026-12-01' AS start_date, date '2026-12-07' AS end_date,
                CASE WHEN id = 7 THEN 'Mexico' ELSE 'Canada' END AS country,
                'High Value'::text AS customer_tier, 'Champion'::text AS customer_segment,
                'Champion'::text AS primary_segment, 'TEST'::text AS treatment_group,
                'Active'::text AS recency_segment, 'Action'::text AS fav_film_ctgry,
                'High Engagement'::text AS category_engagement_tier,
                'Y'::text AS conversion_flag, 10::numeric AS campaign_revenue,
                'synthetic-only'::text AS private_field
            FROM generate_series(1,7) AS fixture(id)
        """)
        conn.exec_driver_sql(f"CREATE VIEW {schema}.customer_analytics_approved AS {view_sql}")
        conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA {schema} TO {role}")
        conn.exec_driver_sql(f"GRANT SELECT ON {schema}.customer_analytics_approved TO {role}")
        conn.exec_driver_sql(f"REVOKE ALL ON {schema}.customer_analytic_layer FROM {role}")

    reader = create_engine(make_url(OWNER_DSN).set(username=role))
    monkeypatch.setenv("ANALYTICS_SCHEMA", schema)
    monkeypatch.setattr(service, "get_readonly_engine", lambda: reader)
    monkeypatch.setattr(service, "generate_json", lambda *args, **kwargs: {"sql": "SELECT 1 FROM cal"})
    try:
        yield owner, reader, schema
    finally:
        reader.dispose()
        with owner.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
            conn.exec_driver_sql(f"DROP ROLE {role}")
        owner.dispose()


def test_restricted_role_sees_only_approved_columns(restricted_postgres):
    _, reader, schema = restricted_postgres
    with reader.connect() as conn:
        columns = conn.execute(text(f"select * from {schema}.customer_analytics_approved limit 0")).keys()
        assert list(columns) == list(service.APPROVED_CUSTOMER_COLUMNS)
    with reader.connect() as conn, pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(text(f"select count(*) from {schema}.customer_analytic_layer"))


def test_restricted_role_cannot_write_to_view(restricted_postgres):
    _, reader, schema = restricted_postgres
    with reader.begin() as conn, pytest.raises(ProgrammingError, match="permission denied"):
        conn.execute(text(f"delete from {schema}.customer_analytics_approved where false"))


def test_postgres_aggregation_suppresses_small_groups(restricted_postgres):
    result = service.run_customer_query("Count unique converters by country", [CAMPAIGN])
    assert result.rows.to_dict("records") == [
        {"country": "Canada", "unique_converters": 6, "unique_customers": 6, "unique_customer_conversion_rate": 1},
    ]
    assert "Mexico" not in service.build_customer_query_context(result)


def test_statement_timeout_under_lock_does_not_retry(restricted_postgres, monkeypatch):
    owner, _, schema = restricted_postgres
    monkeypatch.setattr(service, "STATEMENT_SECONDS", 0.05)
    requests = []

    def plan(*args, **kwargs):
        requests.append(1)
        return {"sql": "SELECT 1 FROM cal"}

    monkeypatch.setattr(service, "generate_json", plan)
    with owner.begin() as conn:
        conn.exec_driver_sql(f"LOCK TABLE {schema}.customer_analytic_layer IN ACCESS EXCLUSIVE MODE")
        with pytest.raises(ValueError, match="time budget"):
            service.run_customer_query("Count unique customers", [CAMPAIGN])
    assert requests == [1]


def test_repairable_filter_error_gets_sanitized_feedback(restricted_postgres, monkeypatch):
    calls = []
    replies = iter(["SELECT 1 FROM cal WHERE start_date = 'fixture-invalid-date'", "SELECT 1 FROM cal"])

    def plan(prompt, *args, **kwargs):
        calls.append(prompt)
        return {"sql": next(replies)}

    monkeypatch.setattr(service, "generate_json", plan)
    result = service.run_customer_query("Count unique customers", [CAMPAIGN])
    assert result.rows.iloc[0].unique_customers == 7
    assert len(calls) == 2
    assert "Check approved filter fields" in calls[1]
    assert "fixture-invalid-date" not in calls[1]
