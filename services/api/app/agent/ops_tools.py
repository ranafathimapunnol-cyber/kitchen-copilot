"""Kitchen Copilot operations tools (4 Dec 2026).

Read-only tools for operational questions, registered in the same controlled
registry as the Stage 12 tools (app/agent/tools.py), so every call re-checks
the user's role and permissions, runs with the user's own campus and is
recorded as an agent step.

Rules every tool follows:
- arguments are validated by a pydantic model (OPS_ARGS); names, never ids,
  come from the request or the model, and are resolved here within the
  user's campus (a model can never point a tool at another campus, user or
  role);
- figures come from the application's own services and records; nothing is
  estimated, and missing data is reported as missing;
- nothing is written. Requests that would change data are prepared as
  approval requests elsewhere (app/agent/requests.py).
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.agent.tools import ANY_CAMPUS_ROLE, PLANNERS, tool
from app.api.dependencies import user_has_permission
from app.core.clock import campus_today
from app.models.daily_menus import DailyMealRecord, DailyMenu
from app.models.master_data import Item, Supplier, Unit
from app.models.purchases import Purchase
from app.models.tasks import StaffTask
from app.models.user import User

ZERO = Decimal("0")
STALE_DAYS = 90
Period = Literal["today", "yesterday", "this_week", "last_7_days", "this_month", "last_month", "last_30_days",
                 "last_3_months", "this_year"]
SESSION_KEYS = {"breakfast": "BREAKFAST", "lunch": "LUNCH", "snack": "SNACK", "snacks": "SNACK", "evening snack": "SNACK",
                "dinner": "DINNER"}
SESSION_LABELS = {"BREAKFAST": "Breakfast", "LUNCH": "Lunch", "SNACK": "Snacks", "DINNER": "Dinner"}


def q(value) -> str:
    d = Decimal(str(value or 0)).quantize(Decimal("0.001")).normalize()
    return format(d, "f")


def m(value) -> str:
    return f"{Decimal(str(value or 0)).quantize(Decimal('0.01'))}"


def clean_name(v: str | None) -> str | None:
    if v is None:
        return None
    v = re.sub(r"\s+", " ", str(v)).strip()
    return v[:150] or None


class NamedArgs(BaseModel):
    """Common optional filters; only names and periods, never ids."""
    item_name: str | None = Field(default=None, max_length=150)
    supplier_name: str | None = Field(default=None, max_length=150)
    period: Period | None = None
    date_from: date | None = None
    date_to: date | None = None

    @field_validator("item_name", "supplier_name")
    @classmethod
    def tidy(cls, v):
        return clean_name(v)


class SessionArgs(NamedArgs):
    meal_date: date | None = None
    meal_session: str | None = Field(default=None, max_length=40)


class ReportArgs(NamedArgs):
    report: str = Field(min_length=2, max_length=60)


OPS_ARGS: dict[str, type[BaseModel]] = {}


def period_range(args: NamedArgs, today: date, default: str = "this_month") -> tuple[date, date, str]:
    if args.date_from or args.date_to:
        start = args.date_from or (args.date_to - timedelta(days=29))
        end = args.date_to or today
        if start > end:
            start, end = end, start
        if (end - start).days > 366:
            start = end - timedelta(days=366)
        return start, end, f"{start.isoformat()} to {end.isoformat()}"
    p = args.period or default
    if p == "today":
        return today, today, "today"
    if p == "yesterday":
        y = today - timedelta(days=1)
        return y, y, "yesterday"
    if p == "this_week":
        return today - timedelta(days=today.weekday()), today, "this week"
    if p == "last_7_days":
        return today - timedelta(days=6), today, "the last 7 days"
    if p == "last_30_days":
        return today - timedelta(days=29), today, "the last 30 days"
    if p == "last_month":
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end, end.strftime("%B %Y")
    if p == "last_3_months":
        first = today.replace(day=1)
        for _ in range(2):
            first = (first - timedelta(days=1)).replace(day=1)
        return first, today, "the last 3 months"
    if p == "this_year":
        return today.replace(month=1, day=1), today, str(today.year)
    return today.replace(day=1), today, today.strftime("%B %Y")


def find_items(db: Session, user: User, name: str | None) -> list[Item]:
    """Active items of the user's campus matching a name (exact first)."""
    if not name:
        return []
    base = db.query(Item).filter(Item.campus_id == user.campus_id, Item.is_active.is_(True))
    exact = base.filter(func.lower(Item.name) == name.lower()).all()
    if exact:
        return exact
    like = f"%{name.lower()}%"
    hits = base.filter(func.lower(Item.name).like(like)).order_by(func.length(Item.name), Item.name).limit(10).all()
    if hits:
        return hits
    # "rice" also finds "Basmati Rice"; "cooking oil" finds "Oil".
    words = [w for w in re.split(r"\W+", name.lower()) if len(w) > 2]
    for w in words:
        hits = base.filter(func.lower(Item.name).like(f"%{w}%")).order_by(func.length(Item.name)).limit(10).all()
        if hits:
            return hits
    return []


