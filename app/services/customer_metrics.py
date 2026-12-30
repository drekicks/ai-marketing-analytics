"""Resolve CRM measures whose aggregation grain must be set by the application."""

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

_MEASURE_REQUEST = re.compile(
    r"\b(?:how many|count|number of|total|audience size|unique|distinct|deduplicat\w*|"
    r"what (?:is|was|were)|most|fewest|breakdown)\b"
)
_PEOPLE = re.compile(r"\b(?:people|persons?|customers?|converters?|unique audience)\b")
_COUNT_REQUEST = re.compile(r"\b(?:how many|count|number of|total|unique|distinct|deduplicat\w*)\b")
_EXPOSURES = re.compile(r"\b(?:campaign exposures?|audience exposures?|customer[- ]campaign (?:rows|exposures?|assignments))\b")
_CONVERTED = re.compile(r"\b(?:convert(?:ed|ers?|ing)|conversions?)\b")
_NON_CONVERTERS = re.compile(r"\b(?:non[- ]converters?|not convert|never converted|unconverted)\b")
_OTHER_MEASURE = re.compile(r"\b(?:rate|lift|roi|average|per converter)\b")
_REVENUE = re.compile(r"\b(?:revenue|spent|spend|spenders?)\b")
_TRANSACTION_MEASURE = re.compile(
    r"\b(?:transactions?|order (?:count|history|value)|purchase history|rental history|"
    r"number of (?:orders|rentals|purchases)|how many (?:orders|rentals|purchases)|"
    r"(?:actual|lifetime|calendar[- ]period|company[- ]wide) (?:sales|revenue|customer spend|spend)|"
    r"(?:sales|revenue|spend) (?:by|per) (?:day|week|month|quarter|year))\b"
)
_TRANSACTION_DATES = re.compile(
    r"\b(?:yesterday|today|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|"
    r"(?:last|this|previous|past)\s+(?:\d+\s+)?(?:days?|weeks?|months?|quarters?|years?))\b"
)
_GROUP_REQUEST = re.compile(r"\b(?:by|per|for each|which)\s+(?:each\s+)?")
_GROUPS = {
    "campaign": "campaign_id",
    "countries": "country",
    "country": "country",
    "customer tier": "customer_tier",
    "tier": "customer_tier",
    "customer segment": "customer_segment",
    "segment": "customer_segment",
    "primary segment": "primary_segment",
    "treatment group": "treatment_group",
    "group": "treatment_group",
    "recency segment": "recency_segment",
    "favorite film category": "fav_film_ctgry",
    "favourite film category": "fav_film_ctgry",
    "category engagement tier": "category_engagement_tier",
}
COHORT_DIMENSIONS = frozenset(_GROUPS.values()) | {"start_date", "end_date"}
APPROVED_CUSTOMER_COLUMNS = (
    "customer_id", "campaign_id", "start_date", "end_date", "country", "customer_tier", "customer_segment",
    "primary_segment", "treatment_group", "recency_segment", "fav_film_ctgry", "category_engagement_tier",
    "conversion_flag", "campaign_revenue",
)
MIN_COHORT_SIZE = 5
AGGREGATE_ONLY = (
    "Customer analysis supports campaign-level or cohort-level aggregates. "
    "Ask for counts, conversion rates, or campaign-attributed revenue for a group of customers."
)
_PERSON_REQUEST = re.compile(
    r"\bcustomer\s*(?:id\s*)?#?\s*\d+\b|\b(?:individual|specific|named) customers?\b"
    r"|\b(?:list|which|show me|top(?: \d+)?)\s+(?:the\s+)?customers?\b|\bwho\b.*\b(?:spent|converted)\b"
    r"|\b(?:by|per|each) customer\b(?!\s+(?:tier|segment)\b)|\bspenders?\b"
)
_GROUP_NAME = re.compile(r"(?:" + "|".join(map(re.escape, _GROUPS)) + r")s?\b")
_COUNTS_BY_CUSTOMER_ATTRIBUTE = re.compile(
    r"\bconversions?\b.*\b(?:by|per)\s+(?:country|tier|customer tier|treatment group|recency segment)\b"
)

