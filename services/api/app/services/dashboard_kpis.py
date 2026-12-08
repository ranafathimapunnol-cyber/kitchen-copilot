"""Dashboard KPIs, charts and insights (5 Dec 2026).

Built for GET /api/dashboard/analytics alongside dashboard_analytics. Every
figure is read from the campus's own records and aggregated in the database
where it can be; nothing is estimated or invented:

- Quantities of different items are never added together (their units
  differ). Charts across items use money (with supplier-bill access) or
  counts of records; one item's quantities are shown only when the item
  filter is set.
- Stock value is given only when every item in stock has a purchase cost
  to value it with; otherwise it is None, with the number of items lacking
  a cost.
- A previous-period comparison is given only when the previous period has
  data.
- Each section is built only when the caller holds the permission that
  already guards its data (routes/dashboard.py decides).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.models.master_data import Category, Item, MealSession, Supplier
from app.models.meals import MealRecord
from app.models.purchases import GoodsReceipt, Purchase, PurchaseOrder, StockMovement, SupplierPayment
from app.services import purchase_analytics as pa
from app.services.dashboard_sections import total

ZERO = Decimal("0")
TOP = 8


# ============================================================
# PERIODS AND BUCKETS
# ============================================================

def previous_period(start: date, end: date) -> tuple[date, date]:
    """The same number of days immediately before the period."""
    days = (end - start).days + 1
    return start - timedelta(days=days), start - timedelta(days=1)


def bucket_kind(start: date, end: date) -> str:
    days = (end - start).days + 1
    return "day" if days <= 31 else "week" if days <= 120 else "month"


def bucket_of(day: date, kind: str) -> date:
    if kind == "day":
        return day
    if kind == "week":
        return day - timedelta(days=day.weekday())          # Monday
    return day.replace(day=1)


def buckets(start: date, end: date, kind: str) -> list[date]:
    out, day = [], bucket_of(start, kind)
    while day <= end:
        out.append(day)
        if kind == "day":
            day += timedelta(days=1)
        elif kind == "week":
            day += timedelta(days=7)
        else:
            day = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def change(current: Decimal | int, previous: Decimal | int) -> dict | None:
    """Current against previous, or None when there is nothing to compare
    with (no previous data): a comparison is never made up."""
    previous = Decimal(str(previous or 0))
    if previous <= 0:
        return None
    current = Decimal(str(current or 0))
    return {"previous": str(previous), "percent": pa.percent_change(current, previous)}


# ============================================================
# INVENTORY
# ============================================================

def stocked_items(db: Session, campus_id: int, category_id: int | None = None, item_id: int | None = None):
    """(Item, balance) for active stocked items (not outsourced)."""
    from app.api.routes.stock import balances_subquery

    balances = balances_subquery(db, campus_id)
    query = (db.query(Item, balances.c.balance).outerjoin(balances, balances.c.item_id == Item.id)
             .filter(Item.campus_id == campus_id, Item.is_active.is_(True),
                     (Item.item_kind.is_(None)) | (Item.item_kind != "OUTSOURCED")))
    if category_id:
        query = query.filter(Item.category_id == category_id)
    if item_id:
        query = query.filter(Item.id == item_id)
    return [(item, Decimal(str(balance or 0))) for item, balance in query.all()]


def state_of(item: Item, balance: Decimal) -> str:
    minimum = Decimal(str(item.minimum_stock or 0))
    if balance <= 0:
        return "out"
    if minimum > 0 and balance < minimum:
        return "low"
    return "ok"


def inventory_kpis(db: Session, campus_id: int, today: date, *, with_cost: bool, category_id: int | None = None,
                   item_id: int | None = None) -> dict:
    from app.services import cost_price
    from app.services.operations import current_issues

    rows = stocked_items(db, campus_id, category_id, item_id)
    states = defaultdict(int)
    for item, balance in rows:
        states[state_of(item, balance)] += 1
    ids = {item.id for item, _b in rows}
    issues = [i for i in current_issues(db, campus_id, today, kinds=("EXPIRING", "EXPIRED"))
              if i["details"].get("item_id") in ids or not i["details"].get("item_id")]
    out = {"items": len(rows), "low_stock": states["low"], "out_of_stock": states["out"], "in_stock": states["ok"],
           "expiring_batches": sum(1 for i in issues if i["type"] == "EXPIRING"),
           "expired_batches": sum(1 for i in issues if i["type"] == "EXPIRED"),
           "stock_value": None, "items_without_cost": None}
    if with_cost:
        costs = cost_price.unit_costs(db, campus_id, today)
        in_stock = [(item, balance) for item, balance in rows if balance > 0]
        missing = [item for item, _b in in_stock if item.id not in costs]
        out["items_without_cost"] = len(missing)
        if in_stock and not missing:
            out["stock_value"] = pa.money_text(sum((balance * costs[item.id] for item, balance in in_stock), ZERO))
    return out


def stock_by_category(db: Session, campus_id: int, category_id: int | None = None) -> list[dict]:
    """Items per category by stock state (counts, never mixed quantities)."""
    names = dict(db.query(Category.id, Category.name).filter(Category.campus_id == campus_id))
    groups: dict[int, dict] = defaultdict(lambda: {"ok": 0, "low": 0, "out": 0})
    for item, balance in stocked_items(db, campus_id, category_id):
        groups[item.category_id][state_of(item, balance)] += 1
    rows = [{"category_id": c, "category": names.get(c, "Uncategorised"), "in_stock": v["ok"], "low": v["low"],
             "out": v["out"], "items": v["ok"] + v["low"] + v["out"]} for c, v in groups.items()]
    return sorted(rows, key=lambda r: (-r["items"], r["category"]))[:12]


def stock_vs_minimum(db: Session, campus_id: int, category_id: int | None = None, item_id: int | None = None) -> list[dict]:
    """The items furthest below their minimum, each in its own unit."""
    from app.models.master_data import Unit

    units = dict(db.query(Unit.id, Unit.symbol).filter(Unit.campus_id == campus_id))
    rows = []
    for item, balance in stocked_items(db, campus_id, category_id, item_id):
        minimum = Decimal(str(item.minimum_stock or 0))
        if minimum <= 0:
            continue
        rows.append({"item_id": item.id, "item": item.name, "unit": units.get(item.standard_unit_id),
                     "stock": pa.qty_text(max(balance, ZERO)), "minimum": pa.qty_text(minimum),
                     "percent": int(min(max(balance, ZERO) / minimum * 100, 999)),
                     "link": f"/dashboard/stock/{item.id}"})
    return sorted(rows, key=lambda r: (r["percent"], r["item"]))[:10]


def movement_trend(db: Session, campus_id: int, start: date, end: date, *, item_id: int | None = None,
                   category_id: int | None = None) -> dict:
    """Stock in (receipts) against stock out (kitchen issues) per bucket: the
    number of entries, and with one item chosen, the quantities in its unit."""
    from app.models.master_data import Unit

    kind = bucket_kind(start, end)
    begin = datetime.combine(start, time.min, tzinfo=timezone.utc)
    finish = datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    query = (db.query(StockMovement.effective_at, StockMovement.movement_type, StockMovement.quantity,
                      StockMovement.direction)
             .join(Item, Item.id == StockMovement.item_id)
             .filter(StockMovement.campus_id == campus_id, StockMovement.effective_at >= begin,
                     StockMovement.effective_at < finish,
                     StockMovement.movement_type.in_(("RECEIPT", "ISSUE"))))
    if item_id:
        query = query.filter(StockMovement.item_id == item_id)
    if category_id:
        query = query.filter(Item.category_id == category_id)
    series = {b: {"in": ZERO, "out": ZERO} for b in buckets(start, end, kind)}
    for at, mtype, quantity, _direction in query.all():
        key = bucket_of(at.date(), kind)
        if key not in series:
            continue
        amount = Decimal(str(quantity)).copy_abs() if item_id else Decimal(1)
        series[key]["in" if mtype == "RECEIPT" else "out"] += amount
    unit = None
    if item_id:
        item = db.query(Item).filter(Item.id == item_id, Item.campus_id == campus_id).first()
        unit = db.query(Unit.symbol).filter(Unit.id == item.standard_unit_id).scalar() if item else None
    return {"bucket": kind, "measure": "quantity" if item_id else "entries", "unit": unit,
            "points": [{"date": b.isoformat(), "received": pa.qty_text(v["in"]), "consumed": pa.qty_text(v["out"])}
                       for b, v in series.items()]}


def frequent_adjustments(db: Session, campus_id: int, start: date, end: date) -> list[dict]:
    begin = datetime.combine(start, time.min, tzinfo=timezone.utc)
    finish = datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    rows = (db.query(Item.id, Item.name, func.count(StockMovement.id))
            .join(StockMovement, StockMovement.item_id == Item.id)
            .filter(StockMovement.campus_id == campus_id, StockMovement.movement_type == "ADJUSTMENT",
                    StockMovement.effective_at >= begin, StockMovement.effective_at < finish)
            .group_by(Item.id, Item.name).order_by(func.count(StockMovement.id).desc(), Item.name).limit(6).all())
    return [{"item_id": i, "item": name, "adjustments": n, "link": f"/dashboard/stock/{i}"} for i, name, n in rows]


# ============================================================
# PURCHASES AND SUPPLIERS
# ============================================================

def outstanding_bills(db: Session, campus_id: int, today: date) -> dict:
    paid = (db.query(SupplierPayment.purchase_id.label("pid"), func.sum(SupplierPayment.amount).label("paid"))
            .filter(SupplierPayment.campus_id == campus_id).group_by(SupplierPayment.purchase_id).subquery())
    owed = Purchase.grand_total - func.coalesce(paid.c.paid, 0)
    row = (db.query(func.count(case((owed > 0, Purchase.id))), func.coalesce(func.sum(case((owed > 0, owed), else_=0)), 0),
                    func.count(case((((owed > 0) & (Purchase.due_date < today)), Purchase.id))),
                    func.count(case((Purchase.verification_status == "PENDING", Purchase.id))))
           .outerjoin(paid, paid.c.pid == Purchase.id).filter(Purchase.campus_id == campus_id).one())
    return {"bills": int(row[0]), "amount": pa.money_text(row[1]), "overdue_bills": int(row[2]),
            "awaiting_verification": int(row[3])}


def purchase_kpis(db: Session, campus_id: int, start: date, end: date, today: date, *, with_bills: bool,
                  with_orders: bool, supplier_id: int | None = None) -> dict:
    from app.models.agent import AgentProposal
    from app.services.operations import current_issues

    out: dict = {}
    if with_bills:
        now = pa.bill_totals(db, campus_id, start, end, supplier_id)
        before_start, before_end = previous_period(start, end)
        before = pa.bill_totals(db, campus_id, before_start, before_end, supplier_id)
        out.update({"bills": now["bill_count"], "spend": pa.money_text(now["grand_total"]),
                    "spend_change": change(now["grand_total"], before["grand_total"]),
                    "outstanding": outstanding_bills(db, campus_id, today)})
        out["pending_receipts"] = (db.query(func.count(GoodsReceipt.id))
                                   .filter(GoodsReceipt.campus_id == campus_id, GoodsReceipt.status == "DRAFT").scalar()
                                   + db.query(func.count(AgentProposal.id)).filter(
                                       AgentProposal.campus_id == campus_id,
                                       AgentProposal.action_type == "RECORD_STOCK_RECEIPT",
                                       AgentProposal.status.in_(("DRAFT", "PENDING"))).scalar())
    if with_orders:
        counts = dict(db.query(PurchaseOrder.status, func.count(PurchaseOrder.id))
                      .filter(PurchaseOrder.campus_id == campus_id).group_by(PurchaseOrder.status))
        out["orders"] = {s: counts.get(s, 0) for s in ("DRAFT", "PLACED", "CLOSED", "CANCELLED")}
        late = current_issues(db, campus_id, today, kinds=("OVERDUE_DELIVERY", "NOT_RECEIVED"))
        out["overdue_deliveries"] = len(late)
    return out


def spend_series(db: Session, campus_id: int, start: date, end: date, *, supplier_id: int | None = None,
                 category_id: int | None = None, item_id: int | None = None) -> dict:
    """Purchase spending per bucket. Whole bills (with discounts and extra
    charges) unless a category or item is chosen, then the matching lines."""
    kind = bucket_kind(start, end)
    series = {b: ZERO for b in buckets(start, end, kind)}
    if category_id or item_id:
        for line in pa.purchase_lines(db, campus_id, start, end, supplier_id=supplier_id, category_id=category_id,
                                      item_id=item_id):
            series[bucket_of(line["purchase_date"], kind)] += line["line_total"]
        basis = "lines"
    else:
        query = (db.query(Purchase.purchase_date, func.sum(Purchase.grand_total))
                 .filter(Purchase.campus_id == campus_id, Purchase.purchase_date >= start, Purchase.purchase_date <= end))
        if supplier_id:
            query = query.filter(Purchase.supplier_id == supplier_id)
        for day, amount in query.group_by(Purchase.purchase_date):
            series[bucket_of(day, kind)] += pa.money(amount)
        basis = "bills"
    return {"bucket": kind, "basis": basis,
            "points": [{"date": b.isoformat(), "amount": pa.money_text(v)} for b, v in series.items()]}


def spend_by(db: Session, campus_id: int, start: date, end: date, group: str, *, supplier_id: int | None = None,
             category_id: int | None = None, item_id: int | None = None) -> list[dict]:
    """Line spending by supplier or by category (top 8, the rest as Other)."""
    names = (dict(db.query(Supplier.id, Supplier.name).filter(Supplier.campus_id == campus_id)) if group == "supplier"
             else dict(db.query(Category.id, Category.name).filter(Category.campus_id == campus_id)))
    totals: dict[int, Decimal] = defaultdict(lambda: ZERO)
    bills: dict[int, set] = defaultdict(set)
    for line in pa.purchase_lines(db, campus_id, start, end, supplier_id=supplier_id, category_id=category_id,
                                  item_id=item_id):
        key = line["supplier_id"] if group == "supplier" else line["category_id"]
        totals[key] += line["line_total"]
        bills[key].add(line["purchase_id"])
    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    rows = [{"id": k, "name": names.get(k, "Unknown"), "amount": pa.money_text(v), "bills": len(bills[k])}
            for k, v in ranked[:TOP]]
    rest = ranked[TOP:]
    if rest:
        rows.append({"id": None, "name": f"Other ({len(rest)})", "amount": pa.money_text(sum((v for _k, v in rest), ZERO)),
                     "bills": len(set().union(*(bills[k] for k, _v in rest)))})
    return rows


# ============================================================
# HEADCOUNT
# ============================================================

def session_headcounts(db: Session, campus_id: int, start: date, end: date, today: date,
                       meal_session_id: int | None = None) -> dict:
    """People per meal session: today, and per bucket over the period.
    Actual where recorded, otherwise expected (the dashboard's rule)."""
    sessions = (db.query(MealSession).filter(MealSession.campus_id == campus_id, MealSession.is_active.is_(True))
                .order_by(MealSession.id).all())
    if meal_session_id:
        sessions = [s for s in sessions if s.id == meal_session_id]
    ids = [s.id for s in sessions]
    records = (db.query(MealRecord).filter(MealRecord.campus_id == campus_id, MealRecord.status != "CANCELLED",
                                           MealRecord.meal_session_id.in_(ids or [0]),
                                           MealRecord.meal_date >= min(start, today), MealRecord.meal_date <= max(end, today))
               .all())
    kind = bucket_kind(start, end)
    series = {b: defaultdict(int) for b in buckets(start, end, kind)}
    days_seen = {b: defaultdict(set) for b in series}
    planned = actual = 0
    today_rows: dict[int, dict] = {}
    for r in records:
        people_actual, people_expected = total(r, "actual"), total(r, "expected")
        people = people_actual if people_actual is not None else people_expected
        if r.meal_date == today:
            entry = today_rows.setdefault(r.meal_session_id, {"actual": None, "expected": None})
            if people_actual is not None:
                entry["actual"] = (entry["actual"] or 0) + people_actual
            if people_expected is not None:
                entry["expected"] = (entry["expected"] or 0) + people_expected
        if start <= r.meal_date <= end and people is not None:
            key = bucket_of(r.meal_date, kind)
            series[key][r.meal_session_id] += people
            days_seen[key][r.meal_session_id].add(r.meal_date)
            if people_actual is not None and people_expected is not None:
                planned += people_expected
                actual += people_actual
    # Weekly and monthly points are daily averages, so a longer bucket does
    # not look like more people.
    points = []
    for b, values in series.items():
        point = {"date": b.isoformat()}
        for s in sessions:
            seen = len(days_seen[b][s.id])
            point[str(s.id)] = round(values[s.id] / seen) if seen else None
        points.append(point)
    return {
        "bucket": kind, "average": kind != "day",
        "sessions": [{"id": s.id, "name": s.name} for s in sessions],
        "points": points,
        "today": [{"session_id": s.id, "session": s.name, **today_rows.get(s.id, {"actual": None, "expected": None})}
                  for s in sessions],
        "planned_vs_actual": {"planned": planned, "actual": actual} if planned else None,
    }


# ============================================================
# TASKS
# ============================================================

def task_analytics(db: Session, campus_id: int, start: date, end: date, today: date, user_id: int,
                   only_own: bool) -> dict:
    from app.models.tasks import StaffTask
    from app.models.user import User

    base = db.query(StaffTask).filter(StaffTask.campus_id == campus_id)
    if only_own:
        base = base.filter(StaffTask.assigned_to == user_id)
    active = base.filter(StaffTask.status.in_(("OPEN", "IN_PROGRESS")))
    begin = datetime.combine(start, time.min, tzinfo=timezone.utc)
    finish = datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    done_in_range = base.filter(StaffTask.status == "DONE", StaffTask.completed_at >= begin,
                                StaffTask.completed_at < finish)

    def grouped(query, column):
        return dict(query.with_entities(column, func.count(StaffTask.id)).group_by(column))

    people = grouped(active, StaffTask.assigned_to)
    names = dict(db.query(User.id, User.full_name).filter(User.id.in_(set(people) or {0})))
    kind = bucket_kind(start, end)
    trend = {b: 0 for b in buckets(start, end, kind)}
    for (at,) in done_in_range.with_entities(StaffTask.completed_at):
        key = bucket_of(at.date(), kind)
        if key in trend:
            trend[key] += 1
    return {
        "open": active.count(),
        "overdue": active.filter(StaffTask.due_date.isnot(None), StaffTask.due_date < today).count(),
        "completed": done_in_range.count(),
        "system_open": active.filter(StaffTask.source == "SYSTEM").count(),
        "mine": active.filter(StaffTask.assigned_to == user_id).count(),
        "by_priority": grouped(active, StaffTask.priority),
        "by_category": grouped(active, StaffTask.category),
        "by_source": grouped(active, StaffTask.source),
        "by_assignee": sorted(({"name": names.get(k, "Unknown"), "open": v} for k, v in people.items()),
                              key=lambda r: -r["open"])[:6],
        "completion_trend": {"bucket": kind, "points": [{"date": b.isoformat(), "completed": v} for b, v in trend.items()]},
    }


# ============================================================
# INSIGHTS AND SUMMARY
# ============================================================

ISSUE_LINKS = {"LOW_STOCK": "/dashboard/stock", "EXPIRING": "/dashboard/stock", "EXPIRED": "/dashboard/stock",
               "OVERDUE_TASK": "/dashboard/tasks", "PENDING_APPROVAL": "/dashboard/approvals"}


def insights(db: Session, campus_id: int, today: date, sections: dict, allowed_kinds: set[str]) -> list[dict]:
    """Actionable findings from the records, most severe first, each with a
    link to where it is handled. Only kinds the user may read are included."""
    from app.services.operations import SEVERITY_RANK, current_issues

    found: list[dict] = []
    grouped: dict[str, list[dict]] = defaultdict(list)
    for issue in current_issues(db, campus_id, today):
        if issue["type"] in allowed_kinds:
            grouped[issue["type"]].append(issue)
    for kind, issues in grouped.items():
        first = issues[0]
        title = first["title"] if len(issues) == 1 else f"{first['title']} and {len(issues) - 1} more"
        found.append({"kind": kind, "severity": first["severity"], "title": title, "count": len(issues),
                      "link": first.get("link") or ISSUE_LINKS.get(kind, "/dashboard")})
    purchases = sections.get("purchases") or {}
    outstanding = purchases.get("outstanding") or {}
    if outstanding.get("overdue_bills"):
        n = outstanding["overdue_bills"]
        found.append({"kind": "OVERDUE_BILLS", "severity": "HIGH", "count": n, "link": "/dashboard/items?tab=bills",
                      "title": f"{n} supplier bill{'s are' if n != 1 else ' is'} past the due date and not fully paid"})
    if outstanding.get("awaiting_verification"):
        n = outstanding["awaiting_verification"]
        found.append({"kind": "BILLS_TO_VERIFY", "severity": "MEDIUM", "count": n, "link": "/dashboard/items?tab=bills",
                      "title": f"{n} supplier bill{'s' if n != 1 else ''} waiting for verification"})
    if purchases.get("pending_receipts"):
        n = purchases["pending_receipts"]
        found.append({"kind": "PENDING_RECEIPTS", "severity": "MEDIUM", "count": n, "link": "/dashboard/receipts",
                      "title": f"{n} stock receipt{'s' if n != 1 else ''} not yet accepted"})
    spend = purchases.get("spend_change")
    if spend and spend.get("percent") is not None and abs(Decimal(spend["percent"])) >= 20:
        up = Decimal(spend["percent"]) > 0
        found.append({"kind": "SPENDING_CHANGE", "severity": "MEDIUM" if up else "LOW", "count": None,
                      "link": "/dashboard/analysis/purchases",
                      "title": f"Purchase spending is {'up' if up else 'down'} {abs(Decimal(spend['percent']))}% "
                               "on the previous period"})
    head = sections.get("headcount_change")
    if head and head.get("percent") is not None and abs(Decimal(head["percent"])) >= 15:
        up = Decimal(head["percent"]) > 0
        found.append({"kind": "HEADCOUNT_CHANGE", "severity": "LOW", "count": None,
                      "link": "/dashboard/headcount",
                      "title": f"Average daily headcount is {'up' if up else 'down'} {abs(Decimal(head['percent']))}% "
                               "on the previous period"})
    rank = {**SEVERITY_RANK}
    found.sort(key=lambda f: (rank.get(f["severity"], 9), f["kind"]))
    return found[:12]


def summary_text(sections: dict, found: list[dict]) -> str:
    """A plain summary written from the figures above (no AI model): the
    same numbers, in words."""
    parts = []
    inv = sections.get("inventory")
    if inv:
        bits = []
        if inv["out_of_stock"]:
            bits.append(f"{inv['out_of_stock']} out of stock")
        if inv["low_stock"]:
            bits.append(f"{inv['low_stock']} low")
        if inv["expired_batches"]:
            bits.append(f"{inv['expired_batches']} expired batch{'es' if inv['expired_batches'] != 1 else ''}")
        parts.append(f"Of {inv['items']} stocked items, " + (", ".join(bits) if bits else "none need attention") + ".")
    pur = sections.get("purchases") or {}
    if "spend" in pur:
        line = f"Purchases in the period: ₹{pur['spend']} across {pur['bills']} bill{'s' if pur['bills'] != 1 else ''}"
        if pur.get("spend_change") and pur["spend_change"].get("percent") is not None:
            line += f" ({pur['spend_change']['percent']}% against the previous period)"
        parts.append(line + ".")
    tasks = sections.get("tasks")
    if tasks:
        parts.append(f"{tasks['open']} open task{'s' if tasks['open'] != 1 else ''}"
                     + (f", {tasks['overdue']} overdue" if tasks["overdue"] else "") + ".")
    urgent = [f for f in found if f["severity"] in ("CRITICAL", "HIGH")]
    if urgent:
        parts.append(f"{len(urgent)} urgent item{'s' if len(urgent) != 1 else ''} below need action first.")
    elif sections:
        parts.append("Nothing urgent needs action right now.")
    return " ".join(parts)