def find_suppliers(db: Session, user: User, name: str | None) -> list[Supplier]:
    if not name:
        return []
    base = db.query(Supplier).filter(Supplier.campus_id == user.campus_id)
    exact = base.filter(func.lower(Supplier.name) == name.lower()).all()
    return exact or base.filter(func.lower(Supplier.name).like(f"%{name.lower()}%")).order_by(Supplier.name).limit(10).all()


def balances(db: Session, campus_id: int) -> dict[int, Decimal]:
    from app.services.operations import _balances
    return _balances(db, campus_id)


def units(db: Session, campus_id: int) -> dict[int, str]:
    return dict(db.query(Unit.id, Unit.symbol).filter(Unit.campus_id == campus_id))


def ops_tool(name: str, description: str, permissions: tuple[str, ...], args: type[BaseModel] = NamedArgs,
             roles: tuple = ANY_CAMPUS_ROLE):
    """Registers a tool and its argument model (used by the planner)."""
    def wrap(fn):
        OPS_ARGS[name] = args
        return tool(name, description, permissions, roles)(fn)
    return wrap


# ============================================================
# INVENTORY
# ============================================================

@ops_tool("get_inventory_status", "Current stock of one item or of every item: quantity on hand, minimum level, unit "
          "and value at average purchase cost.", ("inventory.read",))
def get_inventory_status(db: Session, user: User, args: NamedArgs) -> dict:
    from app.services.cost_price import unit_costs

    stock = balances(db, user.campus_id)
    unit = units(db, user.campus_id)
    costs = unit_costs(db, user.campus_id, campus_today()) if user_has_permission(db, user, "purchase_bill.read") else {}
    items = find_items(db, user, args.item_name) if args.item_name else (
        db.query(Item).filter(Item.campus_id == user.campus_id, Item.is_active.is_(True)).order_by(Item.name).all())
    rows = []
    for it in items:
        bal = stock.get(it.id, ZERO)
        minimum = Decimal(str(it.minimum_stock or 0))
        status = "Out of stock" if bal <= 0 else "Below minimum" if minimum > 0 and bal < minimum else "OK"
        rows.append({"item_id": it.id, "item": it.name, "on_hand": q(bal), "minimum": q(minimum), "unit": unit.get(it.standard_unit_id, ""),
                     "status": status, "value": m(max(bal, ZERO) * costs[it.id]) if it.id in costs else None,
                     "kind": it.item_kind})
    return {"searched": args.item_name, "items": rows, "valued": bool(costs),
            "reserved_note": "Reserved stock is not tracked; on-hand stock is what is available."}


@ops_tool("get_low_stock_items", "Items below their minimum level or out of stock, with the shortfall.", ("inventory.read",))
def get_low_stock_items(db: Session, user: User, args: NamedArgs) -> dict:
    from app.services.operations import current_issues

    issues = current_issues(db, user.campus_id, kinds=("LOW_STOCK",))
    return {"items": [{"item_id": i["details"]["item_id"], "item": i["details"]["item_name"], "on_hand": i["details"]["quantity"],
                       "minimum": i["details"]["minimum"], "shortfall": i["details"]["shortfall"], "unit": i["details"]["unit"],
                       "status": "Out of stock" if Decimal(i["details"]["quantity"]) <= 0 else "Below minimum"}
                      for i in issues]}


