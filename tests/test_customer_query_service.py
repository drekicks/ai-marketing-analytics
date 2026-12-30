"""Verify guarded customer cohorts with a synthetic warehouse and service fakes."""

import sqlite3
from types import SimpleNamespace

import pandas as pd
import pytest
import sqlglot
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.config.settings import SessionState
from app.services import analyst_service
from app.services import customer_sql_service as service
from app.services.customer_metrics import AGGREGATE_ONLY, MIN_COHORT_SIZE

CAMPAIGN_A = "CMP-2026-003"
CAMPAIGN_B = "CMP-2026-004"
COHORT = "SELECT 1 FROM cal"


@pytest.fixture
def fake_llm(monkeypatch):
    replies, calls = [], []

    def generate(prompt, schema_name, schema, **options):
        calls.append((prompt, options))
        return {"sql": replies.pop(0)}

    monkeypatch.setattr(service, "generate_json", generate)
    return replies, calls


@pytest.fixture
def warehouse(monkeypatch):
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE source (customer_id INTEGER, campaign_id TEXT, country TEXT, "
        "conversion_flag TEXT, campaign_revenue NUMERIC, start_date TEXT, end_date TEXT)"
    )
    connection.executemany(
        "INSERT INTO source VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(i, CAMPAIGN_A, "Canada", "Y", 30, "2026-11-01", "2026-11-15") for i in range(1, 6)]
        + [(i, CAMPAIGN_B, "Canada", "Y" if i != 6 else "N", 30 if i != 6 else 0,
            "2026-11-10", "2026-11-24") for i in range(2, 8)]
        + [(8, CAMPAIGN_B, "Mexico", "N", 0, "2026-11-10", "2026-11-24")],
    )
    calls = []

    def execute(sql, campaign_ids, *, deadline):
        calls.append((sql, campaign_ids, deadline))
        query = sqlglot.transpile(sql, read="postgres", write="sqlite")[0]
        markers = ", ".join("?" for _ in campaign_ids)
        return pd.read_sql_query(
            f"WITH cal AS (SELECT * FROM source WHERE campaign_id IN ({markers})) {query}",
            connection,
            params=campaign_ids,
        )

    monkeypatch.setattr(service, "execute_customer_query", execute)
    yield calls, execute
    connection.close()


@pytest.mark.parametrize(("question", "column", "combined", "single"), [
    ("Count campaign exposures", "campaign_exposures", 12, 5),
    ("Count unique customers", "unique_customers", 8, 5),
    ("Count distinct converters", "unique_converters", 6, 5),
    ("Count converting campaign exposures", "converting_campaign_exposures", 10, 5),
])
def test_count_grain_respects_campaign_scope(fake_llm, warehouse, question, column, combined, single):
    replies, calls = fake_llm
    replies.extend([COHORT, COHORT])
    assert service.run_customer_query(question, [CAMPAIGN_A, CAMPAIGN_B]).rows.to_dict("records") == [{column: combined}]
    assert service.run_customer_query(question, [CAMPAIGN_A]).rows.to_dict("records") == [{column: single}]
    assert "customer_id" not in calls[0][0]


def test_grouped_disclosure_drops_small_cohorts(fake_llm, warehouse):
    fake_llm[0].append(COHORT)
    result = service.run_customer_query("Which countries had the most converters?", [CAMPAIGN_A, CAMPAIGN_B])
    assert result.rows.to_dict("records") == [
        {"country": "Canada", "unique_converters": 6, "unique_customers": 7, "unique_customer_conversion_rate": 0.8571},
    ]
    answer = service.build_customer_query_context(result)
    for hidden in ("Mexico", "customer_id", "disclosure_count", "SELECT"):
        assert hidden not in answer


def test_revenue_stays_at_campaign_date_grain(fake_llm, warehouse):
    fake_llm[0].append(COHORT)
    result = service.run_customer_query("What is campaign revenue across all campaigns?", [CAMPAIGN_A, CAMPAIGN_B])
    assert result.rows.sort_values("campaign_id").to_dict("records") == [
        {"campaign_id": CAMPAIGN_A, "start_date": "2026-11-01", "end_date": "2026-11-15",
         "campaign_attributed_revenue": 150},
        {"campaign_id": CAMPAIGN_B, "start_date": "2026-11-10", "end_date": "2026-11-24",
         "campaign_attributed_revenue": 150},
    ]
    assert "overlap" in service.build_customer_query_context(result)


def test_individual_requests_and_history_do_not_reach_the_planner(fake_llm, warehouse):
    with pytest.raises(ValueError, match="cohort-level aggregates"):
        service.run_customer_query("How much did customer 172 spend?", [CAMPAIGN_A])
    assert not fake_llm[1] and not warehouse[0]

    fake_llm[0].append(COHORT)
    service.run_customer_query("Count unique customers", [CAMPAIGN_A], conversation_history=[
        {"question": "How much did customer 172 spend?", "answer": "private preview"},
    ])
    assert "172" not in fake_llm[1][0][0] and "private preview" not in fake_llm[1][0][0]