TRANSACTION_UNAVAILABLE = (
    "The CRM campaign data has campaign-level purchase outcomes and campaign-attributed revenue. "
    "Transaction counts, transaction dates, and deduplicated sales or customer spend across "
    "overlapping campaign windows are unavailable."
)
REVENUE_BASIS = (
    "Campaign-attributed revenue is recorded for each campaign's start and end dates. "
    "A purchase can contribute to more than one campaign when windows overlap, so these campaign "
    "figures cannot establish a deduplicated sales total."
)
_EXPRESSIONS = {
    "campaign_exposures": "COUNT(*)",
    "converting_campaign_exposures": "COUNT(*) FILTER (WHERE conversion_flag = 'Y')",
    "unique_customers": "COUNT(DISTINCT customer_id)",
    "unique_converters": "COUNT(DISTINCT customer_id) FILTER (WHERE conversion_flag = 'Y')",
    "campaign_attributed_revenue": "ROUND(COALESCE(SUM(campaign_revenue), 0)::numeric, 2)",
    "unique_customer_conversion_rate": (
        "ROUND(1.0 * (COUNT(DISTINCT customer_id) FILTER (WHERE conversion_flag = 'Y')) "
        "/ NULLIF(COUNT(DISTINCT customer_id), 0), 4)"
    ),
    "exposure_conversion_rate": (
        "ROUND(1.0 * (COUNT(*) FILTER (WHERE conversion_flag = 'Y')) / NULLIF(COUNT(*), 0), 4)"
    ),
}
_DEFINITIONS = {
    "campaign_exposures": "Campaign exposures count customer–campaign assignments, including holdouts.",
    "converting_campaign_exposures": "Converting campaign exposures count assignments marked converted.",
    "unique_customers": "Unique customers count each customer ID once within the requested group.",
    "unique_converters": "Unique converters count each customer ID with at least one conversion within the requested group.",
    "campaign_attributed_revenue": REVENUE_BASIS,
    "unique_customer_conversion_rate": "Unique converters divided by distinct customers in the cohort.",
    "exposure_conversion_rate": "Converting customer–campaign assignments divided by all assignments in the cohort.",
}


@dataclass(frozen=True)
class CustomerMetric:
    measures: tuple[str, ...]
    groups: tuple[str, ...]

    @property
    def definition(self) -> str:
        return " ".join(_DEFINITIONS[measure] for measure in self.measures)

    @property
    def dimensions(self) -> tuple[str, ...]:
        group_columns = list(self.groups)
        if "campaign_attributed_revenue" in self.measures:
            group_columns = list(dict.fromkeys(["campaign_id", "start_date", "end_date", *group_columns]))
        return tuple(group_columns)

    @property
    def projections(self) -> dict[str, str]:
        projections = {measure: _EXPRESSIONS[measure] for measure in self.measures}
        if self.dimensions:
            for audience, converters, rate in (
                ("unique_customers", "unique_converters", "unique_customer_conversion_rate"),
                ("campaign_exposures", "converting_campaign_exposures", "exposure_conversion_rate"),
            ):
                if audience in projections or converters in projections:
                    projections.setdefault(audience, _EXPRESSIONS[audience])
                    projections[rate] = _EXPRESSIONS[rate]
        return projections

    def aggregate(self, filter_clause: str) -> str:
        """Apply fixed aggregates and suppress small groups before fetching results."""
        items = [
            *self.dimensions,
            *(f"{formula} AS {alias}" for alias, formula in self.projections.items()),
            "COUNT(DISTINCT customer_id) AS disclosure_count",
        ]
        statement = f"SELECT {', '.join(items)} FROM cal"
        if filter_clause:
            statement += f" {filter_clause}"
        if self.dimensions:
            statement += f" GROUP BY {', '.join(self.dimensions)}"
        statement += f" HAVING COUNT(DISTINCT customer_id) >= {MIN_COHORT_SIZE}"
        if "campaign_attributed_revenue" in self.measures:
            statement += f" AND COUNT(DISTINCT customer_id) FILTER (WHERE campaign_revenue <> 0) >= {MIN_COHORT_SIZE}"
        return statement + f" ORDER BY {self.measures[0]} DESC"


def is_transaction_measure(question: str) -> bool:
    normalized = question.casefold()
    return bool(
        _TRANSACTION_MEASURE.search(normalized)
        or (_REVENUE.search(normalized) and _TRANSACTION_DATES.search(normalized)
            and not re.search(r"\bcampaigns?\s+(?:started?|ended?|running|active)\b", normalized))
    )


def is_individual_request(question: str) -> bool:
    return bool(_PERSON_REQUEST.search(question.casefold()))