@ops_tool("get_expiry_alerts", "Stock batches that have expired or expire within 7 days, with the quantity left.",
          ("inventory.read",))
def get_expiry_alerts(db: Session, user: User, args: NamedArgs) -> dict:
    from app.services.operations import current_issues

    issues = current_issues(db, user.campus_id, kinds=("EXPIRING", "EXPIRED"))
    return {"items": [{"item": i["details"]["item_name"], "expired": i["type"] == "EXPIRED",
                       "expiry_date": i["details"]["expiry_date"], "days_left": i["details"]["days_left"],
                       "quantity": i["details"].get("quantity"), "unit": i["details"].get("unit") or "",
                       "link": i["link"]} for i in issues]}


@ops_tool("get_stock_movements", "Recent stock movements of an item (receipts, issues, adjustments, waste) with the "
          "running balance.", ("inventory.read",))
def get_stock_movements(db: Session, user: User, args: NamedArgs) -> dict:
    from datetime import datetime, time, timezone

    from app.agent.tools import REGISTRY

    items = find_items(db, user, args.item_name)
    if not items:
        return {"found": False, "searched": args.item_name}
    start, end, label = period_range(args, campus_today(), "last_30_days")
    data = REGISTRY["item_movements"].handler(db, user, item_id=items[0].id, since=datetime.combine(start, time.min, tzinfo=timezone.utc),
                                              until=datetime.combine(end, time.max, tzinfo=timezone.utc))
    return {"found": True, "item": items[0].name, "period": label, **data}


# ============================================================
# SUPPLIERS AND PRICES
# ============================================================

@ops_tool("search_suppliers", "Suppliers of the campus, with what each has supplied and when they were last bought from.",
          ("inventory.read",))
def search_suppliers(db: Session, user: User, args: NamedArgs) -> dict:
    found = find_suppliers(db, user, args.supplier_name) if args.supplier_name else (
        db.query(Supplier).filter(Supplier.campus_id == user.campus_id).order_by(Supplier.name).all())
    can_bills = user_has_permission(db, user, "purchase_bill.read")
    last = {}
    if can_bills:
        last = dict(db.query(Purchase.supplier_id, func.max(Purchase.purchase_date)).filter(
            Purchase.campus_id == user.campus_id).group_by(Purchase.supplier_id))
    return {"suppliers": [{"supplier_id": s.id, "name": s.name, "phone": getattr(s, "phone", None),
                           "is_active": getattr(s, "is_active", True),
                           "last_purchase": last[s.id].isoformat() if s.id in last else None} for s in found],
            "with_purchase_dates": can_bills}


def price_rows(db: Session, user: User, item: Item) -> list[dict]:
    from app.services.purchase_analytics import purchase_lines

    start = date(2000, 1, 1)
    lines = purchase_lines(db, user.campus_id, start, campus_today(), item_id=item.id)
    names = dict(db.query(Supplier.id, Supplier.name).filter(Supplier.campus_id == user.campus_id))
    out = []
    for line in lines:
        if not line["standard_quantity"]:
            continue
        out.append({"supplier_id": line["supplier_id"], "supplier": names.get(line["supplier_id"]), "date": line["purchase_date"],
                    "price": (line["line_total"] / line["standard_quantity"]), "quantity": line["standard_quantity"],
                    "invoice": line["invoice_number"], "purchase_id": line["purchase_id"]})
    return out


@ops_tool("get_supplier_item_prices", "Every recorded purchase price of an item, per supplier, normalised to the "
          "item's standard unit, from supplier bills.", ("purchase_bill.read",))
def get_supplier_item_prices(db: Session, user: User, args: NamedArgs) -> dict:
    items = find_items(db, user, args.item_name)
    if not items:
        return {"found": False, "searched": args.item_name}
    item = items[0]
    unit = units(db, user.campus_id).get(item.standard_unit_id, "")
    rows = price_rows(db, user, item)
    return {"found": True, "item": item.name, "unit": unit, "other_matches": [i.name for i in items[1:5]],
            "prices": [{"supplier": r["supplier"], "date": r["date"].isoformat(), "price_per_unit": m(r["price"]),
                        "quantity": q(r["quantity"]), "invoice": r["invoice"]} for r in sorted(rows, key=lambda r: r["date"], reverse=True)[:30]]}