def test_database_result_shape_and_size_are_checked(fake_llm, monkeypatch):
    fake_llm[0].extend([COHORT, COHORT])
    for result in (
        {"unique_customers": [4], "disclosure_count": [MIN_COHORT_SIZE - 1]},
        {"unique_customers": [5], "disclosure_count": [5], "private_preview": ["synthetic"]},
    ):
        monkeypatch.setattr(service, "execute_customer_query", lambda *args, **kwargs: pd.DataFrame(result))
        with pytest.raises(ValueError, match="couldn't build"):
            service.run_customer_query("Count unique customers", [CAMPAIGN_A])


def test_repair_is_bounded_and_excludes_raw_feedback(fake_llm, warehouse, monkeypatch, caplog):
    replies, calls = fake_llm
    replies.extend([f"{COHORT} WHERE country = 'first literal'", COHORT])
    executed, execute = warehouse
    deadlines = []

    def fail_once(sql, campaign_ids, *, deadline):
        deadlines.append(deadline)
        if len(deadlines) == 1:
            raise service.CustomerQueryError("synthetic private driver detail")
        return execute(sql, campaign_ids, deadline=deadline)

    monkeypatch.setattr(service, "execute_customer_query", fail_once)
    result = service.run_customer_query("Count unique customers", [CAMPAIGN_A])
    assert result.rows.iloc[0].unique_customers == 5
    assert len(deadlines) == 2 and deadlines[0] == deadlines[1] and len(executed) == 1
    assert all(options["timeout_seconds"] <= 8 and options["max_output_tokens"] == 600 for _, options in calls)
    assert "approved filter fields" in calls[1][0]
    assert "first literal" not in calls[1][0]
    assert "synthetic private driver detail" not in calls[1][0] + caplog.text


def test_cohort_shape_is_validated_before_database_execution(fake_llm, warehouse):
    fake_llm[0].extend(["SELECT country FROM cal", f"{COHORT} WHERE country = 'Canada'"])
    result = service.run_customer_query("Count unique customers", [CAMPAIGN_A])
    assert result.rows.iloc[0].unique_customers == 5
    assert len(warehouse[0]) == 1


def test_expired_request_stops_before_second_model_call(fake_llm, monkeypatch):
    fake_llm[0].extend([COHORT, COHORT])
    ticks = iter([0, 1, service.REQUEST_SECONDS + 1])
    monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: next(ticks)))

    def failed_query(*args, **kwargs):
        raise service.CustomerQueryError("repairable")

    monkeypatch.setattr(service, "execute_customer_query", failed_query)
    with pytest.raises(ValueError, match="time budget"):
        service.run_customer_query("Count unique customers", [CAMPAIGN_A])
    assert len(fake_llm[1]) == 1


@pytest.mark.parametrize(("state", "error_type", "message"), [
    ("42703", ProgrammingError, "approved filter fields"),
    ("57014", OperationalError, "time budget"),
    ("08006", OperationalError, "database is unavailable"),
    ("42501", ProgrammingError, "couldn't build"),
])
def test_driver_errors_are_classified_and_redacted(monkeypatch, state, error_type, message):
    class DriverError(Exception):
        sqlstate = state

    class Connection:
        def exec_driver_sql(self, sql):
            pass

        def execute(self, statement, params):
            raise error_type("hidden SQL", {}, DriverError("synthetic private detail"))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(service, "get_readonly_engine", lambda: SimpleNamespace(begin=Connection))
    with pytest.raises(ValueError, match=message) as error:
        service.execute_customer_query(COHORT, [CAMPAIGN_A])
    assert "synthetic private detail" not in str(error.value)
    assert (type(error.value) is service.CustomerQueryError) == (state == "42703")


def test_customer_answer_does_not_pass_query_results_to_model(fake_llm, warehouse, monkeypatch):
    fake_llm[0].append(COHORT)
    monkeypatch.setattr(analyst_service, "DATA_SOURCE", "postgres")
    monkeypatch.setattr(analyst_service, "ask_analyst", lambda **kwargs: pytest.fail("Unexpected interpretation call"))
    result = analyst_service.process_analyst_question(
        question="How many customers converted in Canada?",
        session_state=SessionState(active_campaign_id=CAMPAIGN_B),
        default_campaign_id=CAMPAIGN_B,
        valid_campaign_ids=[CAMPAIGN_A, CAMPAIGN_B],
        conversation_history=[],
    )
    assert result.sql is None and "unique_converters" in result.answer
    assert "SELECT" not in result.answer


@pytest.mark.parametrize(("question", "scope"), [
    ("How many customers converted in CMP-2026-003?", [CAMPAIGN_A]),
    ("Across all campaigns, how many customers converted?", None),
])
def test_customer_route_passes_the_requested_campaign_scope(question, scope, monkeypatch):
    selected = []

    def run(**kwargs):
        selected.extend(kwargs["campaign_ids"])
        return service.CustomerQueryResult("", "", pd.DataFrame(), False, selected)

    monkeypatch.setattr(analyst_service, "DATA_SOURCE", "postgres")
    monkeypatch.setattr(analyst_service, "run_customer_query", run)
    analyst_service.process_analyst_question(
        question=question,
        session_state=SessionState(active_campaign_id=CAMPAIGN_B),
        default_campaign_id=CAMPAIGN_B,
        valid_campaign_ids=[CAMPAIGN_A, CAMPAIGN_B],
        conversation_history=[],
    )
    expected = scope or analyst_service.get_campaign_data().summary["campaign_id"].unique()
    assert set(selected) == set(expected)
