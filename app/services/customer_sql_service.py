"""
Customer-level questions answered with guarded, model-written SQL.

The model writes one SELECT against a virtual table named `cal`. Before it
runs, the query is:

1. Parsed and validated (validate_sql): exactly one read-only query that
   references only `cal` or its own CTEs, with no dangerous functions.
2. Re-generated from the parsed tree, so the text that runs is exactly the
   text that was validated.
3. Wrapped so `cal` is the approved customer view pre-filtered to the campaigns
   in scope, with a row limit.
4. Executed as a restricted read-only database role inside a read-only
   transaction with a statement timeout.

The model selects a cohort filter. The application aggregates and formats the approved results.
"""

import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from numbers import Real

import pandas as pd
import sqlglot
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError, TimeoutError as PoolTimeout
from sqlglot import exp
from sqlglot.errors import ParseError

from app.ai.llm_client_api import generate_json
from app.ai.prompt_builder import build_prompt
from app.ai.prompt_loader import load_prompt
from app.errors import LLMServiceError
from app.services.customer_metrics import (
    AGGREGATE_ONLY,
    APPROVED_CUSTOMER_COLUMNS,
    MIN_COHORT_SIZE,
    TRANSACTION_UNAVAILABLE,
    CustomerMetric,
    cohort_filter,
    is_individual_request,
    is_transaction_measure,
    resolve_customer_metric,
)
from app.utils.database import get_analytics_schema, get_readonly_engine

logger = logging.getLogger(__name__)

VIRTUAL_TABLE = "cal"
SOURCE_TABLE = "customer_analytics_approved"
MAX_RESULT_ROWS = 20
REQUEST_SECONDS = 14
STATEMENT_SECONDS = 3
MAX_QUESTION_LENGTH = 1500
MAX_SCOPE_CAMPAIGNS = 100
REQUEST_TIMEOUT = "The customer query exceeded its time budget. Try a narrower campaign or cohort scope."
DATABASE_UNAVAILABLE = "The customer query database is unavailable. Please try again."
QUERY_FAILED = "I couldn't build a working query for that question."
_REPAIRABLE_STATES = {"42601", "42703", "42883", "22007", "22P02"}
_SAFE_LABEL = re.compile(r"[\w .,'’()/&-]{1,80}")

# Functions that could read server state, files or other databases, or
# stall the connection. The read-only role is the main protection; this is
# defence in depth.
BLOCKED_FUNCTION_PREFIXES = ("pg_", "dblink", "lo_", "query_to_xml", "txid_")
BLOCKED_FUNCTIONS = {
    "current_setting",
    "set_config",
    "copy",
    "version",
    "inet_server_addr",
    "inet_client_addr",
}

# Node types that must never appear anywhere in the query.
BLOCKED_NODES = (exp.DDL, exp.DML, exp.Command, exp.Into, exp.Lock, exp.Copy)

SQL_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "sql": {"type": "string"},
    },
    "required": ["sql"],
    "additionalProperties": False,
}


class CustomerQueryError(ValueError):
    """A SQL shape or type error eligible for one sanitized repair."""


@dataclass
class CustomerQueryResult:
    sql: str
    explanation: str
    rows: pd.DataFrame
    truncated: bool
    campaign_ids: list[str]


def _reject(reason: str) -> None:
    raise ValueError(f"The generated query was rejected: {reason}")


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower()
    return node.sql_name().lower()


def validate_sql(sql: str) -> str:
    """
    Validate model-written SQL and return it re-generated from the parse tree.

    Raises:
        ValueError: If the SQL is not a single safe read-only query on `cal`.
    """
    if not sql or not sql.strip():
        _reject("it is empty.")

    try:
        # sqlglot logs a warning when it falls back to a raw Command node.
        sqlglot_logger = logging.getLogger("sqlglot")
        previous_level = sqlglot_logger.level
        sqlglot_logger.setLevel(logging.ERROR)
        try:
            statements = [
                statement
                for statement in sqlglot.parse(sql, read="postgres")
                if statement is not None
            ]
        finally:
            sqlglot_logger.setLevel(previous_level)
    except ParseError:
        _reject("it is not valid SQL.")

    if len(statements) != 1:
        _reject("it must be exactly one statement.")

    statement = statements[0]

    if not isinstance(statement, exp.Query):
        _reject("only SELECT queries are allowed.")

    for node in statement.walk():
        if isinstance(node, BLOCKED_NODES):
            _reject(f"{type(node).__name__.upper()} is not allowed.")

        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name in BLOCKED_FUNCTIONS or name.startswith(BLOCKED_FUNCTION_PREFIXES):
                _reject(f"function {name}() is not allowed.")

    cte_names = {
        cte.alias_or_name.lower()
        for cte in statement.find_all(exp.CTE)
    }

    for table in statement.find_all(exp.Table):
        name = table.name.lower()

        if table.db or table.catalog:
            _reject("schema-qualified tables are not allowed.")

        if name != VIRTUAL_TABLE and name not in cte_names:
            _reject(f"query only {VIRTUAL_TABLE}.")

    # Re-generate without comments: what runs is exactly what was validated.
    return statement.sql(dialect="postgres", comments=False)


