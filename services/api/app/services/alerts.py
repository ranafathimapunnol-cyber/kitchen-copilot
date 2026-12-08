"""Alert rules: evaluation on real campus data, and the actions they trigger.

Evaluation (evaluate_campus) checks every enabled rule of one campus and
creates an Alert for each subject that meets the rule's condition:

  HYGIENE_FAIL   a failed hygiene inspection in the last `period_days` (30)
                 days, of one staff member or anyone.
  LOW_STOCK      stock above zero and below the item's minimum stock, or at
                 or below `threshold` when one is set.
  OUT_OF_STOCK   stock at or below zero for an item that has had stock
                 movements (items never stocked are not reported).
  NEAR_EXPIRY    a purchase line whose expiry date is within `threshold`
                 days (7) or already passed, while the item is in stock.
  TASK_OVERDUE   an open or in-progress task more than `threshold` days (0)
                 past its due date.
  WASTE_LIMIT    waste in the last `period_days` (1) days above `threshold`,
                 measured as estimated cost (COST) or as quantity of one item
                 (QUANTITY).

De-duplication. A rule has at most one unresolved alert per subject (also
enforced by a partial unique index). Event subjects (an inspection, an
expiry line, a task, a day of waste) alert once. A stock subject (an item)
alerts again after its alert was resolved only if the item's stock has moved
since, and the condition still holds.

Actions. For each new alert: an in-app notification to each chosen recipient
(IN_APP), an email to each chosen recipient (EMAIL), and an in-app
notification plus an email to every active Kitchen Manager of the campus
(NOTIFY_MANAGER). Every delivery is an AlertActionRun. An email run is
PENDING until the mail server accepts it (SENT) or delivery fails (FAILED,
with a safe reason; "Email is not configured." when SMTP is not set). Nothing
reports an email as sent that the server did not accept.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import campus_today
from app.core.email import EmailDeliveryError, send_email
from app.models.kitchen_ops import Alert, AlertActionRun, AlertRule, HygieneInspection, KitchenStaff, Notification
from app.models.master_data import Item, Unit
from app.models.purchases import Purchase, PurchaseItem, StockMovement
from app.models.tasks import StaffTask
from app.models.user import User, UserRole
from app.models.waste import WasteItem, WasteRecord

logger = logging.getLogger(__name__)
ZERO = Decimal("0")

CONDITION_LABELS = {
    "HYGIENE_FAIL": "Staff fails a hygiene inspection",
    "LOW_STOCK": "Item reaches low stock",
    "OUT_OF_STOCK": "Item becomes out of stock",
    "NEAR_EXPIRY": "Stock nearing expiry",
    "TASK_OVERDUE": "Kitchen task is overdue",
    "WASTE_LIMIT": "Food waste exceeds a limit",
    "CUSTOM": "Automation rule (data source and conditions)",
}
# Which conditions a kind of change can affect (evaluation after a write).
AFFECTED_BY = {
    "stock": ("LOW_STOCK", "OUT_OF_STOCK", "NEAR_EXPIRY"),
    "waste": ("LOW_STOCK", "OUT_OF_STOCK", "NEAR_EXPIRY", "WASTE_LIMIT"),
    "hygiene": ("HYGIENE_FAIL",),
    "task": ("TASK_OVERDUE",),
}
STATE_PREFIX = "item:"
# Set to False by the demo seed, so seeding never emails anyone.
DELIVER_EMAIL = True


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _qty(value) -> str:
    text = f"{Decimal(str(value)):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _money(value) -> str:
    return f"₹{Decimal(str(value)).quantize(Decimal('0.01')):,}"


# ============================================================
# DATA
# ============================================================

def balances(db: Session, campus_id: int) -> dict[int, Decimal]:
    from app.api.routes.stock import balances_subquery

    sub = balances_subquery(db, campus_id)
    return {i: Decimal(str(b or 0)) for i, b in db.query(sub.c.item_id, sub.c.balance)}


def scoped_items(db: Session, rule: AlertRule) -> list[Item]:
    query = db.query(Item).filter(Item.campus_id == rule.campus_id, Item.is_active.is_(True),
                                  func.coalesce(Item.item_kind, "RAW") != "OUTSOURCED")
    if rule.item_id:
        query = query.filter(Item.id == rule.item_id)
    if rule.category_id:
        query = query.filter(Item.category_id == rule.category_id)
    return query.order_by(Item.id).all()


def units_of(db: Session, campus_id: int) -> dict[int, str]:
    return dict(db.query(Unit.id, Unit.symbol).filter(Unit.campus_id == campus_id))


# ============================================================
# CONDITIONS -> [(subject_key, title, message, context)]
# ============================================================

def check_stock(db: Session, rule: AlertRule, today: date, cache: dict) -> list[tuple]:
    stock = cache.setdefault("balances", balances(db, rule.campus_id))
    units = cache.setdefault("units", units_of(db, rule.campus_id))
    out = []
    if rule.condition_type == "OUT_OF_STOCK":
        moved = cache.setdefault("moved", {i for (i,) in db.query(StockMovement.item_id).filter(
            StockMovement.campus_id == rule.campus_id).distinct()})
    for item in scoped_items(db, rule):
        balance = stock.get(item.id, ZERO)
        unit = units.get(item.standard_unit_id, "")
        if rule.condition_type == "LOW_STOCK":
            limit = rule.threshold if rule.threshold is not None else (item.minimum_stock or ZERO)
            low = (balance > 0 and balance <= limit) if rule.threshold is not None else (limit > 0 and 0 < balance < limit)
            if low:
                out.append((f"{STATE_PREFIX}{item.id}", f"Low stock: {item.name}",
                            f"{item.name} is at {_qty(balance)} {unit}, at or below the limit of {_qty(limit)} {unit}.",
                            {"item_id": item.id, "balance": _qty(balance), "limit": _qty(limit), "unit": unit}))
        elif balance <= 0 and item.id in moved:
            out.append((f"{STATE_PREFIX}{item.id}", f"Out of stock: {item.name}",
                        f"{item.name} has no stock left ({_qty(balance)} {unit}).",
                        {"item_id": item.id, "balance": _qty(balance), "unit": unit}))
    return out


def check_expiry(db: Session, rule: AlertRule, today: date, cache: dict) -> list[tuple]:
    stock = cache.setdefault("balances", balances(db, rule.campus_id))
    days = int(rule.threshold) if rule.threshold is not None else 7
    items = {i.id: i for i in scoped_items(db, rule)}
    lines = (db.query(PurchaseItem, Purchase.invoice_number)
             .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
             .filter(Purchase.campus_id == rule.campus_id, PurchaseItem.item_id.in_(list(items) or [0]),
                     PurchaseItem.expiry_date.isnot(None),
                     PurchaseItem.expiry_date <= today + timedelta(days=days),
                     PurchaseItem.expiry_date >= today - timedelta(days=30))
             .order_by(PurchaseItem.expiry_date, PurchaseItem.id).all())
    out = []
    for line, invoice in lines:
        if stock.get(line.item_id, ZERO) <= 0:
            continue
        item = items[line.item_id]
        left = (line.expiry_date - today).days
        when = "expired" if left < 0 else "expires today" if left == 0 else f"expires in {left} day{'s' if left != 1 else ''}"
        out.append((f"expiry:{line.id}", f"Nearing expiry: {item.name}",
                    f"{item.name} from invoice {invoice} {when} ({line.expiry_date.isoformat()}).",
                    {"item_id": item.id, "purchase_item_id": line.id, "expiry_date": line.expiry_date.isoformat(),
                     "days_left": left}))
    return out


def check_hygiene(db: Session, rule: AlertRule, today: date, cache: dict) -> list[tuple]:
    days = rule.period_days or 30
    query = (db.query(HygieneInspection, KitchenStaff.full_name)
             .join(KitchenStaff, KitchenStaff.id == HygieneInspection.staff_id)
             .filter(HygieneInspection.campus_id == rule.campus_id, HygieneInspection.result == "FAIL",
                     HygieneInspection.inspection_date >= today - timedelta(days=days - 1)))
    if rule.staff_id:
        query = query.filter(HygieneInspection.staff_id == rule.staff_id)
    out = []
    for inspection, name in query.order_by(HygieneInspection.id).all():
        score = f" (score {inspection.score})" if inspection.score is not None else ""
        out.append((f"inspection:{inspection.id}", f"Hygiene inspection failed: {name}",
                    f"{name} failed the hygiene inspection of {inspection.inspection_date.isoformat()}{score}."
                    + (f" Notes: {inspection.notes}" if inspection.notes else ""),
                    {"inspection_id": inspection.id, "staff_id": inspection.staff_id}))
    return out


def check_tasks(db: Session, rule: AlertRule, today: date, cache: dict) -> list[tuple]:
    grace = int(rule.threshold) if rule.threshold is not None else 0
    rows = (db.query(StaffTask, User.full_name).join(User, User.id == StaffTask.assigned_to)
            .filter(StaffTask.campus_id == rule.campus_id, StaffTask.status.in_(("OPEN", "IN_PROGRESS")),
                    StaffTask.due_date.isnot(None), StaffTask.due_date < today - timedelta(days=grace))
            .order_by(StaffTask.id).all())
    return [(f"task:{t.id}", f"Task overdue: {t.title}",
             f"\"{t.title}\" assigned to {name} was due on {t.due_date.isoformat()} and is still "
             f"{t.status.replace('_', ' ').lower()}.", {"task_id": t.id, "due_date": t.due_date.isoformat()})
            for t, name in rows]


def check_waste(db: Session, rule: AlertRule, today: date, cache: dict) -> list[tuple]:
    days = rule.period_days or 1
    start = today - timedelta(days=days - 1)
    limit = rule.threshold if rule.threshold is not None else ZERO
    measure = rule.waste_measure or "COST"
    query = (db.query(WasteItem).join(WasteRecord, WasteRecord.id == WasteItem.waste_record_id)
             .filter(WasteItem.campus_id == rule.campus_id, WasteRecord.waste_date >= start,
                     WasteRecord.waste_date <= today))
    if rule.item_id:
        query = query.filter(WasteItem.item_id == rule.item_id)
    elif rule.category_id:
        query = query.join(Item, Item.id == WasteItem.item_id).filter(Item.category_id == rule.category_id)
    rows = query.all()
    if measure == "QUANTITY":
        total = sum((Decimal(str(w.quantity)) for w in rows), ZERO)
        unit = units_of(db, rule.campus_id).get(rows[0].unit_id, "") if rows else ""
        shown, shown_limit = f"{_qty(total)} {unit}".strip(), f"{_qty(limit)} {unit}".strip()
    else:
        total = sum((Decimal(str(w.estimated_cost or 0)) for w in rows), ZERO)
        shown, shown_limit = _money(total), _money(limit)
    if total <= limit:
        return []
    period = "today" if days == 1 else f"in the last {days} days"
    return [(f"waste:{today.isoformat()}", f"Waste limit exceeded: {rule.name}",
             f"Waste {period} is {shown}, above the limit of {shown_limit}.",
             {"total": str(total), "limit": str(limit), "measure": measure, "from": start.isoformat(),
              "to": today.isoformat()})]


CHECKS = {
    "LOW_STOCK": check_stock, "OUT_OF_STOCK": check_stock, "NEAR_EXPIRY": check_expiry,
    "HYGIENE_FAIL": check_hygiene, "TASK_OVERDUE": check_tasks, "WASTE_LIMIT": check_waste,
}


# ============================================================
# EVALUATION
# ============================================================

def should_alert(db: Session, rule: AlertRule, subject: str) -> bool:
    previous = (db.query(Alert).filter(Alert.rule_id == rule.id, Alert.subject_key == subject)
                .order_by(Alert.id.desc()).first())
    if previous is None:
        return True
    if previous.status not in ("RESOLVED", "DISMISSED") or not subject.startswith(STATE_PREFIX):
        return False
    item_id = int(subject[len(STATE_PREFIX):])
    closed_at = previous.resolved_at or previous.dismissed_at
    moved_since = db.query(StockMovement.id).filter(
        StockMovement.campus_id == rule.campus_id, StockMovement.item_id == item_id,
        StockMovement.created_at > closed_at).first()
    return moved_since is not None


def evaluate_campus(db: Session, campus_id: int, conditions=None, deliver: bool = True) -> list[Alert]:
    """Evaluates the campus's enabled rules (optionally only some condition
    types), commits the new alerts and in-app notifications, then sends the
    emails. Returns the new alerts."""
    today = campus_today()
    # Automation rules (CUSTOM) are evaluated by app.services.automation.
    query = db.query(AlertRule).filter(AlertRule.campus_id == campus_id, AlertRule.is_enabled.is_(True),
                                       AlertRule.condition_type != "CUSTOM")
    if conditions:
        query = query.filter(AlertRule.condition_type.in_(tuple(conditions)))
    rules = query.order_by(AlertRule.id).all()
    cache: dict = {}
    created: list[Alert] = []
    for rule in rules:
        # One rule's failure (bad data, a database error) must not stop the
        # others: each rule runs in its own savepoint.
        try:
            with db.begin_nested():
                found = CHECKS[rule.condition_type](db, rule, today, cache)
        except Exception:  # noqa: BLE001 - logged; the remaining rules still run
            logger.exception("Alert rule %s of campus %s could not be evaluated", rule.id, campus_id)
            cache.clear()
            continue
        for subject, title, message, context in found:
            if not should_alert(db, rule, subject):
                continue
            alert = Alert(campus_id=campus_id, rule_id=rule.id, subject_key=subject, title=title[:200],
                          message=message[:2000], severity=rule.severity, status="OPEN", context=context,
                          triggered_at=_now())
            try:
                with db.begin_nested():
                    db.add(alert)
                    db.flush()
                    queue_actions(db, rule, alert)
                    db.flush()
            except IntegrityError:          # a concurrent evaluation created it first
                continue
            created.append(alert)
        rule.last_evaluated_at = _now()
    db.commit()
    if deliver:
        send_pending_emails(db, [a.id for a in created])
    return created


def evaluate_safely(db: Session, campus_id: int, conditions=None) -> int | None:
    """For request handlers whose own write is already committed (saving a
    rule): the number of new alerts, or None when evaluation failed (logged,
    rolled back, never turned into an error for the saved record)."""
    try:
        return len(evaluate_campus(db, campus_id, conditions, deliver=DELIVER_EMAIL))
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("Alert evaluation failed for campus %s", campus_id)
        return None


def evaluate_after_change(db: Session, campus_id: int, kind: str) -> None:
    """Called after a committed write. Never lets an alert problem affect the
    write that already succeeded."""
    try:
        if alerts_ready(db):
            evaluate_campus(db, campus_id, AFFECTED_BY[kind], deliver=DELIVER_EMAIL)
    except Exception:  # noqa: BLE001 - logged, the write itself is done
        db.rollback()
        logger.exception("Alert evaluation after a %s change failed for campus %s", kind, campus_id)
    # Automation rules (M10) whose data source this change can affect.
    try:
        from app.services.automation.engine import on_change

        on_change(db, campus_id, kind)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("Automation evaluation after a %s change failed for campus %s", kind, campus_id)
    # System-generated operational tasks (M8) follow the same changes.
    from app.services.operations import sync_after_change

    sync_after_change(db, campus_id)


_ready = False


def alerts_ready(db: Session) -> bool:
    global _ready
    if not _ready:
        from sqlalchemy import inspect

        _ready = inspect(db.get_bind()).has_table("alert_rules")
    return _ready


# ============================================================
# ACTIONS
# ============================================================

def campus_users(db: Session, campus_id: int, ids) -> list[User]:
    if not ids:
        return []
    return db.query(User).filter(User.campus_id == campus_id, User.id.in_(list(ids)),
                                 User.is_active.is_(True)).order_by(User.id).all()


def managers(db: Session, campus_id: int) -> list[User]:
    return db.query(User).filter(User.campus_id == campus_id, User.role == UserRole.KITCHEN_MANAGER,
                                 User.is_active.is_(True)).order_by(User.id).all()


def queue_actions(db: Session, rule: AlertRule, alert: Alert) -> None:
    chosen = campus_users(db, rule.campus_id, rule.recipient_user_ids or [])
    plan: list[tuple[str, str, User]] = []
    if rule.notify_in_app:
        plan += [("IN_APP", "IN_APP", u) for u in chosen]
    if rule.send_email:
        plan += [("EMAIL", "EMAIL", u) for u in chosen]
    if rule.notify_managers:
        for u in managers(db, rule.campus_id):
            plan += [("NOTIFY_MANAGER", "IN_APP", u), ("NOTIFY_MANAGER", "EMAIL", u)]
    seen = set()
    for action, channel, user in plan:
        if (channel, user.id) in seen:      # one notification and one email per person
            continue
        seen.add((channel, user.id))
        run = AlertActionRun(campus_id=rule.campus_id, alert_id=alert.id, action_type=action, channel=channel,
                             recipient_user_id=user.id, attempts=0, created_at=_now())
        if channel == "IN_APP":
            db.add(Notification(campus_id=rule.campus_id, user_id=user.id, alert_id=alert.id,
                                title=alert.title, body=alert.message, link="/dashboard/alerts", created_at=_now()))
            run.status, run.completed_at = "DELIVERED", _now()
        else:
            run.recipient_email = user.email
            run.status = "PENDING"
        db.add(run)


def email_content(db: Session, run: AlertActionRun, alert: Alert):
    """The alert email for a classic rule: the same designed template as
    automation rules (app.services.automation.templates)."""
    from app.models.campus import Campus
    from app.services import alert_email
    from app.services.automation import templates

    rule = db.get(AlertRule, alert.rule_id)
    person = db.get(User, run.recipient_user_id) if run.recipient_user_id else None
    campus = db.query(Campus.name).filter(Campus.id == alert.campus_id).scalar() or "Campus"
    return templates.render(
        "ALERT", title=alert.title, message=alert.message, severity=alert.severity, campus=campus,
        recipient=(person.full_name if person else None) or run.recipient_email or "there",
        day=campus_today().strftime("%d %b %Y"), alert_link=f"/dashboard/alerts/{alert.id}",
        **alert_email.details(db, alert, rule))


def deliver_email(db: Session, run: AlertActionRun) -> None:
    """Attempts one PENDING or FAILED email run and records the outcome. The
    run row is locked for the attempt and its status re-checked, so a retry
    from the Actions page and an evaluation never send the same email
    twice."""
    run = (db.query(AlertActionRun).filter(AlertActionRun.id == run.id).with_for_update().populate_existing().one())
    if run.channel != "EMAIL" or run.status not in ("PENDING", "FAILED"):
        db.commit()
        return
    alert = db.get(Alert, run.alert_id)
    run.attempts = (run.attempts or 0) + 1
    if not run.recipient_email:
        run.status, run.error = "FAILED", "The recipient has no email address."
    else:
        try:
            content = email_content(db, run, alert)
            send_email(run.recipient_email, content.subject, content.text, content.html)
            run.status, run.error = "SENT", None
        except EmailDeliveryError as exc:
            run.status, run.error = "FAILED", str(exc)[:300]
        except Exception:  # noqa: BLE001 - never leave a run PENDING; no raw detail stored
            logger.exception("Unexpected error sending alert email run %s", run.id)
            run.status, run.error = "FAILED", "Unexpected error while sending; see the server log."
    run.completed_at = _now()
    db.commit()


def send_pending_emails(db: Session, alert_ids: list[int]) -> None:
    if not alert_ids:
        return
    runs = (db.query(AlertActionRun).filter(AlertActionRun.alert_id.in_(alert_ids), AlertActionRun.channel == "EMAIL",
                                            AlertActionRun.status == "PENDING").order_by(AlertActionRun.id).all())
    for run in runs:
        deliver_email(db, run)