@ops_tool("compare_suppliers", "Ranks the suppliers of an item by their latest recorded price per standard unit, "
          "with history, last purchase date and stale prices flagged.", ("purchase_bill.read",))
def compare_suppliers(db: Session, user: User, args: NamedArgs) -> dict:
    items = find_items(db, user, args.item_name)
    if not items:
        return {"found": False, "searched": args.item_name}
    item = items[0]
    unit = units(db, user.campus_id).get(item.standard_unit_id, "")
    today = campus_today()
    by_supplier: dict[int, list[dict]] = defaultdict(list)
    for r in price_rows(db, user, item):
        by_supplier[r["supplier_id"]].append(r)
    ranked = []
    for sid, rows in by_supplier.items():
        rows.sort(key=lambda r: (r["date"], r["purchase_id"]))
        latest = rows[-1]
        prices = [r["price"] for r in rows]
        age = (today - latest["date"]).days
        ranked.append({"supplier_id": sid, "supplier": latest["supplier"], "latest_price": m(latest["price"]),
                       "last_purchase": latest["date"].isoformat(), "days_old": age, "stale": age > STALE_DAYS,
                       "lowest": m(min(prices)), "highest": m(max(prices)),
                       "average": m(sum(prices) / len(prices)), "purchases": len(rows),
                       "invoice": latest["invoice"]})
    fresh = sorted([r for r in ranked if not r["stale"]], key=lambda r: Decimal(r["latest_price"]))
    stale = sorted([r for r in ranked if r["stale"]], key=lambda r: Decimal(r["latest_price"]))
    ordered = fresh + stale
    recommended = fresh[0] if fresh else None
    return {"found": True, "item": item.name, "unit": unit, "other_matches": [i.name for i in items[1:5]],
            "suppliers": ordered, "recommended": recommended, "stale_after_days": STALE_DAYS,
            "excluded": "Delivery charges and other costs are included only when recorded on the bill lines; bill-level "
                        "extra charges and discounts are not spread over items.",
            "unconvertible": "Bill lines in a unit without a recorded conversion to the item's unit are left out."}


# ============================================================
# PURCHASES
# ============================================================

@ops_tool("get_purchase_summary", "Purchase expenditure for a period: total, number of bills and spending by supplier.",
          ("purchase_bill.read",))
def get_purchase_summary(db: Session, user: User, args: NamedArgs) -> dict:
    from app.services.operations_dashboard import buckets, purchase_series

    start, end, label = period_range(args, campus_today())
    g, bucket_list = buckets(start, end)
    data = purchase_series(db, user.campus_id, start, end, g, [k for k, _a, _b in bucket_list])
    return {"period": label, "date_from": start.isoformat(), "date_to": end.isoformat(), "total": data["total"],
            "bills": data["bills"], "by_supplier": data["by_supplier"],
            "points": [p for p in data["points"] if Decimal(p["amount"]) > 0]}


@ops_tool("get_purchase_history", "Supplier bill lines for a period, optionally for one item or supplier.",
          ("purchase_bill.read",))
def get_purchase_history(db: Session, user: User, args: NamedArgs) -> dict:
    from app.services.purchase_analytics import purchase_lines

    start, end, label = period_range(args, campus_today(), "last_30_days")
    item = (find_items(db, user, args.item_name) or [None])[0] if args.item_name else None
    supplier = (find_suppliers(db, user, args.supplier_name) or [None])[0] if args.supplier_name else None
    if (args.item_name and not item) or (args.supplier_name and not supplier):
        return {"found": False, "searched": args.item_name or args.supplier_name}
    lines = purchase_lines(db, user.campus_id, start, end, item_id=item.id if item else None,
                           supplier_id=supplier.id if supplier else None)
    names = dict(db.query(Supplier.id, Supplier.name).filter(Supplier.campus_id == user.campus_id))
    items = dict(db.query(Item.id, Item.name).filter(Item.campus_id == user.campus_id))
    unit = units(db, user.campus_id)
    return {"found": True, "period": label, "item": item.name if item else None, "supplier": supplier.name if supplier else None,
            "lines": [{"date": l["purchase_date"].isoformat(), "supplier": names.get(l["supplier_id"]), "item": items.get(l["item_id"]),
                       "quantity": q(l["quantity"]), "unit": unit.get(l["unit_id"], ""), "rate": m(l["unit_rate"]),
                       "total": m(l["line_total"]), "invoice": l["invoice_number"]} for l in reversed(lines)][:40],
            "total": m(sum((l["line_total"] for l in lines), ZERO)), "count": len(lines)}


