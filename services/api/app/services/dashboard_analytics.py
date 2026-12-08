"""Kitchen operations analytics for the dashboard (1 Dec 2026).

One read-only request per date range, campus-scoped. Every section reuses
existing models and services and is built only when the caller holds the
permission that already guards that data (see routes/dashboard.py); a
section the user may not read is simply absent.

Headcount follows the dashboard's existing rule (dashboard_sections): a
day's headcount is its largest meal, actual people served where recorded,
otherwise expected.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.master_data import Item, MealSession, Supplier, Unit
from app.models.meals import MealRecord
from app.services import purchase_analytics as pa
from app.services.dashboard_sections import total

ZERO = Decimal("0")


def _day_value(rows: list[MealRecord]) -> tuple[int | None, int | None]:
    actual = [t for t in (total(r, "actual") for r in rows) if t is not None]
    expected = [total(r, "expected") for r in rows]
    return (max(actual) if actual else None), (max(expected) if expected else None)


def headcount_series(db: Session, campus_id: int, start: date, end: date) -> dict:
    records = (db.query(MealRecord).filter(MealRecord.campus_id == campus_id, MealRecord.status != "CANCELLED",
                                           MealRecord.meal_date >= start, MealRecord.meal_date <= end)
               .order_by(MealRecord.meal_date).all())
    by_day: dict[date, list[MealRecord]] = defaultdict(list)
    for r in records:
        by_day[r.meal_date].append(r)
    days = []
    for day in sorted(by_day):
        actual, expected = _day_value(by_day[day])
        days.append({"date": day.isoformat(), "actual": actual, "expected": expected,
                     "count": actual if actual is not None else expected, "meals": len(by_day[day])})
    return {"days": days, "meal_records": len(records)}


def inventory_health(db: Session, campus_id: int) -> dict:
    """Active raw items split into in stock (at or above minimum), low (above
    zero, below minimum) and out (zero or less)."""
    from app.api.routes.stock import balances_subquery

    balances = balances_subquery(db, campus_id)
    rows = (db.query(Item, balances.c.balance).outerjoin(balances, balances.c.item_id == Item.id)
            .filter(Item.campus_id == campus_id, Item.is_active.is_(True),
                    (Item.item_kind.is_(None)) | (Item.item_kind != "OUTSOURCED")).all())
    ok = low = out = 0
    for item, balance in rows:
        balance = Decimal(str(balance or 0))
        minimum = Decimal(str(item.minimum_stock or 0))
        if balance <= 0:
            out += 1
        elif minimum > 0 and balance < minimum:
            low += 1
        else:
            ok += 1
    return {"in_stock": ok, "low_stock": low, "out_of_stock": out, "items": len(rows)}


def monthly_spend(db: Session, campus_id: int, end: date, months: int) -> list[dict]:
    return pa.monthly_series(db, campus_id, end, months=months)


def consumption(db: Session, campus_id: int, start: date, end: date, with_cost: bool) -> dict:
    """Confirmed consumption (issues less returns) in the period: per day
    entries and, with bill access, cost; top ingredients by quantity."""
    from app.services import cost_price

    lines = cost_price.consumption_lines(db, campus_id, start, end)
    costs = cost_price.unit_costs(db, campus_id, end) if with_cost else {}
    items = {i.id: i for i in db.query(Item).filter(Item.campus_id == campus_id)}
    units = dict(db.query(Unit.id, Unit.symbol).filter(Unit.campus_id == campus_id))
    by_item: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    by_day: dict[date, list] = defaultdict(lambda: [set(), ZERO])
    for line in lines:
        cost = line["quantity"] * costs[line["item_id"]] if line["item_id"] in costs else ZERO
        by_item[line["item_id"]][0] += line["quantity"]
        by_item[line["item_id"]][1] += cost
        day = line["issue"].issue_date
        by_day[day][0].add(line["issue"].id)
        by_day[day][1] += cost
    top = sorted(by_item.items(), key=lambda kv: (kv[1][1], kv[1][0]) if with_cost else kv[1][0], reverse=True)[:8]
    return {
        "entries": len({l["issue"].id for l in lines}),
        "days": [{"date": d.isoformat(), "entries": len(v[0]), "cost": pa.money_text(v[1]) if with_cost else None}
                 for d, v in sorted(by_day.items())],
        "top_items": [{"item_id": i, "item_name": items[i].name if i in items else f"#{i}",
                       "unit": units.get(items[i].standard_unit_id) if i in items else None,
                       "quantity": pa.qty_text(v[0]), "cost": pa.money_text(v[1]) if with_cost else None}
                      for i, v in top],
        "total_cost": pa.money_text(sum((v[1] for v in by_item.values()), ZERO)) if with_cost else None,
    }


def purchase_orders(db: Session, campus_id: int) -> dict:
    from app.models.purchases import PurchaseOrder

    base = db.query(PurchaseOrder).filter(PurchaseOrder.campus_id == campus_id)
    counts = dict(base.with_entities(PurchaseOrder.status, func.count(PurchaseOrder.id))
                  .filter(PurchaseOrder.status.in_(("DRAFT", "PLACED"))).group_by(PurchaseOrder.status))
    suppliers = dict(db.query(Supplier.id, Supplier.name).filter(Supplier.campus_id == campus_id))
    pending = (base.filter(PurchaseOrder.status.in_(("DRAFT", "PLACED")))
               .order_by(PurchaseOrder.expected_date.is_(None), PurchaseOrder.expected_date, PurchaseOrder.id.desc())
               .limit(5).all())
    return {"draft": counts.get("DRAFT", 0), "placed": counts.get("PLACED", 0),
            "items": [{"id": o.id, "order_number": o.order_number, "status": o.status,
                       "supplier_name": suppliers.get(o.supplier_id), "order_date": o.order_date.isoformat(),
                       "expected_date": o.expected_date.isoformat() if o.expected_date else None} for o in pending]}


def overdue_tasks(db: Session, campus_id: int, today: date, only_user_id: int | None) -> dict:
    """Open or in-progress tasks past their due date; STAFF see only their own
    (the same rule as the Tasks screen)."""
    from app.models.tasks import StaffTask
    from app.models.user import User

    query = db.query(StaffTask).filter(StaffTask.campus_id == campus_id, StaffTask.status.in_(("OPEN", "IN_PROGRESS")),
                                       StaffTask.due_date.isnot(None), StaffTask.due_date < today)
    if only_user_id:
        query = query.filter(StaffTask.assigned_to == only_user_id)
    count = query.count()
    rows = query.order_by(StaffTask.due_date, StaffTask.id).limit(5).all()
    people = dict(db.query(User.id, User.full_name).filter(User.id.in_({t.assigned_to for t in rows} or {0})))
    return {"count": count, "items": [{"id": t.id, "title": t.title, "due_date": t.due_date.isoformat(),
                                       "days_overdue": (today - t.due_date).days, "priority": t.priority,
                                       "assigned_to": people.get(t.assigned_to)} for t in rows]}


def alerts(db: Session, campus_id: int) -> dict:
    from app.models.kitchen_ops import Alert

    unresolved = db.query(Alert).filter(Alert.campus_id == campus_id, Alert.status != "RESOLVED")
    by_severity = dict(unresolved.with_entities(Alert.severity, func.count(Alert.id)).group_by(Alert.severity))
    latest = unresolved.order_by(Alert.triggered_at.desc(), Alert.id.desc()).limit(5).all()
    return {"open": sum(by_severity.values()),
            "by_severity": {s: by_severity.get(s, 0) for s in ("CRITICAL", "HIGH", "MEDIUM", "LOW")},
            "items": [{"id": a.id, "title": a.title, "severity": a.severity, "status": a.status,
                       "triggered_at": a.triggered_at.isoformat()} for a in latest]}


def months_between(start: date, end: date) -> int:
    return min(24, max(1, (end.year - start.year) * 12 + end.month - start.month + 1))