def mentions_customer_metric(question: str) -> bool:
    normalized = question.casefold()
    return bool(
        _EXPOSURES.search(normalized)
        or _COUNTS_BY_CUSTOMER_ATTRIBUTE.search(normalized)
        or (_COUNT_REQUEST.search(normalized) and _PEOPLE.search(normalized) and not _OTHER_MEASURE.search(normalized))
    )


def resolve_customer_metric(question: str, history: list[dict]) -> CustomerMetric | None:
    normalized = question.casefold()
    if (
        not (_MEASURE_REQUEST.search(normalized) or _REVENUE.search(normalized) or _EXPOSURES.search(normalized))
        and history
        and re.match(r"\s*(?:what about|how about|and|same for)\b", normalized)
    ):
        return resolve_customer_metric(history[-1]["question"], [])
    is_rate = bool(re.search(r"\bconversion rates?\b", normalized))
    if _NON_CONVERTERS.search(normalized) or (_OTHER_MEASURE.search(normalized) and not is_rate):
        return None

    converted = bool(_CONVERTED.search(normalized))
    measures = []
    if is_rate:
        measures.append("unique_customer_conversion_rate" if _PEOPLE.search(normalized) else "exposure_conversion_rate")
    elif _EXPOSURES.search(normalized) or _COUNTS_BY_CUSTOMER_ATTRIBUTE.search(normalized):
        converted_exposures = re.search(r"\b(?:converting|converted)\s+(?:campaign\s+)?exposures?\b", normalized)
        only_exposures = not _PEOPLE.search(normalized)
        measures.append("converting_campaign_exposures" if converted_exposures or (converted and only_exposures)
                        else "campaign_exposures")
    if not is_rate and _MEASURE_REQUEST.search(normalized) and _PEOPLE.search(normalized):
        both_people_counts = re.search(r"\b(?:customers?|people)\s*(?:,|and)\s*(?:unique |distinct )?converters?\b", normalized)
        if both_people_counts or not converted:
            measures.append("unique_customers")
        if converted:
            measures.append("unique_converters")
    if _REVENUE.search(normalized) and not measures:
        measures.append("campaign_attributed_revenue")
    if not measures:
        return None

    groups = []
    for marker in _GROUP_REQUEST.finditer(normalized):
        name = _GROUP_NAME.match(normalized, marker.end())
        if name:
            group = name[0] if name[0] in _GROUPS else name[0].removesuffix("s")
            groups.append(_GROUPS[group])
    if re.search(r"\b(?:test vs\.? control|test versus control|test and control separately)\b", normalized):
        groups.append("treatment_group")
    campaign_ids = set(re.findall(r"\bcmp-\d+(?:-\d+)*\b", normalized))
    if len(campaign_ids) > 1 and re.search(r"\b(?:compare|versus|vs)\b", normalized):
        groups.append("campaign_id")
    return CustomerMetric(tuple(measures), tuple(dict.fromkeys(groups)))


def cohort_filter(validated_sql: str) -> str:
    """Accept only a row filter over the already scoped campaign table."""
    query = sqlglot.parse_one(validated_sql, read="postgres")
    if not isinstance(query, exp.Select) or any(
        value is not None for key, value in query.args.items() if key not in {"expressions", "from_", "from", "where"}
    ):
        raise ValueError("Select a cohort from cal with only a WHERE filter.")
    if len(query.expressions) != 1:
        raise ValueError("Use SELECT 1 to describe the cohort filter.")
    projection = query.expressions[0]
    if not isinstance(projection, exp.Literal) or projection.is_string or projection.this != "1":
        raise ValueError("Use SELECT 1 to describe the cohort filter.")
    source = query.args.get("from_", query.args.get("from"))
    if source is None or not isinstance(source.this, exp.Table) or source.this.name != "cal" or source.this.alias:
        raise ValueError("Select the cohort directly from cal.")
    where = query.args.get("where")
    if where is None:
        return ""
    allowed_nodes = (
        exp.Where, exp.Column, exp.Identifier, exp.Literal, exp.Null, exp.Paren,
        exp.And, exp.Or, exp.Not, exp.EQ, exp.NEQ, exp.Is, exp.In, exp.Like, exp.ILike,
    )
    if any(not isinstance(node, allowed_nodes) for node in where.walk()) or any(
        column.table or column.name not in COHORT_DIMENSIONS for column in where.find_all(exp.Column)
    ):
        raise ValueError("Use approved cohort fields and simple equality or text filters.")
    return where.sql(dialect="postgres")