@ops_tool("suggest_purchases", "What to buy: items below their minimum, the quantity to reach it, and the supplier "
          "and price of the latest purchase.", ("inventory.read",))
def suggest_purchases(db: Session, user: User, args: NamedArgs) -> dict:
    low = get_low_stock_items(db, user, NamedArgs())["items"]
    can_prices = user_has_permission(db, user, "purchase_bill.read")
    rows = []
    for row in low:
        entry = {**row, "supplier": None, "last_price": None, "estimated_cost": None}
        if can_prices:
            item = db.get(Item, row["item_id"])
            prices = sorted(price_rows(db, user, item), key=lambda r: (r["date"], r["purchase_id"]))
            if prices:
                last = prices[-1]
                entry.update(supplier=last["supplier"], last_price=m(last["price"]),
                             estimated_cost=m(Decimal(row["shortfall"]) * last["price"]))
        rows.append(entry)
    return {"items": rows, "with_prices": can_prices,
            "note": "Quantities bring each item back to its minimum level; there is no forecast of usage."}


# ============================================================
# APPROVALS, TASKS, ALERTS, DASHBOARD
# ============================================================

@ops_tool("get_pending_approvals", "Requests waiting for a decision: Kitchen Copilot approval requests, stock "
          "adjustments from counts and draft kitchen issues.", ())
def get_pending_approvals(db: Session, user: User, args: NamedArgs) -> dict:
    from app.agent.executor import can_decide
    from app.models.agent import AgentProposal
    from app.services.operations import pending_approvals

    rows = (db.query(AgentProposal).filter(AgentProposal.campus_id == user.campus_id, AgentProposal.status == "PENDING")
            .order_by(AgentProposal.id.desc()).limit(50).all())
    mine = [p for p in rows if p.created_by == user.id or can_decide(db, user, p)]
    other = pending_approvals(db, user.campus_id) if user.role.value in ("ADMIN", "KITCHEN_MANAGER") else []
    return {"requests": [{"id": p.id, "title": p.title, "type": p.action_type, "yours": p.created_by == user.id,
                          "can_decide": can_decide(db, user, p)} for p in mine],
            "other": [{"title": o["title"], "link": o["link"]} for o in other]}


class TaskArgs(NamedArgs):
    """mine: only the tasks assigned to the person asking ("my tasks")."""
    mine: bool | None = None


@ops_tool("get_task_summary", "Tasks: pending, in progress, completed and overdue; the user's own, or the campus's "
          "for Admins and Kitchen Managers. Set mine=true for 'my tasks' or 'tasks assigned to me'.", (), args=TaskArgs)
def get_task_summary(db: Session, user: User, args: TaskArgs) -> dict:
    today = campus_today()
    query = db.query(StaffTask).filter(StaffTask.campus_id == user.campus_id)
    manager = user.role.value in ("ADMIN", "KITCHEN_MANAGER") and not args.mine
    if not manager:
        query = query.filter(StaffTask.assigned_to == user.id)
    tasks = query.all()
    people = dict(db.query(User.id, User.full_name).filter(User.campus_id == user.campus_id))
    active = [t for t in tasks if t.status in ("OPEN", "IN_PROGRESS")]
    overdue = [t for t in active if t.due_date and t.due_date < today]
    return {"scope": "campus" if manager else "yours",
            "counts": {"pending": sum(t.status == "OPEN" for t in tasks), "in_progress": sum(t.status == "IN_PROGRESS" for t in tasks),
                       "completed": sum(t.status == "DONE" for t in tasks), "overdue": len(overdue)},
            "overdue": [{"id": t.id, "title": t.title, "assigned_to": people.get(t.assigned_to), "due_date": t.due_date.isoformat(),
                         "days": (today - t.due_date).days, "source": t.source or "ADMIN"} for t in sorted(overdue, key=lambda t: t.due_date)][:20],
            "open": [{"id": t.id, "title": t.title, "status": t.status, "assigned_to": people.get(t.assigned_to),
                      "source": t.source or "ADMIN"} for t in active][:20]}


