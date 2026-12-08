"""Data sources for automation rules: what a rule can look at, and the real
campus records behind each metric. Nothing here writes.

Each source returns `subjects`: the things a condition is checked against
(an item, a meal session, a task, a bill, or the whole campus), each with
its metric values, a label, a link to the record and a stable key. The key
is what makes alerts idempotent: a rule has at most one unresolved alert per
key, and when a key stops matching its alert recovers.

Figures come from existing business logic wherever it exists:
- stock balances: the stock ledger (routes.stock.balances_subquery);
- food used and its value: cost_price.consumption_lines / unit_costs
  (weighted average purchase price), the Cost Tracking page's basis;
- food wasted: the estimated cost recorded on each waste entry;
- waste percentage = food wasted cost / food used value x 100, both for
  the same period and scope (None when nothing was used: never 0%);
- headcount: meal records, actual and expected (dashboard rule);
- deliveries: operations.current_issues (the system-task detection);
- bills: supplier payments, due dates and verification (M9).

Menus and ingredient availability are not offered: the application has no
ingredient-requirement calculation to build them on (meal plans were
removed), and a rule must not invent one.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Callable

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.kitchen_ops import HygieneInspection, KitchenStaff
from app.models.master_data import Item, MealSession, Supplier, Unit
from app.models.meals import MealRecord
from app.models.purchases import (
    Purchase, PurchaseItem, PurchaseOrder, PurchaseOrderItem, StockMovement, SupplierPayment,
)
from app.models.tasks import StaffTask
from app.services.automation.conditions import Metric

ZERO = Decimal("0")
HUNDRED = Decimal("100")


@dataclass
class Scope:
    campus_id: int
    today: date
    window_days: int = 1
    item_id: int | None = None
    category_id: int | None = None
    staff_id: int | None = None
    supplier_id: int | None = None
    meal_session_id: int | None = None
    rule_id: int | None = None

    @property
    def start(self) -> date:
        return self.today - timedelta(days=self.window_days - 1)


@dataclass
class Subject:
    key: str
    label: str
    link: str
    values: dict
    details: dict = field(default_factory=dict)


@dataclass
class Source:
    key: str
    label: str
    description: str
    subject: str                      # what each subject is, for the preview
    metrics: dict[str, Metric]
    scopes: tuple[str, ...]
    windowed: bool
    events: tuple[str, ...]           # change kinds that re-evaluate it
    fetch: Callable[[Session, Scope], tuple[int, list[Subject]]]


def _metrics(*items: Metric) -> dict[str, Metric]:
    return {m.key: m for m in items}


def _dec(value) -> Decimal:
    return Decimal(str(value or 0))


def _pct(part: Decimal, whole: Decimal) -> Decimal | None:
    return (part / whole * HUNDRED).quantize(Decimal("0.01")) if whole > 0 else None


def _items(db: Session, s: Scope) -> list[Item]:
    query = db.query(Item).filter(Item.campus_id == s.campus_id, Item.is_active.is_(True),
                                  func.coalesce(Item.item_kind, "RAW") != "OUTSOURCED")
    if s.item_id:
        query = query.filter(Item.id == s.item_id)
    elif s.category_id:
        query = query.filter(Item.category_id == s.category_id)
    return query.order_by(Item.id).all()


def _units(db: Session, campus_id: int) -> dict[int, str]:
    return dict(db.query(Unit.id, Unit.symbol).filter(Unit.campus_id == campus_id))


def _balances(db: Session, campus_id: int) -> dict[int, Decimal]:
    from app.api.routes.stock import balances_subquery

    sub = balances_subquery(db, campus_id)
    return {i: _dec(b) for i, b in db.query(sub.c.item_id, sub.c.balance)}


# ============================================================
# INVENTORY
# ============================================================

def inventory(db: Session, s: Scope) -> tuple[int, list[Subject]]:
    items = _items(db, s)
    stock = _balances(db, s.campus_id)
    units = _units(db, s.campus_id)
    moved = {i for (i,) in db.query(StockMovement.item_id).filter(StockMovement.campus_id == s.campus_id).distinct()}
    expiry = dict(db.query(PurchaseItem.item_id, func.min(PurchaseItem.expiry_date))
                  .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
                  .filter(Purchase.campus_id == s.campus_id, PurchaseItem.expiry_date.isnot(None),
                          PurchaseItem.expiry_date >= s.today - timedelta(days=30),
                          PurchaseItem.item_id.in_([i.id for i in items] or [0]))
                  .group_by(PurchaseItem.item_id))
    out = []
    for item in items:
        balance = stock.get(item.id, ZERO)
        minimum = _dec(item.minimum_stock)
        if item.id not in moved:
            status = "NOT_STOCKED"
        elif balance <= 0:
            status = "OUT"
        elif minimum > 0 and balance < minimum:
            status = "LOW"
        else:
            status = "IN_STOCK"
        nearest = expiry.get(item.id) if balance > 0 else None
        unit = units.get(item.standard_unit_id, "")
        out.append(Subject(f"item:{item.id}", item.name, "/dashboard/items?tab=overview",
                           {"stock_quantity": balance, "minimum_stock": minimum,
                            "stock_percent_of_minimum": _pct(balance, minimum), "stock_status": status,
                            "days_to_expiry": Decimal((nearest - s.today).days) if nearest else None},
                           {"item_id": item.id, "unit": unit}))
    return len(items), out


# ============================================================
# STOCK MOVEMENTS
# ============================================================

def stock_movements(db: Session, s: Scope) -> tuple[int, list[Subject]]:
    items = _items(db, s)
    ids = [i.id for i in items] or [0]
    rows = (db.query(StockMovement)
            .filter(StockMovement.campus_id == s.campus_id, StockMovement.item_id.in_(ids),
                    func.date(StockMovement.effective_at) >= s.start, func.date(StockMovement.effective_at) <= s.today)
            .all())
    originals = dict(db.query(StockMovement.id, StockMovement.movement_type).filter(
        StockMovement.id.in_([r.reversal_of_id for r in rows if r.reversal_of_id] or [0])))
    received, issued, adjusted = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    count: dict[int, int] = defaultdict(int)
    for row in rows:
        kind, sign = row.movement_type, Decimal(1)
        if kind == "REVERSAL":
            kind, sign = originals.get(row.reversal_of_id, ""), Decimal(-1)
        quantity = _dec(row.quantity) * sign
        if kind == "RECEIPT":
            received[row.item_id] += quantity
        elif kind == "ISSUE":
            issued[row.item_id] += quantity
        elif kind == "UNUSED_RETURN":
            issued[row.item_id] -= quantity
        elif kind == "ADJUSTMENT":
            adjusted[row.item_id] += quantity
        count[row.item_id] += 1
    units = _units(db, s.campus_id)
    return len(rows), [Subject(f"item:{i.id}", i.name, "/dashboard/ledger",
                               {"received_quantity": received[i.id], "issued_quantity": issued[i.id],
                                "adjustment_quantity": adjusted[i.id], "movement_count": Decimal(count[i.id])},
                               {"item_id": i.id, "unit": units.get(i.standard_unit_id, ""),
                                "from": s.start.isoformat(), "to": s.today.isoformat()})
                       for i in items]


# ============================================================
# WASTE AND CONSUMPTION (Cost Tracking's basis)
# ============================================================

def _in_scope(item_id, s: Scope, item_categories: dict) -> bool:
    if s.item_id:
        return item_id == s.item_id
    if s.category_id:
        return item_categories.get(item_id) == s.category_id
    return True


def _used_and_wasted(db: Session, s: Scope) -> dict:
    from app.services.cost_price import consumption_lines, unit_costs, waste_entries

    categories = dict(db.query(Item.id, Item.category_id).filter(Item.campus_id == s.campus_id))
    costs = unit_costs(db, s.campus_id, s.today)
    used_value, used_quantity, issue_lines, not_costed = ZERO, ZERO, 0, set()
    for line in consumption_lines(db, s.campus_id, s.start, s.today):
        if not _in_scope(line["item_id"], s, categories):
            continue
        issue_lines += 1
        used_quantity += line["quantity"]
        cost = costs.get(line["item_id"])
        if cost is None:
            not_costed.add(line["item_id"])
        else:
            used_value += line["quantity"] * cost
    wasted_cost, wasted_quantity, entries = ZERO, ZERO, 0
    for entry in waste_entries(db, s.campus_id, s.start, s.today):
        if (s.item_id or s.category_id) and not _in_scope(entry["item_id"], s, categories):
            continue
        entries += 1
        wasted_cost += entry["cost"]
        wasted_quantity += entry["quantity"]
    return {"used_value": used_value.quantize(Decimal("0.01")), "used_quantity": used_quantity,
            "issue_lines": issue_lines, "not_costed": len(not_costed),
            "wasted_cost": wasted_cost, "wasted_quantity": wasted_quantity, "entries": entries}


def _campus_subject(db: Session, s: Scope, prefix: str) -> tuple[str, str]:
    if s.item_id:
        name = db.query(Item.name).filter(Item.id == s.item_id).scalar() or f"Item #{s.item_id}"
        return f"{prefix}:item:{s.item_id}", name
    if s.category_id:
        from app.models.master_data import Category

        name = db.query(Category.name).filter(Category.id == s.category_id).scalar() or "Category"
        return f"{prefix}:category:{s.category_id}", name
    return f"{prefix}:campus", "Whole campus"


def waste(db: Session, s: Scope) -> tuple[int, list[Subject]]:
    figures = _used_and_wasted(db, s)
    key, label = _campus_subject(db, s, "waste")
    one_item = bool(s.item_id)
    values = {"waste_cost": figures["wasted_cost"], "waste_quantity": figures["wasted_quantity"] if one_item else None,
              "waste_percent": _pct(figures["wasted_cost"], figures["used_value"]),
              "waste_entries": Decimal(figures["entries"]), "food_used_cost": figures["used_value"]}
    details = {"from": s.start.isoformat(), "to": s.today.isoformat(), "not_costed_items": figures["not_costed"],
               "basis": "Waste percentage = estimated cost of waste entries / value of food used (weighted average "
                        "purchase price) in the same period."}
    return figures["entries"] + figures["issue_lines"], [Subject(key, label, "/dashboard/waste", values, details)]


def consumption(db: Session, s: Scope) -> tuple[int, list[Subject]]:
    figures = _used_and_wasted(db, s)
    key, label = _campus_subject(db, s, "consumption")
    values = {"consumption_cost": figures["used_value"],
              "consumption_quantity": figures["used_quantity"] if s.item_id else None,
              "issue_lines": Decimal(figures["issue_lines"]), "not_costed_items": Decimal(figures["not_costed"])}
    return figures["issue_lines"], [Subject(key, label, "/dashboard/consumption", values,
                                            {"from": s.start.isoformat(), "to": s.today.isoformat()})]


# ============================================================
# HEADCOUNT (meal records)
# ============================================================

def headcount(db: Session, s: Scope) -> tuple[int, list[Subject]]:
    from app.services.dashboard_sections import total

    sessions = db.query(MealSession).filter(MealSession.campus_id == s.campus_id, MealSession.is_active.is_(True))
    if s.meal_session_id:
        sessions = sessions.filter(MealSession.id == s.meal_session_id)
    sessions = sessions.order_by(MealSession.id).all()
    records = (db.query(MealRecord).filter(MealRecord.campus_id == s.campus_id, MealRecord.status != "CANCELLED",
                                           MealRecord.meal_session_id.in_([m.id for m in sessions] or [0]),
                                           MealRecord.meal_date >= s.start, MealRecord.meal_date <= s.today).all())
    by_session = defaultdict(list)
    for r in records:
        by_session[r.meal_session_id].append(r)
    out = []
    for session in sessions:
        rows = by_session[session.id]
        planned = actual = 0
        both = 0
        actual_days = set()
        missing = 0
        for r in rows:
            a, e = total(r, "actual"), total(r, "expected")
            if a is not None:
                actual_days.add(r.meal_date)
            if a is not None and e is not None:
                planned, actual, both = planned + e, actual + a, both + 1
            if a is None and r.meal_date < s.today:
                missing += 1
        variance = _pct(Decimal(actual - planned), Decimal(planned)) if both else None
        actual_sum = sum((total(r, "actual") or 0) for r in rows)
        out.append(Subject(f"session:{session.id}", session.name, "/dashboard/headcount",
                           {"planned_headcount": Decimal(planned) if both else None,
                            "actual_headcount": Decimal(actual) if both else None,
                            "headcount_variance_percent": variance,
                            "average_actual_headcount": (Decimal(actual_sum) / len(actual_days)).quantize(Decimal("1"))
                            if actual_days else None,
                            "records_missing_actual": Decimal(missing)},
                           {"meal_session_id": session.id, "records": len(rows),
                            "from": s.start.isoformat(), "to": s.today.isoformat()}))
    return len(records), out


# ============================================================
# STAFF INSPECTIONS
# ============================================================

def inspections(db: Session, s: Scope) -> tuple[int, list[Subject]]:
    staff = db.query(KitchenStaff).filter(KitchenStaff.campus_id == s.campus_id, KitchenStaff.is_deleted.is_(False))
    if s.staff_id:
        staff = staff.filter(KitchenStaff.id == s.staff_id)
    staff = staff.order_by(KitchenStaff.id).all()
    rows = (db.query(HygieneInspection).filter(HygieneInspection.campus_id == s.campus_id,
                                               HygieneInspection.staff_id.in_([p.id for p in staff] or [0]),
                                               HygieneInspection.inspection_date >= s.start,
                                               HygieneInspection.inspection_date <= s.today)
            .order_by(HygieneInspection.inspection_date, HygieneInspection.id).all())
    by_staff = defaultdict(list)
    for r in rows:
        by_staff[r.staff_id].append(r)
    out = []
    for person in staff:
        mine = by_staff[person.id]
        latest = mine[-1] if mine else None
        out.append(Subject(f"staff:{person.id}", person.full_name, "/dashboard/kitchen-staff",
                           {"failed_inspections": Decimal(sum(1 for r in mine if r.result == "FAIL")),
                            "inspections": Decimal(len(mine)),
                            "latest_score": Decimal(latest.score) if latest and latest.score is not None else None,
                            "latest_result": latest.result if latest else None},
                           {"staff_id": person.id, "latest_inspection_id": latest.id if latest else None,
                            "from": s.start.isoformat(), "to": s.today.isoformat()}))
    return len(rows), out


# ============================================================
# TASKS
# ============================================================

def tasks(db: Session, s: Scope) -> tuple[int, list[Subject]]:
    rows = db.query(StaffTask).filter(StaffTask.campus_id == s.campus_id,
                                      StaffTask.status.in_(("OPEN", "IN_PROGRESS"))).order_by(StaffTask.id).all()
    out = []
    for t in rows:
        # A rule never alerts on the tasks it created itself.
        if s.rule_id and (t.issue_details or {}).get("automation_rule_id") == s.rule_id:
            continue
        created = t.created_at.date() if t.created_at else s.today
        out.append(Subject(f"task:{t.id}", t.title, f"/dashboard/tasks?task={t.id}",
                           {"task_status": t.status, "task_priority": t.priority,
                            "days_overdue": Decimal((s.today - t.due_date).days) if t.due_date else None,
                            "days_open": Decimal((s.today - created).days), "task_source": t.source or "ADMIN"},
                           {"task_id": t.id, "assigned_to": t.assigned_to,
                            "due_date": t.due_date.isoformat() if t.due_date else None}))
    return len(rows), out


# ============================================================
# PURCHASE ORDERS, DELIVERIES, SUPPLIER BILLS
# ============================================================

def purchase_orders(db: Session, s: Scope) -> tuple[int, list[Subject]]:
    from app.services.operations import _accepted_by_purchase_item

    query = (db.query(PurchaseOrder, Supplier.name).outerjoin(Supplier, Supplier.id == PurchaseOrder.supplier_id)
             .filter(PurchaseOrder.campus_id == s.campus_id, PurchaseOrder.status.in_(("DRAFT", "PLACED"))))
    if s.supplier_id:
        query = query.filter(PurchaseOrder.supplier_id == s.supplier_id)
    orders = query.order_by(PurchaseOrder.id).all()
    lines = db.query(PurchaseOrderItem).filter(
        PurchaseOrderItem.purchase_order_id.in_([o.id for o, _ in orders] or [0])).all()
    billed = db.query(PurchaseItem.id, PurchaseItem.purchase_order_item_id).filter(
        PurchaseItem.campus_id == s.campus_id,
        PurchaseItem.purchase_order_item_id.in_([ln.id for ln in lines] or [0])).all()
    accepted = _accepted_by_purchase_item(db, s.campus_id, [b for b, _ in billed])
    received = defaultdict(lambda: ZERO)
    for bill_line, order_line in billed:
        received[order_line] += accepted.get(bill_line, ZERO)
    by_order = defaultdict(list)
    for ln in lines:
        by_order[ln.purchase_order_id].append(ln)
    out = []
    for order, supplier in orders:
        pending = sum(1 for ln in by_order[order.id] if _dec(ln.quantity) - received[ln.id] > 0)
        done = len(by_order[order.id]) - pending
        state = "RECEIVED" if not pending else "PARTLY_RECEIVED" if any(received[ln.id] > 0 for ln in by_order[order.id]) \
            else "NOT_RECEIVED"
        out.append(Subject(f"po:{order.id}", f"{order.order_number} · {supplier or 'Supplier'}",
                           f"/dashboard/purchase-orders/{order.id}",
                           {"order_status": order.status, "receiving_state": state if order.status == "PLACED" else None,
                            "days_overdue": Decimal((s.today - order.expected_date).days) if order.expected_date else None,
                            "days_since_order": Decimal((s.today - order.order_date).days),
                            "pending_lines": Decimal(pending)},
                           {"purchase_order_id": order.id, "lines_received": done}))
    return len(orders), out


DELIVERY_KINDS = ("NOT_RECEIVED", "OVERDUE_DELIVERY", "DELAYED_DELIVERY")


def deliveries(db: Session, s: Scope) -> tuple[int, list[Subject]]:
    from app.services.operations import current_issues

    found = current_issues(db, s.campus_id, s.today, kinds=DELIVERY_KINDS)
    out = []
    for issue in found:
        d = issue["details"]
        if s.supplier_id:
            supplier = db.query(Supplier.name).filter(Supplier.id == s.supplier_id).scalar()
            if d.get("supplier") != supplier:
                continue
        days = d.get("days_overdue", d.get("days_waiting"))
        out.append(Subject(issue["key"], issue["title"], issue["link"],
                           {"delivery_state": issue["type"], "days_waiting": Decimal(days) if days is not None else None,
                            "pending_lines": Decimal(len(d.get("lines") or []))},
                           {"message": issue["message"], "reference": d.get("reference")}))
    return len(found), out


def supplier_bills(db: Session, s: Scope) -> tuple[int, list[Subject]]:
    paid = (db.query(SupplierPayment.purchase_id, func.coalesce(func.sum(SupplierPayment.amount), 0))
            .filter(SupplierPayment.campus_id == s.campus_id).group_by(SupplierPayment.purchase_id).subquery())
    query = (db.query(Purchase, func.coalesce(paid.c[1], 0), Supplier.name)
             .outerjoin(paid, paid.c.purchase_id == Purchase.id)
             .outerjoin(Supplier, Supplier.id == Purchase.supplier_id)
             .filter(Purchase.campus_id == s.campus_id,
                     (Purchase.grand_total - func.coalesce(paid.c[1], 0) > 0) | (Purchase.purchase_date >= s.start)))
    if s.supplier_id:
        query = query.filter(Purchase.supplier_id == s.supplier_id)
    rows = query.order_by(Purchase.id).all()
    out = []
    for bill, paid_total, supplier in rows:
        total_, paid_ = _dec(bill.grand_total), _dec(paid_total)
        outstanding = max(total_ - paid_, ZERO)
        status = "PAID" if paid_ == total_ else "OVERPAID" if paid_ > total_ else "UNPAID" if paid_ == 0 else "PARTIALLY_PAID"
        out.append(Subject(f"bill:{bill.id}", f"{bill.invoice_number} · {supplier or 'Supplier'}",
                           "/dashboard/items?tab=bills",
                           {"outstanding_amount": outstanding, "bill_total": total_,
                            "days_since_bill": Decimal((s.today - bill.purchase_date).days),
                            "days_overdue": Decimal((s.today - bill.due_date).days) if bill.due_date else None,
                            "payment_status": status,
                            "verification_status": bill.verification_status or "NOT_REVIEWED"},
                           {"purchase_id": bill.id}))
    return len(rows), out


# ============================================================
# CATALOGUE
# ============================================================

M = Metric
# Kept outside SOURCES: a user-named source with no data (owner request 7 Dec 2026).
OTHER_SOURCE = "OTHER"
SOURCES: dict[str, Source] = {s.key: s for s in (
    Source("INVENTORY", "Inventory and stock", "Each active stocked item: current balance, minimum level, status "
           "and nearest expiry.", "item",
           _metrics(M("stock_quantity", "Stock on hand", "number", description="In the item's standard unit"),
                    M("minimum_stock", "Minimum stock", "number"),
                    M("stock_percent_of_minimum", "Stock as % of minimum", "percent"),
                    M("stock_status", "Stock status", "status", choices=("IN_STOCK", "LOW", "OUT", "NOT_STOCKED")),
                    M("days_to_expiry", "Days to nearest expiry", "days",
                      description="Of purchase lines with an expiry date, while the item is in stock")),
           ("item", "category"), False, ("stock", "waste"), inventory),
    Source("STOCK_MOVEMENTS", "Stock movements", "Per item over the window: received, issued (net of unused "
           "returns) and adjusted, from the stock ledger.", "item",
           _metrics(M("received_quantity", "Quantity received", "number"),
                    M("issued_quantity", "Quantity issued", "number"),
                    M("adjustment_quantity", "Net adjustment", "number"),
                    M("movement_count", "Number of movements", "number")),
           ("item", "category"), True, ("stock",), stock_movements),
    Source("WASTE", "Food waste", "Waste over the window for the campus, a category or one item, and as a "
           "percentage of the food used.", "campus, category or item",
           _metrics(M("waste_percent", "Waste percentage", "percent",
                      description="Waste cost / value of food used in the same period"),
                    M("waste_cost", "Waste cost", "money"),
                    M("waste_quantity", "Waste quantity (one item only)", "number"),
                    M("waste_entries", "Number of waste entries", "number"),
                    M("food_used_cost", "Value of food used", "money")),
           ("item", "category"), True, ("waste", "stock"), waste),
    Source("CONSUMPTION", "Food consumption", "Confirmed kitchen issues over the window, valued at weighted "
           "average purchase price.", "campus, category or item",
           _metrics(M("consumption_cost", "Value of food used", "money"),
                    M("consumption_quantity", "Quantity used (one item only)", "number"),
                    M("issue_lines", "Issue lines", "number"),
                    M("not_costed_items", "Items without a purchase price", "number")),
           ("item", "category"), True, ("stock",), consumption),
    Source("HEADCOUNT", "Headcount and meal records", "Per meal session over the window: planned against actual "
           "people, and records still missing an actual count.", "meal session",
           _metrics(M("headcount_variance_percent", "Actual vs planned (%)", "percent",
                      description="(actual − planned) / planned, records with both"),
                    M("planned_headcount", "Planned people", "number"),
                    M("actual_headcount", "Actual people", "number"),
                    M("average_actual_headcount", "Average actual people per day", "number"),
                    M("records_missing_actual", "Past records without an actual count", "number")),
           ("meal_session",), True, ("meal",), headcount),
    Source("INSPECTIONS", "Staff inspections", "Hygiene inspections per kitchen staff member over the window.",
           "staff member",
           _metrics(M("failed_inspections", "Failed inspections", "number"),
                    M("inspections", "Inspections", "number"),
                    M("latest_score", "Latest score", "number"),
                    M("latest_result", "Latest result", "status", choices=("PASS", "FAIL"))),
           ("staff",), True, ("hygiene",), inspections),
    Source("TASKS", "Tasks", "Open and in-progress tasks (assigned and system tasks).", "task",
           _metrics(M("days_overdue", "Days overdue", "days", description="Negative while still before the due date"),
                    M("days_open", "Days open", "days"),
                    M("task_status", "Status", "status", choices=("OPEN", "IN_PROGRESS")),
                    M("task_priority", "Priority", "status", choices=("LOW", "NORMAL", "HIGH")),
                    M("task_source", "Source", "status", choices=("ADMIN", "SYSTEM"))),
           (), False, ("task",), tasks),
    Source("PURCHASE_ORDERS", "Purchase orders", "Draft and placed purchase orders with their receiving state.",
           "purchase order",
           _metrics(M("days_overdue", "Days past expected delivery", "days"),
                    M("days_since_order", "Days since ordered", "days"),
                    M("order_status", "Order status", "status", choices=("DRAFT", "PLACED")),
                    M("receiving_state", "Receiving state", "status",
                      choices=("NOT_RECEIVED", "PARTLY_RECEIVED", "RECEIVED")),
                    M("pending_lines", "Lines still to receive", "number")),
           ("supplier",), False, ("purchase",), purchase_orders),
    Source("DELIVERIES", "Supplier deliveries", "Bills with stock still to receive and placed orders past their "
           "expected delivery (the system-task detection).", "delivery",
           _metrics(M("days_waiting", "Days waiting or overdue", "days"),
                    M("delivery_state", "Delivery state", "status", choices=DELIVERY_KINDS),
                    M("pending_lines", "Lines still to receive", "number")),
           ("supplier",), False, ("purchase", "stock"), deliveries),
    Source("SUPPLIER_BILLS", "Supplier bills and payments", "Unpaid bills, and bills dated within the window.",
           "supplier bill",
           _metrics(M("outstanding_amount", "Outstanding", "money"),
                    M("bill_total", "Bill total", "money"),
                    M("days_overdue", "Days past due date", "days"),
                    M("days_since_bill", "Days since bill date", "days"),
                    M("payment_status", "Payment status", "status",
                      choices=("UNPAID", "PARTIALLY_PAID", "PAID", "OVERPAID")),
                    M("verification_status", "Verification status", "status",
                      choices=("DRAFT", "PENDING", "VERIFIED", "REJECTED", "NOT_REVIEWED"))),
           ("supplier",), True, ("purchase", "payment"), supplier_bills),
)}


def catalogue() -> list[dict]:
    return [{"key": s.key, "label": s.label, "description": s.description, "subject": s.subject,
             "windowed": s.windowed, "scopes": list(s.scopes),
             "metrics": [{"key": m.key, "label": m.label, "kind": m.kind, "choices": list(m.choices),
                          "description": m.description} for m in s.metrics.values()]}
            for s in SOURCES.values()]
