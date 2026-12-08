"""Operational dashboard and analysis figures (owner request 4 Dec 2026).

Every figure is computed from the campus's records; nothing is stored or
estimated on the client. Sections are gated by the viewer's permissions
(the route passes `can(code)`), so STAFF see only what their grants allow.

Valuation (interim rule, not a client decision): stock is valued at each
item's weighted average purchase cost in its standard unit (cost_price.
unit_costs); items without a costed purchase count as zero value and are
reported as `unvalued_items`.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.daily_menus import DailyMealRecord
from app.models.master_data import Category, Item, MealSession, Supplier
from app.models.outsourced import OutsourcedOrder, OutsourcedOrderLine
from app.models.purchases import Purchase, PurchaseItem, PurchaseOrder, StockMovement, SupplierPayment
from app.models.tasks import StaffTask
from app.models.user import User
from app.services import cost_price, operations

ZERO = Decimal("0")
SESSIONS = ("BREAKFAST", "LUNCH", "SNACK", "DINNER")
SESSION_LABELS = {"BREAKFAST": "Breakfast", "LUNCH": "Lunch", "SNACK": "Snacks", "DINNER": "Dinner"}


def money(value) -> str:
    return f"{Decimal(str(value or 0)).quantize(Decimal('0.01'))}"


def buckets(start: date, end: date) -> tuple[str, list[tuple[str, date, date]]]:
    """Daily buckets up to 62 days, otherwise monthly."""
    if (end - start).days <= 62:
        days = [(start + timedelta(days=i)) for i in range((end - start).days + 1)]
        return "day", [(d.isoformat(), d, d) for d in days]
    out, cursor = [], start.replace(day=1)
    while cursor <= end:
        nxt = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
        out.append((cursor.strftime("%Y-%m"), max(cursor, start), min(nxt - timedelta(days=1), end)))
        cursor = nxt
    return "month", out


def key_of(granularity: str, day: date) -> str:
    return day.isoformat() if granularity == "day" else day.strftime("%Y-%m")


# ------------------------------------------------------------
# series
# ------------------------------------------------------------

def purchase_series(db, campus_id, start, end, granularity, bucket_keys) -> dict:
    totals = defaultdict(lambda: ZERO)
    counts = defaultdict(int)
    for day, total in db.query(Purchase.purchase_date, Purchase.grand_total).filter(
            Purchase.campus_id == campus_id, Purchase.purchase_date >= start, Purchase.purchase_date <= end):
        totals[key_of(granularity, day)] += Decimal(str(total or 0))
        counts[key_of(granularity, day)] += 1
    by_supplier = defaultdict(lambda: ZERO)
    for name, total in (db.query(Supplier.name, func.sum(Purchase.grand_total))
                        .join(Supplier, Supplier.id == Purchase.supplier_id)
                        .filter(Purchase.campus_id == campus_id, Purchase.purchase_date >= start,
                                Purchase.purchase_date <= end).group_by(Supplier.name)):
        by_supplier[name] += Decimal(str(total or 0))
    by_category = defaultdict(lambda: ZERO)
    for name, total in (db.query(Category.name, func.sum(PurchaseItem.line_total))
                        .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
                        .join(Item, Item.id == PurchaseItem.item_id)
                        .join(Category, Category.id == Item.category_id)
                        .filter(Purchase.campus_id == campus_id, Purchase.purchase_date >= start,
                                Purchase.purchase_date <= end).group_by(Category.name)):
        by_category[name] += Decimal(str(total or 0))
    billed = sum(totals.values(), ZERO)
    paid = Decimal(str(db.query(func.coalesce(func.sum(SupplierPayment.amount), 0))
                       .join(Purchase, Purchase.id == SupplierPayment.purchase_id)
                       .filter(Purchase.campus_id == campus_id, Purchase.purchase_date >= start,
                               Purchase.purchase_date <= end).scalar() or 0))
    return {"points": [{"period": k, "amount": money(totals[k]), "bills": counts[k]} for k in bucket_keys],
            "total": money(sum(totals.values(), ZERO)), "bills": sum(counts.values()),
            "by_supplier": [{"supplier": s, "amount": money(v)}
                            for s, v in sorted(by_supplier.items(), key=lambda x: -x[1])[:8]],
            # Dashboard pie charts (5 Dec 2026): line value by item category
            # (before bill-level discount, charges and tax), and how much of
            # the period's bills is paid.
            "by_category": [{"category": c, "amount": money(v)}
                            for c, v in sorted(by_category.items(), key=lambda x: -x[1])],
            "payment": {"paid": money(min(paid, billed)), "outstanding": money(max(billed - paid, ZERO))}}


def stock_series(db, campus_id, start, end, granularity, bucket_list, costs) -> dict:
    """Stock value at each period end, and value received / issued in it."""
    rows = (db.query(StockMovement.item_id, StockMovement.movement_type, StockMovement.direction,
                     StockMovement.quantity, StockMovement.effective_at)
            .filter(StockMovement.campus_id == campus_id).all())
    current = defaultdict(lambda: ZERO)
    for item_id, _t, direction, qty, _at in rows:
        current[item_id] += direction * Decimal(str(qty))
    value_now = sum((max(b, ZERO) * costs.get(i, ZERO) for i, b in current.items()), ZERO)
    flows = defaultdict(lambda: {"in": ZERO, "out": ZERO})
    points = []
    dated = []
    for item_id, mtype, direction, qty, at in rows:
        day = at.date() if isinstance(at, datetime) else at
        value = Decimal(str(qty)) * costs.get(item_id, ZERO)
        dated.append((day, direction * value))
        if start <= day <= end:
            flows[key_of(granularity, day)]["in" if direction > 0 else "out"] += value
    for key, _a, b in bucket_list:
        later = sum((v for d, v in dated if d > b), ZERO)
        points.append({"period": key, "closing_value": money(value_now - later),
                       "received_value": money(flows[key]["in"]), "issued_value": money(flows[key]["out"])})
    return {"points": points, "current_value": money(value_now)}


def headcount_series(db, campus_id, start, end, granularity, bucket_keys) -> dict:
    per = defaultdict(lambda: defaultdict(int))
    totals = defaultdict(int)
    for day, meal_type, headcount in db.query(DailyMealRecord.meal_date, DailyMealRecord.meal_type,
                                              DailyMealRecord.headcount).filter(
            DailyMealRecord.campus_id == campus_id, DailyMealRecord.meal_date >= start, DailyMealRecord.meal_date <= end):
        per[key_of(granularity, day)][meal_type] += headcount
        totals[meal_type] += headcount
    return {"points": [{"period": k, **{s: per[k][s] for s in SESSIONS}} for k in bucket_keys],
            "by_session": [{"session": s, "label": SESSION_LABELS[s], "headcount": totals[s]} for s in SESSIONS],
            "total": sum(totals.values())}


def outsourced_series(db, campus_id, start, end, granularity, bucket_keys) -> dict:
    sessions = dict(db.query(MealSession.id, MealSession.name).filter(MealSession.campus_id == campus_id))
    totals = defaultdict(lambda: ZERO)
    by_session = defaultdict(lambda: ZERO)
    by_supplier = defaultdict(lambda: ZERO)
    rows = (db.query(OutsourcedOrder.meal_date, OutsourcedOrder.meal_session_id, Supplier.name,
                     func.sum(OutsourcedOrderLine.line_total))
            .join(OutsourcedOrderLine, OutsourcedOrderLine.order_id == OutsourcedOrder.id)
            .join(Supplier, Supplier.id == OutsourcedOrder.supplier_id)
            .filter(OutsourcedOrder.campus_id == campus_id, OutsourcedOrder.status == "ORDERED",
                    OutsourcedOrder.meal_date >= start, OutsourcedOrder.meal_date <= end)
            .group_by(OutsourcedOrder.meal_date, OutsourcedOrder.meal_session_id, Supplier.name))
    for day, session_id, supplier, total in rows:
        value = Decimal(str(total or 0))
        totals[key_of(granularity, day)] += value
        by_session[(sessions.get(session_id) or "Other").strip().title()] += value
        by_supplier[supplier] += value
    return {"points": [{"period": k, "amount": money(totals[k])} for k in bucket_keys],
            "total": money(sum(totals.values(), ZERO)),
            "by_session": [{"session": s, "amount": money(v)} for s, v in sorted(by_session.items(), key=lambda x: -x[1])],
            "by_supplier": [{"supplier": s, "amount": money(v)}
                            for s, v in sorted(by_supplier.items(), key=lambda x: -x[1])[:8]]}


def consumption_series(db, campus_id, start, end, granularity, bucket_keys, costs, names) -> dict:
    totals = defaultdict(lambda: ZERO)
    by_item = defaultdict(lambda: ZERO)
    for line in cost_price.consumption_lines(db, campus_id, start, end):
        value = line["quantity"] * costs.get(line["item_id"], ZERO)
        totals[key_of(granularity, line["date"])] += value
        by_item[line["item_id"]] += value
    return {"points": [{"period": k, "value": money(totals[k])} for k in bucket_keys],
            "total": money(sum(totals.values(), ZERO)),
            "top_items": [{"item": names.get(i, f"Item #{i}"), "value": money(v)}
                          for i, v in sorted(by_item.items(), key=lambda x: -x[1])[:8]]}


# ------------------------------------------------------------
# the dashboard
# ------------------------------------------------------------

def build(db: Session, user: User, start: date, end: date, today: date, can) -> dict:
    campus_id = user.campus_id
    granularity, bucket_list = buckets(start, end)
    keys = [k for k, _a, _b in bucket_list]
    costs = cost_price.unit_costs(db, campus_id, today)
    names = dict(db.query(Item.id, Item.name).filter(Item.campus_id == campus_id))
    issues = operations.current_issues(db, campus_id, today) if (can("inventory.read") or can("alert.read")) else []
    kinds = defaultdict(int)
    for i in issues:
        kinds[i["type"]] += 1
    manager = user.role.value in ("ADMIN", "KITCHEN_MANAGER")
    task_query = db.query(StaffTask).filter(StaffTask.campus_id == campus_id, StaffTask.status.in_(["OPEN", "IN_PROGRESS"]))
    if not manager:
        task_query = task_query.filter(StaffTask.assigned_to == user.id)
    active_tasks = task_query.order_by(StaffTask.priority == "HIGH", StaffTask.due_date.is_(None), StaffTask.due_date).all()

    kpis: dict = {"pending_tasks": len(active_tasks)}
    result: dict = {"period": {"date_from": start.isoformat(), "date_to": end.isoformat(), "granularity": granularity},
                    "kpis": kpis, "charts": {}, "lists": {}}
    if can("inventory.read"):
        stock = operations._balances(db, campus_id)
        items = operations._items(db, campus_id)
        valued = [i for i in items if i in costs]
        kpis["total_items"] = len(items)
        kpis["stock_value"] = money(sum((max(stock.get(i, ZERO), ZERO) * costs[i] for i in valued), ZERO))
        kpis["unvalued_items"] = len([i for i in items if i not in costs and stock.get(i, ZERO) > 0])
        kpis["low_stock_items"] = kinds["LOW_STOCK"]
        kpis["expiring_items"] = kinds["EXPIRING"] + kinds["EXPIRED"]
        kpis["expired_items"] = kinds["EXPIRED"]
        out_of_stock = sum(1 for i in items if stock.get(i, ZERO) <= 0)
        low = sum(1 for x in issues if x["type"] == "LOW_STOCK" and Decimal(x["details"]["quantity"]) > 0)
        result["lists"]["inventory_status"] = {
            "in_stock": len(items) - out_of_stock - low, "low": low, "out": out_of_stock,
            "expiring": kinds["EXPIRING"], "expired": kinds["EXPIRED"], "total": len(items)}
        result["charts"]["stock"] = stock_series(db, campus_id, start, end, granularity, bucket_list, costs)
    if can("purchase_bill.read"):
        kpis["pending_purchases"] = (db.query(func.count(PurchaseOrder.id)).filter(
            PurchaseOrder.campus_id == campus_id, PurchaseOrder.status.in_(["DRAFT", "PLACED"])).scalar() or 0) + \
            sum(1 for x in issues if x["type"] == "NOT_RECEIVED" and "purchase_id" in x["details"])
        kpis["overdue_deliveries"] = kinds["OVERDUE_DELIVERY"] + kinds["DELAYED_DELIVERY"]
        result["charts"]["purchases"] = purchase_series(db, campus_id, start, end, granularity, keys)
        suppliers = dict(db.query(Supplier.id, Supplier.name).filter(Supplier.campus_id == campus_id))
        result["lists"]["recent_purchases"] = [
            {"id": p.id, "reference": p.invoice_number, "supplier": suppliers.get(p.supplier_id),
             "date": p.purchase_date.isoformat(), "amount": money(p.grand_total)}
            for p in db.query(Purchase).filter(Purchase.campus_id == campus_id)
            .order_by(Purchase.purchase_date.desc(), Purchase.id.desc()).limit(5)]
    if can("meal.read"):
        kpis["today_headcount"] = int(db.query(func.coalesce(func.sum(DailyMealRecord.headcount), 0)).filter(
            DailyMealRecord.campus_id == campus_id, DailyMealRecord.meal_date == today).scalar() or 0)
        result["charts"]["headcount"] = headcount_series(db, campus_id, start, end, granularity, keys)
    if can("outsourced_food.read"):
        result["charts"]["outsourced"] = outsourced_series(db, campus_id, start, end, granularity, keys)
    if can("consumption.read") or can("inventory.read"):
        result["charts"]["consumption"] = consumption_series(db, campus_id, start, end, granularity, keys, costs, names)
    people = dict(db.query(User.id, User.full_name).filter(User.campus_id == campus_id))
    result["lists"]["pending_tasks"] = [
        {"id": t.id, "title": t.title, "priority": t.priority, "status": t.status, "source": t.source or "ADMIN",
         "assigned_to": people.get(t.assigned_to), "due_date": t.due_date.isoformat() if t.due_date else None,
         "overdue": bool(t.due_date and t.due_date < today)} for t in active_tasks[:6]]
    if can("alert.read") or manager:
        result["lists"]["critical_alerts"] = [
            {k: i[k] for k in ("type", "type_label", "severity", "title", "message", "link")}
            for i in issues if i["severity"] in ("CRITICAL", "HIGH")][:6]
    # Open tasks by state, for the dashboard pie chart (overdue wins).
    states = defaultdict(int)
    for t in active_tasks:
        states["overdue" if t.due_date and t.due_date < today else t.status.lower()] += 1
    result["charts"]["tasks"] = {"open": states["open"], "in_progress": states["in_progress"],
                                 "overdue": states["overdue"]}
    # Recent activity left the dashboard (owner request 5 Dec 2026); the audit
    # log keeps it.
    result["overview"] = overview(db, user, start, end, today, can, issues, manager)
    result["analytics"] = analytics(db, user, start, end, today, granularity, keys, can, manager)
    return result


ISSUE_FIELDS = ("type", "type_label", "severity", "title", "message", "link")


def overview(db: Session, user: User, start: date, end: date, today: date, can, issues: list[dict],
             manager: bool) -> dict:
    """The redesigned dashboard's panels (owner request 7 Dec 2026): one
    block per module, each only when the viewer may read that module. Every
    figure comes from the campus's own records."""
    from app.models.daily_menus import DailyMenu
    from app.models.kitchen_ops import Alert, HygieneInspection
    from app.models.stock import KitchenIssue, KitchenIssueItem
    from app.models.waste import WasteItem, WasteRecord

    campus_id = user.campus_id
    out: dict = {}
    if can("inventory.read"):
        out["low_stock"] = [{k: i[k] for k in ISSUE_FIELDS} for i in issues if i["type"] == "LOW_STOCK"][:6]
        out["expiring"] = [{k: i[k] for k in ISSUE_FIELDS} for i in issues if i["type"] in ("EXPIRING", "EXPIRED")][:6]
    if can("purchase_order.read"):
        counts = dict(db.query(PurchaseOrder.status, func.count(PurchaseOrder.id)).filter(
            PurchaseOrder.campus_id == campus_id).group_by(PurchaseOrder.status))
        suppliers = dict(db.query(Supplier.id, Supplier.name).filter(Supplier.campus_id == campus_id))
        open_orders = (db.query(PurchaseOrder).filter(PurchaseOrder.campus_id == campus_id,
                                                      PurchaseOrder.status.in_(["DRAFT", "PLACED"]))
                       .order_by(PurchaseOrder.expected_date.is_(None), PurchaseOrder.expected_date,
                                 PurchaseOrder.id.desc()).limit(5).all())
        out["purchase_orders"] = {
            "counts": {k.lower(): int(v) for k, v in counts.items()},
            "open": [{"id": o.id, "number": o.order_number, "supplier": suppliers.get(o.supplier_id),
                      "status": o.status, "expected_date": o.expected_date.isoformat() if o.expected_date else None,
                      "late": bool(o.status == "PLACED" and o.expected_date and o.expected_date < today)}
                     for o in open_orders]}
    if can("purchase_bill.read"):
        billed = Decimal(str(db.query(func.coalesce(func.sum(Purchase.grand_total), 0)).filter(
            Purchase.campus_id == campus_id, Purchase.purchase_date <= today).scalar() or 0))
        paid = Decimal(str(db.query(func.coalesce(func.sum(SupplierPayment.amount), 0)).filter(
            SupplierPayment.campus_id == campus_id, SupplierPayment.payment_date <= today).scalar() or 0))
        billed_period = Decimal(str(db.query(func.coalesce(func.sum(Purchase.grand_total), 0)).filter(
            Purchase.campus_id == campus_id, Purchase.purchase_date >= start, Purchase.purchase_date <= end).scalar() or 0))
        paid_period = Decimal(str(db.query(func.coalesce(func.sum(SupplierPayment.amount), 0)).filter(
            SupplierPayment.campus_id == campus_id, SupplierPayment.payment_date >= start,
            SupplierPayment.payment_date <= end).scalar() or 0))
        out["bills"] = {"billed_period": money(billed_period), "paid_period": money(paid_period),
                        "outstanding": money(billed - paid),
                        "bills_period": db.query(func.count(Purchase.id)).filter(
                            Purchase.campus_id == campus_id, Purchase.purchase_date >= start,
                            Purchase.purchase_date <= end).scalar() or 0}
    if can("consumption.read"):
        recent = (db.query(KitchenIssue).filter(KitchenIssue.campus_id == campus_id, KitchenIssue.status == "CONFIRMED")
                  .order_by(KitchenIssue.issue_date.desc(), KitchenIssue.id.desc()).limit(5).all())
        from app.models.master_data import Menu

        foods = dict(db.query(Menu.id, Menu.name).filter(Menu.id.in_({i.menu_id for i in recent if i.menu_id} or {0})))
        lines = dict(db.query(KitchenIssueItem.issue_id, func.count(KitchenIssueItem.id)).filter(
            KitchenIssueItem.issue_id.in_([i.id for i in recent] or [0])).group_by(KitchenIssueItem.issue_id))
        out["consumption"] = {
            "records_period": db.query(func.count(KitchenIssue.id)).filter(
                KitchenIssue.campus_id == campus_id, KitchenIssue.status == "CONFIRMED",
                KitchenIssue.issue_date >= start, KitchenIssue.issue_date <= end).scalar() or 0,
            "recent": [{"id": i.id, "number": i.issue_number, "date": i.issue_date.isoformat(),
                        "meal": i.consumption_type, "food": foods.get(i.menu_id), "items": lines.get(i.id, 0)}
                       for i in recent]}
    if can("waste_tracking.read"):
        rows = (db.query(WasteItem.waste_reason, func.count(WasteItem.id), func.coalesce(func.sum(WasteItem.estimated_cost), 0))
                .join(WasteRecord, WasteRecord.id == WasteItem.waste_record_id)
                .filter(WasteItem.campus_id == campus_id, WasteRecord.waste_date >= start, WasteRecord.waste_date <= end)
                .group_by(WasteItem.waste_reason).all())
        out["waste"] = {"entries": sum(int(c) for _r, c, _v in rows),
                        "cost": money(sum((Decimal(str(v)) for _r, _c, v in rows), ZERO)),
                        "by_reason": sorted(({"reason": r or "OTHER", "entries": int(c), "cost": money(v)}
                                             for r, c, v in rows), key=lambda x: -Decimal(x["cost"]))}
    if can("menu.read"):
        menus = db.query(DailyMenu).filter(DailyMenu.campus_id == campus_id, DailyMenu.menu_date == today).all()
        order = {m: n for n, m in enumerate(SESSIONS)}
        out["menu_today"] = [{"meal": m.meal_type, "items": list(m.items or [])}
                             for m in sorted(menus, key=lambda m: order.get(m.meal_type, 9))]
    if can("meal.read"):
        per = dict(db.query(DailyMealRecord.meal_type, func.sum(DailyMealRecord.headcount)).filter(
            DailyMealRecord.campus_id == campus_id, DailyMealRecord.meal_date == today).group_by(DailyMealRecord.meal_type))
        out["headcount_today"] = [{"meal": s, "label": SESSION_LABELS[s], "headcount": int(per.get(s) or 0)}
                                  for s in SESSIONS]
    if can("alert.read") or manager:
        sev = dict(db.query(Alert.severity, func.count(Alert.id)).filter(
            Alert.campus_id == campus_id, Alert.status.in_(["OPEN", "ACKNOWLEDGED"])).group_by(Alert.severity))
        out["alerts"] = {"open": int(sum(sev.values())), "by_severity": {k: int(v) for k, v in sev.items()},
                         "detected_issues": len([i for i in issues if i["type"] not in ("AWAITING_DELIVERY",)])}
    if manager:
        since = today - timedelta(days=29)
        res = dict(db.query(HygieneInspection.result, func.count(HygieneInspection.id)).filter(
            HygieneInspection.campus_id == campus_id, HygieneInspection.inspection_date >= since)
            .group_by(HygieneInspection.result))
        last = db.query(func.max(HygieneInspection.inspection_date)).filter(
            HygieneInspection.campus_id == campus_id).scalar()
        out["hygiene"] = {"passed": int(res.get("PASS", 0)), "failed": int(res.get("FAIL", 0)),
                          "total": int(sum(res.values())), "last_inspection": last.isoformat() if last else None}
    return out