def build_wrapped_query(validated_sql: str) -> str:
    """Scope `cal` to the campaigns in scope and cap the number of rows."""
    schema = get_analytics_schema()

    return (
        f"WITH {VIRTUAL_TABLE} AS ("
        f"SELECT {', '.join(APPROVED_CUSTOMER_COLUMNS)} FROM {schema}.{SOURCE_TABLE} "
        f"WHERE campaign_id = ANY(:campaign_ids)"
        f") "
        f"SELECT * FROM ({validated_sql}) AS q "
        f"LIMIT {MAX_RESULT_ROWS + 1}"
    )


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError(REQUEST_TIMEOUT)
    return remaining


def execute_customer_query(
    validated_sql: str, campaign_ids: list[str], *, deadline: float | None = None,
) -> pd.DataFrame:
    """Run validated SQL as the read-only role, in a read-only transaction."""
    deadline = time.monotonic() + REQUEST_SECONDS if deadline is None else deadline
    _remaining(deadline)
    querying = False
    try:
        with get_readonly_engine().begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            timeout_ms = max(1, int(min(STATEMENT_SECONDS, _remaining(deadline)) * 1000))
            conn.exec_driver_sql(f"SET LOCAL statement_timeout = {timeout_ms}")
            querying = True
            result = conn.execute(
                text(build_wrapped_query(validated_sql)),
                {"campaign_ids": list(campaign_ids)},
            )
            rows = pd.DataFrame(result.fetchall(), columns=list(result.keys()))
    except PoolTimeout:
        raise ValueError(DATABASE_UNAVAILABLE) from None
    except DBAPIError as error:
        state = getattr(error.orig, "sqlstate", None) or getattr(error.orig, "pgcode", None)
        if state in {"57014", "55P03"}:
            raise ValueError(REQUEST_TIMEOUT) from None
        if isinstance(error, OperationalError) or error.connection_invalidated or (state or "").startswith("08"):
            raise ValueError(DATABASE_UNAVAILABLE) from None
        if querying and state in _REPAIRABLE_STATES:
            raise CustomerQueryError("Use approved filter fields and values compatible with their data types.") from None
        raise ValueError(QUERY_FAILED) from None
    _remaining(deadline)
    return rows


def _format_history(conversation_history: list[dict]) -> str:
    if not conversation_history:
        return "(none)"
    previous = conversation_history[-1]["question"]
    return previous[:MAX_QUESTION_LENGTH] if not is_individual_request(previous) else "(none)"


def _format_scope(campaign_ids: list[str], campaign_names: dict[str, str]) -> str:
    return "\n".join(
        f"- {campaign_id}: {campaign_names.get(campaign_id, 'unknown name')}"
        for campaign_id in campaign_ids
    )


def _request_sql(
    question: str,
    scope: str,
    history: str,
    previous_error: str,
    deadline: float,
) -> str:
    prompt = build_prompt(
        template=load_prompt("customer_sql"),
        variables={
            "campaign_scope": scope,
            "conversation_history": history,
            "previous_error": previous_error or "(none)",
            "question": question,
        },
    )
    try:
        reply = generate_json(
            prompt, "customer_sql", SQL_RESPONSE_SCHEMA,
            timeout_seconds=min(_remaining(deadline), 8), max_output_tokens=600,
        )
    except LLMServiceError:
        _remaining(deadline)
        raise ValueError("The customer query planner could not respond. Please try again.") from None
    return str(reply.get("sql", ""))