@ops_tool("get_operational_alerts", "Live operational alerts: low and expired stock, stock not received, overdue "
          "deliveries, overdue tasks and pending approvals.", ("alert.read",))
def get_operational_alerts(db: Session, user: User, args: NamedArgs) -> dict:
    from app.services.operations import current_issues

    issues = current_issues(db, user.campus_id)
    counts: dict[str, int] = defaultdict(int)
    for i in issues:
        counts[i["type_label"]] += 1
    return {"counts": dict(counts), "items": [{k: i[k] for k in ("type", "severity", "type_label", "title", "message", "link")}
                                              for i in issues[:25]], "total": len(issues)}


@ops_tool("get_dashboard_summary", "The campus dashboard key figures for a period.", ("dashboard.read",))
def get_dashboard_summary(db: Session, user: User, args: NamedArgs) -> dict:
    from app.services.operations_dashboard import build

    start, end, label = period_range(args, campus_today())
    data = build(db, user, start, end, campus_today(), lambda code: user_has_permission(db, user, code))
    return {"period": label, "kpis": data["kpis"]}


# ============================================================
# MENU, MEALS, OUTSOURCED FOOD, CONSUMPTION
# ============================================================

def session_key(text: str | None) -> str | None:
    if not text:
        return None
    return SESSION_KEYS.get(re.sub(r"\s+", " ", text.strip().lower()))


@ops_tool("get_meal_headcount", "People served per meal session from the meal records, for a day or a period.",
          ("meal.read",), SessionArgs)
def get_meal_headcount(db: Session, user: User, args: SessionArgs) -> dict:
    today = campus_today()
    if args.meal_date:
        start = end = args.meal_date
        label = args.meal_date.isoformat()
    else:
        start, end, label = period_range(args, today, "today")
    key = session_key(args.meal_session)
    query = db.query(DailyMealRecord.meal_type, func.sum(DailyMealRecord.headcount), func.count(DailyMealRecord.id)).filter(
        DailyMealRecord.campus_id == user.campus_id, DailyMealRecord.meal_date >= start, DailyMealRecord.meal_date <= end)
    if key:
        query = query.filter(DailyMealRecord.meal_type == key)
    by = {t: (int(h or 0), n) for t, h, n in query.group_by(DailyMealRecord.meal_type)}
    return {"period": label, "session": SESSION_LABELS.get(key) if key else None,
            "sessions": [{"session": SESSION_LABELS[s], "headcount": by[s][0], "records": by[s][1]} for s in SESSION_LABELS if s in by],
            "total": sum(v[0] for v in by.values()), "recorded": bool(by)}


@ops_tool("get_daily_menu", "The menu of a day (or of the week) by meal session.", ("menu.read",), SessionArgs)
def get_daily_menu(db: Session, user: User, args: SessionArgs) -> dict:
    today = campus_today()
    if args.meal_date:
        start = end = args.meal_date
    elif args.period == "this_week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    else:
        start = end = today
    key = session_key(args.meal_session)
    query = db.query(DailyMenu).filter(DailyMenu.campus_id == user.campus_id, DailyMenu.menu_date >= start,
                                       DailyMenu.menu_date <= end)
    if key:
        query = query.filter(DailyMenu.meal_type == key)
    order = {k: i for i, k in enumerate(SESSION_LABELS)}
    rows = sorted(query.all(), key=lambda d: (d.menu_date, order.get(d.meal_type, 9)))
    return {"date_from": start.isoformat(), "date_to": end.isoformat(),
            "menus": [{"date": d.menu_date.isoformat(), "session": SESSION_LABELS.get(d.meal_type, d.meal_type),
                       "items": list(d.items)} for d in rows]}