# ------------------------------------------------------------
# dashboard analytics (owner request 7 Dec 2026, second pass)
# ------------------------------------------------------------

MEAL_KEYS = ("BREAKFAST", "LUNCH", "SNACK", "DINNER", "OTHER")
MEAL_NAMES = {"BREAKFAST": "Breakfast", "LUNCH": "Lunch", "SNACK": "Evening snack", "DINNER": "Dinner", "OTHER": "Other"}


def _change(current, previous) -> dict | None:
    """Current against the same number of days before, or None when the
    previous period has nothing to compare with (never made up)."""
    from app.services.dashboard_kpis import change

    return change(current, previous)


def analytics(db: Session, user: User, start: date, end: date, today: date, granularity: str, keys: list[str], can,
              manager: bool) -> dict:
    """The series the dashboard charts need beyond build()'s: waste, meal-wise
    consumption, people by type, menu coverage and bill status. Each block
    only with the permission that already guards its data; all from the
    campus's own records."""
    from app.models.daily_menus import DailyMenu
    from app.models.master_data import Category
    from app.models.meals import MealRecord
    from app.models.stock import KitchenIssue
    from app.models.waste import WasteItem, WasteRecord
    from app.services import dashboard_kpis as dk
    from app.services import purchase_analytics as pa
    from app.services.dashboard_kpis import previous_period

    campus_id = user.campus_id
    before_start, before_end = previous_period(start, end)
    out: dict = {"previous_period": {"date_from": before_start.isoformat(), "date_to": before_end.isoformat()}}

    if can("waste_tracking.read"):
        def waste_rows(a: date, b: date):
            return (db.query(WasteRecord.waste_date, WasteItem.item_id, WasteItem.estimated_cost)
                    .join(WasteRecord, WasteRecord.id == WasteItem.waste_record_id)
                    .filter(WasteItem.campus_id == campus_id, WasteRecord.waste_date >= a, WasteRecord.waste_date <= b)
                    .all())
        rows = waste_rows(start, end)
        before = waste_rows(before_start, before_end)
        categories = dict(db.query(Item.id, Category.name).join(Category, Category.id == Item.category_id)
                          .filter(Item.campus_id == campus_id))
        per = defaultdict(lambda: [0, ZERO])
        by_category = defaultdict(lambda: [0, ZERO])
        for day, item_id, cost in rows:
            value = Decimal(str(cost or 0))
            per[key_of(granularity, day)][0] += 1
            per[key_of(granularity, day)][1] += value
            name = categories.get(item_id) or ("Prepared food" if item_id is None else "Uncategorised")
            by_category[name][0] += 1
            by_category[name][1] += value
        cost_now = sum((Decimal(str(c or 0)) for _d, _i, c in rows), ZERO)
        cost_before = sum((Decimal(str(c or 0)) for _d, _i, c in before), ZERO)
        out["waste"] = {
            "points": [{"period": k, "entries": per[k][0], "cost": money(per[k][1])} for k in keys],
            "by_category": [{"category": n, "entries": v[0], "cost": money(v[1])}
                            for n, v in sorted(by_category.items(), key=lambda x: -x[1][1])],
            "entries": len(rows), "cost": money(cost_now),
            "cost_change": _change(cost_now, cost_before), "entries_change": _change(len(rows), len(before))}

    if can("consumption.read"):
        def issues(a: date, b: date):
            return (db.query(KitchenIssue.issue_date, KitchenIssue.consumption_type)
                    .filter(KitchenIssue.campus_id == campus_id, KitchenIssue.status == "CONFIRMED",
                            KitchenIssue.issue_date >= a, KitchenIssue.issue_date <= b).all())
        rows = issues(start, end)
        before = issues(before_start, before_end)
        per = defaultdict(int)
        by_meal = defaultdict(int)
        for day, meal in rows:
            per[key_of(granularity, day)] += 1
            by_meal[meal if meal in MEAL_KEYS else "OTHER"] += 1
        out["consumption"] = {
            "points": [{"period": k, "records": per[k]} for k in keys],
            "by_meal": [{"meal": m, "label": MEAL_NAMES[m], "records": by_meal[m]} for m in MEAL_KEYS],
            "records": len(rows), "records_change": _change(len(rows), len(before))}

    if can("meal.read"):
        def daily_total(a: date, b: date) -> int:
            return int(db.query(func.coalesce(func.sum(DailyMealRecord.headcount), 0)).filter(
                DailyMealRecord.campus_id == campus_id, DailyMealRecord.meal_date >= a,
                DailyMealRecord.meal_date <= b).scalar() or 0)
        records = (db.query(MealRecord).filter(MealRecord.campus_id == campus_id, MealRecord.status != "CANCELLED",
                                               MealRecord.meal_date >= start, MealRecord.meal_date <= end).all())
        planned = {"students": 0, "staff": 0, "guests": 0}
        actual = {"students": 0, "staff": 0, "guests": 0}
        with_actual = 0
        for r in records:
            for k in planned:
                planned[k] += getattr(r, f"expected_{k}") or 0
            if any(getattr(r, f"actual_{k}") is not None for k in actual):
                with_actual += 1
                for k in actual:
                    actual[k] += getattr(r, f"actual_{k}") or 0
        now = daily_total(start, end)
        out["headcount"] = {"total": now, "total_change": _change(now, daily_total(before_start, before_end)),
                            "people": {"meal_records": len(records), "with_actual": with_actual,
                                       "planned": planned, "actual": actual if with_actual else None}}

    if can("menu.read"):
        menus = db.query(DailyMenu.menu_date, DailyMenu.meal_type, DailyMenu.items).filter(
            DailyMenu.campus_id == campus_id, DailyMenu.menu_date >= start, DailyMenu.menu_date <= end).all()
        days = (end - start).days + 1
        covered = defaultdict(set)
        dishes = defaultdict(int)
        for day, meal, items in menus:
            covered[meal].add(day)
            for dish in items or []:
                if isinstance(dish, str) and dish.strip():
                    dishes[dish.strip()] += 1
        out["menu"] = {"days": days,
                       "coverage": [{"meal": m, "label": MEAL_NAMES[m], "days": len(covered[m])} for m in SESSIONS],
                       "top_dishes": [{"dish": d, "times": n} for d, n in
                                      sorted(dishes.items(), key=lambda x: (-x[1], x[0].lower()))[:8]]}

    if can("purchase_bill.read"):
        paid = (db.query(SupplierPayment.purchase_id.label("pid"), func.sum(SupplierPayment.amount).label("paid"))
                .filter(SupplierPayment.campus_id == campus_id).group_by(SupplierPayment.purchase_id).subquery())
        counts = {"paid": 0, "partly_paid": 0, "unpaid": 0}
        for total, done in (db.query(Purchase.grand_total, func.coalesce(paid.c.paid, 0))
                            .outerjoin(paid, paid.c.pid == Purchase.id)
                            .filter(Purchase.campus_id == campus_id, Purchase.purchase_date >= start,
                                    Purchase.purchase_date <= end)):
            total, done = Decimal(str(total or 0)), Decimal(str(done or 0))
            counts["paid" if done >= total else "partly_paid" if done > 0 else "unpaid"] += 1
        out["bill_status"] = counts
        now, before = pa.bill_totals(db, campus_id, start, end), pa.bill_totals(db, campus_id, before_start, before_end)
        out["purchase_change"] = _change(now["grand_total"], before["grand_total"])

    if can("inventory.read"):
        out["stock_by_category"] = dk.stock_by_category(db, campus_id)

    if can("task.read"):
        # Managers see the campus's tasks; anyone else only their own.
        out["tasks"] = dk.task_analytics(db, campus_id, start, end, today, user.id, only_own=not manager)
    return out


