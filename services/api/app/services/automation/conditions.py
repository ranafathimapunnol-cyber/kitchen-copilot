"""Condition groups for automation rules: validation and evaluation.

A rule's conditions:

    {"logic": "AND" | "OR",
     "groups": [{"logic": "AND" | "OR",
                 "conditions": [{"metric": "waste_percent", "operator": "gt", "value": "15"}]}]}

Every metric belongs to the rule's data source (sources.py) and has a kind:

    number   a quantity, count or amount (Decimal)
    percent  a percentage, 0-100 and beyond (Decimal)
    money    an amount in rupees (Decimal)
    days     a whole number of days (Decimal)
    date     a calendar date; the value is an ISO date or "today", "today-7",
             "today+3" (the campus's today)
    status   one of the metric's listed values; only equals / not equals

A metric that has no value for a subject (for example a waste percentage
when nothing was used) never meets a condition: there is nothing to compare,
so no alert is raised on missing data.

Pure: no database, so the rules are unit-tested directly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

OPERATORS = {
    "eq": "equals", "ne": "does not equal", "gt": "is greater than", "lt": "is less than",
    "gte": "is at least", "lte": "is at most",
}
SYMBOLS = {"eq": "=", "ne": "≠", "gt": ">", "lt": "<", "gte": "≥", "lte": "≤"}
KINDS = ("number", "money", "percent", "days", "date", "status")
MAX_GROUPS = 5
MAX_CONDITIONS = 10
RELATIVE = re.compile(r"^today(?:([+-])(\d{1,4}))?$")


class ConditionError(ValueError):
    """A condition set that cannot be used; the message is shown to the user."""


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    kind: str
    unit: str | None = None
    choices: tuple[str, ...] = ()
    description: str = ""


def parse_value(metric: Metric, raw, today: date):
    """The comparison value for a metric, or ConditionError."""
    text = str(raw).strip() if raw is not None else ""
    if not text:
        raise ConditionError(f"Enter a value for “{metric.label}”.")
    if metric.kind == "status":
        value = text.upper()
        if metric.choices and value not in metric.choices:
            raise ConditionError(f"“{metric.label}” must be one of: {', '.join(metric.choices)}.")
        return value
    if metric.kind == "date":
        match = RELATIVE.match(text.lower())
        if match:
            sign, days = match.groups()
            offset = int(days or 0) * (-1 if sign == "-" else 1)
            return today + timedelta(days=offset)
        try:
            return date.fromisoformat(text)
        except ValueError:
            raise ConditionError(f"“{metric.label}” needs a date (YYYY-MM-DD) or today, today-7, today+3.") from None
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ConditionError(f"“{metric.label}” needs a number.") from None
    if not number.is_finite():
        raise ConditionError(f"“{metric.label}” needs a number.")
    if metric.kind == "days" and number != number.to_integral_value():
        raise ConditionError(f"“{metric.label}” needs a whole number of days.")
    return number


def validate(conditions: dict | None, metrics: dict[str, Metric], today: date) -> dict:
    """A tidy copy of the conditions, or ConditionError."""
    if not isinstance(conditions, dict):
        raise ConditionError("Add at least one condition.")
    logic = str(conditions.get("logic", "AND")).upper()
    groups = conditions.get("groups")
    if logic not in ("AND", "OR"):
        raise ConditionError("Groups are combined with AND or OR.")
    if not isinstance(groups, list) or not groups:
        raise ConditionError("Add at least one condition.")
    if len(groups) > MAX_GROUPS:
        raise ConditionError(f"Use at most {MAX_GROUPS} condition groups.")
    tidy_groups = []
    for group in groups:
        if not isinstance(group, dict):
            raise ConditionError("A condition group is malformed.")
        group_logic = str(group.get("logic", "AND")).upper()
        if group_logic not in ("AND", "OR"):
            raise ConditionError("Conditions in a group are combined with AND or OR.")
        items = group.get("conditions")
        if not isinstance(items, list) or not items:
            raise ConditionError("Every group needs at least one condition.")
        if len(items) > MAX_CONDITIONS:
            raise ConditionError(f"Use at most {MAX_CONDITIONS} conditions in a group.")
        tidy = []
        for item in items:
            if not isinstance(item, dict):
                raise ConditionError("A condition is malformed.")
            metric = metrics.get(str(item.get("metric", "")))
            if metric is None:
                raise ConditionError("Choose what each condition measures from the data source's list.")
            operator = str(item.get("operator", ""))
            if operator not in OPERATORS:
                raise ConditionError("Choose a comparison for every condition.")
            if metric.kind == "status" and operator not in ("eq", "ne"):
                raise ConditionError(f"“{metric.label}” can only be compared with equals or does not equal.")
            parse_value(metric, item.get("value"), today)
            tidy.append({"metric": metric.key, "operator": operator, "value": str(item.get("value")).strip()})
        tidy_groups.append({"logic": group_logic, "conditions": tidy})
    return {"logic": logic, "groups": tidy_groups}


def compare(actual, operator: str, expected) -> bool:
    if actual is None:
        return False
    if operator == "eq":
        return actual == expected
    if operator == "ne":
        return actual != expected
    if operator == "gt":
        return actual > expected
    if operator == "lt":
        return actual < expected
    if operator == "gte":
        return actual >= expected
    if operator == "lte":
        return actual <= expected
    raise ConditionError(f"Unknown comparison {operator}.")


def _actual(metric: Metric, value):
    if value is None:
        return None
    if metric.kind == "status":
        return str(value).upper()
    if metric.kind == "date":
        return value if isinstance(value, date) else date.fromisoformat(str(value))
    return value if isinstance(value, Decimal) else Decimal(str(value))


def evaluate(conditions: dict, metrics: dict[str, Metric], values: dict, today: date) -> tuple[bool, list[dict]]:
    """Whether a subject's values meet the conditions, and each condition's
    outcome (for the alert's explanation and the preview)."""
    outcomes: list[dict] = []
    group_results = []
    for group in conditions["groups"]:
        results = []
        for item in group["conditions"]:
            metric = metrics[item["metric"]]
            expected = parse_value(metric, item["value"], today)
            actual = _actual(metric, values.get(metric.key))
            met = compare(actual, item["operator"], expected)
            results.append(met)
            outcomes.append({"metric": metric.key, "label": metric.label, "operator": item["operator"],
                             "expected": item["value"], "actual": display(metric, values.get(metric.key)),
                             "met": met})
        group_results.append(all(results) if group["logic"] == "AND" else any(results))
    matched = all(group_results) if conditions["logic"] == "AND" else any(group_results)
    return matched, outcomes


def display(metric: Metric, value) -> str | None:
    if value is None:
        return None
    if metric.kind == "date":
        return value.isoformat() if isinstance(value, date) else str(value)
    if metric.kind == "status":
        return str(value)
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    if metric.kind == "money":
        return f"₹{number.quantize(Decimal('0.01')):,}"
    text = f"{number.quantize(Decimal('0.01')) if metric.kind == 'percent' else number.normalize():f}"
    if metric.kind == "percent":
        return f"{text}%"
    if metric.kind == "days":
        return f"{text} day{'s' if number != 1 else ''}"
    return f"{text} {metric.unit}".strip() if metric.unit else text


def describe(conditions: dict, metrics: dict[str, Metric]) -> str:
    """"Waste percentage > 15 AND Waste cost > 500"."""
    parts = []
    for group in conditions.get("groups", []):
        inner = f" {group['logic']} ".join(
            f"{metrics[c['metric']].label if c['metric'] in metrics else c['metric']} {SYMBOLS.get(c['operator'], c['operator'])} "
            f"{c['value']}" for c in group["conditions"])
        parts.append(f"({inner})" if len(group["conditions"]) > 1 and len(conditions["groups"]) > 1 else inner)
    return f" {conditions.get('logic', 'AND')} ".join(parts)
