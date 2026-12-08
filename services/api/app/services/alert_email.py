"""What an alert email shows about its alert (owner request 6 Dec 2026).

One function for both kinds of rule, so every alert email (automation
rules and the classic rules) carries the same details in the same layout:
category, condition, the measured value, the affected record, when it was
triggered and its current status. Values come only from the stored alert
and rule; anything missing is left out of the email rather than invented.
"""

from __future__ import annotations

from datetime import timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy.orm import Session

from app.core.clock import campus_timezone
from app.models.kitchen_ops import Alert, AlertRule

CLASSIC_CATEGORY = {"LOW_STOCK": "low stock", "OUT_OF_STOCK": "out of stock", "NEAR_EXPIRY": "stock expiry",
                    "HYGIENE_FAIL": "hygiene inspection", "TASK_OVERDUE": "overdue task", "WASTE_LIMIT": "food waste"}
CLASSIC_LINK = {"LOW_STOCK": "/dashboard/items", "OUT_OF_STOCK": "/dashboard/items", "NEAR_EXPIRY": "/dashboard/items",
                "TASK_OVERDUE": "/dashboard/tasks", "WASTE_LIMIT": "/dashboard/waste"}


def _num(value) -> str:
    """3.000 -> "3"; 2.50 -> "2.5"; anything unreadable as given."""
    try:
        return format(Decimal(str(value)).normalize(), "f")
    except (InvalidOperation, ValueError):
        return str(value)


def _money(value) -> str:
    try:
        return f"₹{Decimal(str(value)):,.2f}"
    except (InvalidOperation, ValueError):
        return str(value)


def triggered_text(alert: Alert) -> str | None:
    if not alert.triggered_at:
        return None
    moment = alert.triggered_at
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    local = moment.astimezone(campus_timezone())
    return f"{local.strftime('%d %b %Y, %H:%M')} {local.tzname() or ''}".strip()


def _classic(alert: Alert, rule: AlertRule) -> dict:
    ctx = alert.context or {}
    kind = rule.condition_type
    unit = ctx.get("unit") or ""
    condition = facts = None
    if kind == "LOW_STOCK":
        condition = (f"Stock at or below {_num(ctx['limit'])} {unit}".strip() if ctx.get("limit")
                     else "Stock at or below the item minimum")
        facts = [("Stock on hand", f"{_num(ctx['balance'])} {unit}".strip())] if ctx.get("balance") else None
    elif kind == "OUT_OF_STOCK":
        condition = "No stock left"
        facts = [("Stock on hand", f"{_num(ctx['balance'])} {unit}".strip())] if ctx.get("balance") else None
    elif kind == "NEAR_EXPIRY":
        condition = f"Expires within {_num(rule.threshold or 7)} days"
        facts = [("Expiry date", ctx["expiry_date"])] if ctx.get("expiry_date") else None
    elif kind == "TASK_OVERDUE":
        condition = f"Task {_num(rule.threshold or 0)} or more days overdue"
        facts = [("Due date", ctx["due_date"])] if ctx.get("due_date") else None
    elif kind == "WASTE_LIMIT":
        money = ctx.get("measure") != "QUANTITY"
        limit = ctx.get("limit")
        shown = (lambda v: _money(v) if money else f"{_num(v)} {unit}".strip())
        condition = f"Waste above {shown(limit)}" if limit else "Waste above the limit"
        facts = [("Waste", shown(ctx["total"]))] if ctx.get("total") else None
    elif kind == "HYGIENE_FAIL":
        condition = "A hygiene inspection is failed"
    record = alert.title.split(": ", 1)[1] if ": " in (alert.title or "") else None
    return {"category": CLASSIC_CATEGORY.get(kind), "condition": condition, "facts": facts or [],
            "record": record, "record_link": CLASSIC_LINK.get(kind)}


def _automation(alert: Alert, rule: AlertRule) -> dict:
    from app.services.automation import conditions as cond
    from app.services.automation.sources import SOURCES

    ctx = alert.context or {}
    source = SOURCES.get(rule.data_source or "")
    condition = None
    if source and rule.conditions:
        try:
            condition = cond.describe(rule.conditions, source.metrics)
        except Exception:  # noqa: BLE001 - an old or odd condition never stops the email
            condition = None
        if condition and rule.window_days:
            condition += " today" if rule.window_days == 1 else f" over the last {rule.window_days} days"
    facts = [(o.get("label"), o.get("actual") or "No value") for o in ctx.get("outcomes", []) if o.get("label")]
    return {"category": source.label if source else None, "condition": condition, "facts": facts,
            "record": ctx.get("subject"), "record_link": ctx.get("link")}


def details(db: Session, alert: Alert, rule: AlertRule | None) -> dict:
    """Keyword arguments for templates.render() beyond the alert's title,
    message, severity and campus."""
    base = {"rule": rule.name if rule else None, "triggered": triggered_text(alert), "status": alert.status}
    if rule is None:
        return {**base, "category": None, "condition": None, "facts": [], "record": None, "record_link": None}
    extra = _automation(alert, rule) if rule.condition_type == "CUSTOM" else _classic(alert, rule)
    return {**base, **extra}