# ------------------------------------------------------------
# analysis pages
# ------------------------------------------------------------

ANALYSIS_TOPICS = {"headcount": "meal.read", "inventory": "inventory.read", "purchases": "purchase_bill.read",
                   "outsourced": "outsourced_food.read", "consumption": "consumption.read"}


def analysis(db: Session, user: User, topic: str, start: date, end: date, today: date) -> dict:
    campus_id = user.campus_id
    granularity, bucket_list = buckets(start, end)
    keys = [k for k, _a, _b in bucket_list]
    period = {"date_from": start.isoformat(), "date_to": end.isoformat(), "granularity": granularity}
    if topic == "headcount":
        data = headcount_series(db, campus_id, start, end, granularity, keys)
        days = max(1, (end - start).days + 1)
        data["average_per_day"] = round(data["total"] / days, 1)
    elif topic == "inventory":
        costs = cost_price.unit_costs(db, campus_id, today)
        data = stock_series(db, campus_id, start, end, granularity, bucket_list, costs)
        issues = operations.current_issues(db, campus_id, today, kinds=("LOW_STOCK", "EXPIRING", "EXPIRED"))
        data["issues"] = [{k: i[k] for k in ("type_label", "severity", "title", "message", "link")} for i in issues[:20]]
    elif topic == "purchases":
        data = purchase_series(db, campus_id, start, end, granularity, keys)
    elif topic == "outsourced":
        data = outsourced_series(db, campus_id, start, end, granularity, keys)
    else:
        costs = cost_price.unit_costs(db, campus_id, today)
        names = dict(db.query(Item.id, Item.name).filter(Item.campus_id == campus_id))
        data = consumption_series(db, campus_id, start, end, granularity, keys, costs, names)
    return {"topic": topic, "period": period, **data}