def _approved_rows(rows: pd.DataFrame, metric: CustomerMetric) -> pd.DataFrame:
    expected = [*metric.dimensions, *metric.projections, "disclosure_count"]
    if list(rows.columns) != expected or len(rows) > MAX_RESULT_ROWS + 1:
        raise ValueError(QUERY_FAILED)
    counts = rows["disclosure_count"]
    if not counts.map(lambda value: isinstance(value, Real) and math.isfinite(value)
                      and value >= MIN_COHORT_SIZE and value == int(value)).all():
        raise ValueError(QUERY_FAILED)
    for name in metric.dimensions:
        if not rows[name].map(lambda value: pd.isna(value) or isinstance(value, date)
                              or isinstance(value, str) and bool(_SAFE_LABEL.fullmatch(value))).all():
            raise ValueError(QUERY_FAILED)
    for name in metric.projections:
        if not rows[name].map(lambda value: pd.isna(value) or isinstance(value, (Real, Decimal))
                              and math.isfinite(value)).all():
            raise ValueError(QUERY_FAILED)
    return rows.drop(columns="disclosure_count")


def run_customer_query(
    question: str,
    campaign_ids: list[str],
    campaign_names: dict[str, str] | None = None,
    conversation_history: list[dict] | None = None,
    *,
    deadline: float | None = None,
) -> CustomerQueryResult:
    """
    Have the model write SQL for a customer-level question and run it safely.

    A database query error or incorrect cohort shape gets one retry.
    SQL safety validation and connection failures are not retried.
    """
    if not campaign_ids:
        raise ValueError("No campaign is selected for this customer question.")
    if is_transaction_measure(question):
        raise ValueError(TRANSACTION_UNAVAILABLE)
    if is_individual_request(question):
        raise ValueError(AGGREGATE_ONLY)
    if conversation_history and is_individual_request(conversation_history[-1]["question"]):
        conversation_history = []
    if len(question) > MAX_QUESTION_LENGTH or len(campaign_ids) > MAX_SCOPE_CAMPAIGNS:
        raise ValueError("Narrow the customer question or select fewer campaigns.")

    deadline = time.monotonic() + REQUEST_SECONDS if deadline is None else deadline
    scope = _format_scope(campaign_ids, campaign_names or {})
    history = _format_history(conversation_history or [])
    metric = resolve_customer_metric(question, conversation_history or [])
    if metric is None:
        raise ValueError(AGGREGATE_ONLY)
    previous_error = ""

    for attempt in (1, 2):
        raw_sql = _request_sql(question, scope, history, previous_error, deadline)
        try:
            validated_sql = validate_sql(raw_sql)
        except ValueError:
            raise ValueError("The generated query was rejected. Ask about an approved campaign cohort.") from None
        try:
            filter_clause = cohort_filter(validated_sql)
        except ValueError:
            previous_error = "Return exactly the required cohort query shape with approved filter fields."
            continue
        aggregate_sql = validate_sql(metric.aggregate(filter_clause))
        try:
            rows = execute_customer_query(aggregate_sql, campaign_ids, deadline=deadline)
        except CustomerQueryError:
            logger.warning("Customer cohort query requires repair (attempt %s).", attempt)
            previous_error = "Check approved filter fields and the types of filter values."
            continue

        rows = _approved_rows(rows, metric)
        _remaining(deadline)
        truncated = len(rows) > MAX_RESULT_ROWS

        return CustomerQueryResult(
            sql=aggregate_sql,
            explanation=metric.definition,
            rows=rows.head(MAX_RESULT_ROWS),
            truncated=truncated,
            campaign_ids=list(campaign_ids),
        )

    raise ValueError(QUERY_FAILED)


def build_customer_query_context(result: CustomerQueryResult) -> str:
    """Render only approved aggregates and application-owned definitions."""
    lines = [
        f"Campaigns in scope: {', '.join(result.campaign_ids)}",
        result.explanation,
        "",
    ]

    if result.rows.empty:
        lines.append(f"No results met the disclosure threshold of {MIN_COHORT_SIZE} distinct customers per group.")
    else:
        lines.append(result.rows.to_markdown(index=False))

        if result.truncated:
            lines.append(
                f"\nShowing the first {MAX_RESULT_ROWS} rows; the full result "
                "has more rows."
            )

    return "\n".join(lines)