@ops_tool("get_meal_records", "Recorded meals (date, session, menu item, headcount) for a period.", ("meal.read",), SessionArgs)
def get_meal_records(db: Session, user: User, args: SessionArgs) -> dict:
    start, end, label = period_range(args, campus_today(), "last_7_days")
    if args.meal_date:
        start = end = args.meal_date
        label = args.meal_date.isoformat()
    key = session_key(args.meal_session)
    query = db.query(DailyMealRecord).filter(DailyMealRecord.campus_id == user.campus_id,
                                             DailyMealRecord.meal_date >= start, DailyMealRecord.meal_date <= end)
    if key:
        query = query.filter(DailyMealRecord.meal_type == key)
    rows = query.order_by(DailyMealRecord.meal_date.desc(), DailyMealRecord.meal_type).limit(60).all()
    return {"period": label, "records": [{"date": r.meal_date.isoformat(), "session": SESSION_LABELS.get(r.meal_type),
                                          "item": r.menu_item, "headcount": r.headcount} for r in rows]}


@ops_tool("get_outsourced_food", "Outsourced food ordered for a period, by meal session and supplier.",
          ("outsourced_food.read",), SessionArgs)
def get_outsourced_food(db: Session, user: User, args: SessionArgs) -> dict:
    from app.services.operations_dashboard import buckets, outsourced_series

    start, end, label = period_range(args, campus_today())
    g, bucket_list = buckets(start, end)
    data = outsourced_series(db, user.campus_id, start, end, g, [k for k, _a, _b in bucket_list])
    return {"period": label, "total": data["total"], "by_session": data["by_session"], "by_supplier": data["by_supplier"]}


@ops_tool("get_consumption_summary", "Stock issued to the kitchen in a period, valued at average purchase cost, with "
          "the trend and the items used most.", ("consumption.read",))
def get_consumption_summary(db: Session, user: User, args: NamedArgs) -> dict:
    from app.services.cost_price import unit_costs
    from app.services.operations_dashboard import buckets, consumption_series

    start, end, label = period_range(args, campus_today())
    g, bucket_list = buckets(start, end)
    costs = unit_costs(db, user.campus_id, campus_today())
    names = dict(db.query(Item.id, Item.name).filter(Item.campus_id == user.campus_id))
    data = consumption_series(db, user.campus_id, start, end, g, [k for k, _a, _b in bucket_list], costs, names)
    points = [p for p in data["points"] if Decimal(p["value"]) > 0]
    half = len(points) // 2
    trend = None
    if len(points) >= 4:
        first = sum(Decimal(p["value"]) for p in points[:half]) / half
        second = sum(Decimal(p["value"]) for p in points[half:]) / (len(points) - half)
        trend = "rising" if second > first * Decimal("1.1") else "falling" if second < first * Decimal("0.9") else "steady"
    return {"period": label, "total": data["total"], "top_items": data["top_items"], "points": points, "trend": trend}


# ============================================================
# REPORTS
# ============================================================

@ops_tool("generate_report", "Runs one of the campus report catalogue's reports for a period and returns its "
          "totals and a link to the full report.", ("report.read",), ReportArgs)
def generate_report(db: Session, user: User, args: ReportArgs) -> dict:
    from app.services import tabular_reports as tr

    wanted = args.report.lower().replace(" ", "_").replace("-", "_")
    report = tr.REPORTS.get(wanted) or next((r for k, r in tr.REPORTS.items() if wanted in k or wanted in r.title.lower()), None)
    if not report:
        return {"found": False, "searched": args.report, "available": sorted(tr.REPORTS)}
    if not report.allowed(db, user):
        return {"found": True, "allowed": False, "title": report.title}
    start, end, label = period_range(args, campus_today())
    data = report.build(db, user, tr.Params(date_from=start, date_to=end), tr.Lookups(db, user.campus_id))
    return {"found": True, "allowed": True, "key": report.key, "title": report.title, "period": label,
            "rows": len(data.get("rows", [])), "totals": data.get("totals", []), "href": "/dashboard/reports"}


# Tools whose answers involve no figures beyond the user's own campus records,
# listed for the planner with their argument models.
PLANNER_TOOLS = tuple(OPS_ARGS)
_ = PLANNERS
