"""Cost Tracking and Price Analysis (navigation redesign).

All figures are computed from the database at request time:

- Unit cost of an item = weighted average purchase price per standard unit
  over every supplier bill line up to the end of the period
  (sum of line totals / sum of quantities in the item's unit). Lines whose
  unit cannot be converted to the item's unit are left out of the average.
- Food used = confirmed consumption (kitchen issues) in the period, minus
  confirmed unused returns, valued at that unit cost. Items never purchased
  have no cost and are counted as "not costed".
- Food wasted = the estimated cost recorded on each waste entry.
- Purchases = supplier bill grand totals by bill date; purchase expenses =
  the bills' extra charges.
- Current stock value = today's ledger balance x unit cost.
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session, undefer

from app.api.routes.stock import balances_subquery
from app.models.master_data import Category, Item, MealSession, Supplier, Unit
from app.models.purchases import Purchase
from app.models.stock import KitchenIssue, KitchenIssueItem, KitchenReturn, KitchenReturnItem
from app.models.waste import WasteItem, WasteRecord
from app.services.purchase_analytics import purchase_lines

ZERO = Decimal(0)
EARLIEST = date(2000, 1, 1)


def m(value) -> str:
    return f"{Decimal(value).quantize(Decimal('0.01'))}"


def q(value) -> str:
    text = f"{Decimal(value).quantize(Decimal('0.001')).normalize():f}"
    return text


def unit_costs(db: Session, campus_id: int, until: date) -> dict[int, Decimal]:
    totals: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    for line in purchase_lines(db, campus_id, EARLIEST, until):
        if line["standard_quantity"]:
            totals[line["item_id"]][0] += line["line_total"]
            totals[line["item_id"]][1] += line["standard_quantity"]
    return {i: (v / qn) for i, (v, qn) in totals.items() if qn > 0}


def lookups(db: Session, campus_id: int) -> dict:
    items = {i.id: i for i in db.query(Item).options(undefer(Item.emoji)).filter(Item.campus_id == campus_id)}
    return {
        "items": items,
        "categories": dict(db.query(Category.id, Category.name).filter(Category.campus_id == campus_id)),
        "units": dict(db.query(Unit.id, Unit.symbol).filter(Unit.campus_id == campus_id)),
        "sessions": dict(db.query(MealSession.id, MealSession.name).filter(MealSession.campus_id == campus_id)),
        "suppliers": dict(db.query(Supplier.id, Supplier.name).filter(Supplier.campus_id == campus_id)),
    }


def meal_of(issue: KitchenIssue, sessions: dict) -> str:
    if issue.consumption_type:
        return issue.consumption_type.title()
    name = sessions.get(issue.meal_session_id)
    return name.strip().title() if name else "Other"


def consumption_lines(db: Session, campus_id: int, date_from: date, date_to: date) -> list[dict]:
    """Confirmed issue lines in the period, less confirmed returns, in the
    item's standard unit."""
    rows = (db.query(KitchenIssueItem, KitchenIssue).options(undefer(KitchenIssue.consumption_type))
            .join(KitchenIssue, KitchenIssue.id == KitchenIssueItem.issue_id)
            .filter(KitchenIssue.campus_id == campus_id, KitchenIssue.status == "CONFIRMED",
                    KitchenIssue.issue_date >= date_from, KitchenIssue.issue_date <= date_to).all())
    returned = dict(db.query(KitchenReturnItem.issue_item_id, func.sum(KitchenReturnItem.standard_quantity))
                    .join(KitchenReturn, KitchenReturn.id == KitchenReturnItem.return_id)
                    .filter(KitchenReturn.campus_id == campus_id, KitchenReturn.status == "CONFIRMED",
                            KitchenReturnItem.issue_item_id.in_([l.id for l, _i in rows] or [0]))
                    .group_by(KitchenReturnItem.issue_item_id))
    out = []
    for line, issue in rows:
        used = Decimal(str(line.standard_quantity)) - Decimal(str(returned.get(line.id) or 0))
        if used > 0:
            out.append({"date": issue.issue_date, "issue": issue, "item_id": line.item_id, "quantity": used})
    return out


def waste_entries(db: Session, campus_id: int, date_from: date, date_to: date) -> list[dict]:
    rows = (db.query(WasteItem, WasteRecord).join(WasteRecord, WasteRecord.id == WasteItem.waste_record_id)
            .filter(WasteRecord.campus_id == campus_id, WasteRecord.waste_date >= date_from,
                    WasteRecord.waste_date <= date_to).all())
    return [{"date": r.waste_date, "food_name": w.food_name, "reason": w.waste_reason, "quantity": Decimal(str(w.quantity)),
             "unit_id": w.unit_id, "cost": Decimal(str(w.estimated_cost or 0)), "item_id": w.item_id} for w, r in rows]


def label(reason: str) -> str:
    return reason.replace("_", " ").capitalize()


def cost_tracking(db: Session, campus_id: int, date_from: date, date_to: date, today: date) -> dict:
    look = lookups(db, campus_id)
    costs = unit_costs(db, campus_id, date_to)
    used = consumption_lines(db, campus_id, date_from, date_to)
    waste = waste_entries(db, campus_id, date_from, date_to)

    days: dict[date, dict] = {}
    day = date_from
    while day <= date_to:
        days[day] = {"used": ZERO, "wasted": ZERO}
        day += timedelta(days=1)
    by_meal: dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_category: dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_item: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    not_costed: set[int] = set()
    for line in used:
        cost = costs.get(line["item_id"])
        if cost is None:
            not_costed.add(line["item_id"])
            continue
        value = line["quantity"] * cost
        days[line["date"]]["used"] += value
        by_meal[meal_of(line["issue"], look["sessions"])] += value
        item = look["items"].get(line["item_id"])
        by_category[look["categories"].get(item.category_id, "Uncategorised") if item else "Uncategorised"] += value
        by_item[line["item_id"]][0] += line["quantity"]
        by_item[line["item_id"]][1] += value
    by_reason: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for entry in waste:
        days[entry["date"]]["wasted"] += entry["cost"]
        by_reason[label(entry["reason"])] += entry["cost"]

    used_total = sum((d["used"] for d in days.values()), ZERO)
    wasted_total = sum((d["wasted"] for d in days.values()), ZERO)
    n_days = len(days)
    busiest = max(days.items(), key=lambda kv: kv[1]["used"]) if days else None
    bills = db.query(func.count(Purchase.id), func.coalesce(func.sum(Purchase.grand_total), 0),
                     func.coalesce(func.sum(Purchase.extra_charges), 0)).filter(
        Purchase.campus_id == campus_id, Purchase.purchase_date >= date_from, Purchase.purchase_date <= date_to).one()
    balances = balances_subquery(db, campus_id)
    current_costs = unit_costs(db, campus_id, today)
    stock_value = ZERO
    for item_id, balance in db.query(balances.c.item_id, balances.c.balance):
        balance = Decimal(str(balance or 0))
        if balance > 0 and item_id in current_costs:
            stock_value += balance * current_costs[item_id]

    def item_row(item_id, quantity, value):
        item = look["items"].get(item_id)
        return {"item_id": item_id, "item_name": item.name if item else f"#{item_id}", "emoji": item.emoji if item else None,
                "unit": look["units"].get(item.standard_unit_id) if item else None, "quantity": q(quantity),
                "cost": m(value), "unit_cost": m(costs[item_id]) if item_id in costs else None}

    top = sorted(by_item.items(), key=lambda kv: kv[1][1], reverse=True)[:10]
    return {
        "period": {"date_from": date_from.isoformat(), "date_to": date_to.isoformat(), "days": n_days},
        "kpis": {
            "food_used": m(used_total), "average_daily": m(used_total / n_days if n_days else 0),
            "busiest_day": ({"date": busiest[0].isoformat(), "cost": m(busiest[1]["used"])}
                            if busiest and busiest[1]["used"] > 0 else None),
            "food_wasted": m(wasted_total), "total_purchases": m(bills[1]), "bill_count": int(bills[0]),
            "purchase_expenses": m(bills[2]), "stock_value": m(stock_value),
        },
        "daily": [{"date": d.isoformat(), "used": m(v["used"]), "wasted": m(v["wasted"])} for d, v in days.items()],
        "by_meal": [{"name": k, "cost": m(v)} for k, v in sorted(by_meal.items(), key=lambda kv: kv[1], reverse=True)],
        "by_category": [{"name": k, "cost": m(v)} for k, v in sorted(by_category.items(), key=lambda kv: kv[1], reverse=True)],
        "top_items": [item_row(i, qv[0], qv[1]) for i, qv in top],
        "waste_by_reason": [{"name": k, "cost": m(v)} for k, v in sorted(by_reason.items(), key=lambda kv: kv[1], reverse=True)],
        "not_costed": sorted(look["items"][i].name for i in not_costed if i in look["items"]),
        "basis": ("Food used is valued at each item's weighted average purchase price per unit up to the end of the "
                  "period; food wasted is the estimated cost recorded on each waste entry."),
    }


def cost_day(db: Session, campus_id: int, day: date) -> dict:
    look = lookups(db, campus_id)
    costs = unit_costs(db, campus_id, day)
    used = []
    for line in consumption_lines(db, campus_id, day, day):
        item = look["items"].get(line["item_id"])
        cost = costs.get(line["item_id"])
        used.append({"item_name": item.name if item else f"#{line['item_id']}", "emoji": item.emoji if item else None,
                     "meal": meal_of(line["issue"], look["sessions"]), "quantity": q(line["quantity"]),
                     "unit": look["units"].get(item.standard_unit_id) if item else None,
                     "reference": line["issue"].reference if hasattr(line["issue"], "reference") else None,
                     "cost": m(line["quantity"] * cost) if cost is not None else None})
    wasted = [{"food_name": w["food_name"], "reason": label(w["reason"]), "quantity": q(w["quantity"]),
               "unit": look["units"].get(w["unit_id"]), "cost": m(w["cost"])} for w in waste_entries(db, campus_id, day, day)]
    return {"date": day.isoformat(), "used": used, "wasted": wasted,
            "used_total": m(sum((Decimal(u["cost"]) for u in used if u["cost"]), ZERO)),
            "wasted_total": m(sum((Decimal(w["cost"]) for w in wasted), ZERO))}


# ============================================================
# PRICE ANALYSIS
# ============================================================

def price_lines(db: Session, campus_id: int, date_from: date, date_to: date, item_id: int | None = None) -> list[dict]:
    out = []
    for line in purchase_lines(db, campus_id, date_from, date_to, item_id=item_id):
        if line["standard_quantity"] and line["standard_quantity"] > 0:
            line["price"] = line["line_total"] / line["standard_quantity"]
            out.append(line)
    return out


def price_analysis(db: Session, campus_id: int, date_from: date, date_to: date) -> dict:
    look = lookups(db, campus_id)
    lines = price_lines(db, campus_id, date_from, date_to)
    by_item: dict[int, list[dict]] = defaultdict(list)
    for line in lines:
        by_item[line["item_id"]].append(line)
    rows = []
    for item_id, ls in by_item.items():
        ls.sort(key=lambda l: (l["purchase_date"], l["purchase_item_id"]))
        spent = sum((l["line_total"] for l in ls), ZERO)
        quantity = sum((l["standard_quantity"] for l in ls), ZERO)
        average = spent / quantity
        first, last = ls[0]["price"], ls[-1]["price"]
        change = ((last - first) / first * 100) if first > 0 and len(ls) > 1 else None
        suppliers: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
        for l in ls:
            suppliers[l["supplier_id"]][0] += l["line_total"]
            suppliers[l["supplier_id"]][1] += l["standard_quantity"]
        supplier_avg = {s: v / qn for s, (v, qn) in suppliers.items() if qn > 0}
        cheapest_id = min(supplier_avg, key=supplier_avg.get)
        savings = spent - quantity * supplier_avg[cheapest_id] if len(supplier_avg) > 1 else ZERO
        item = look["items"].get(item_id)
        rows.append({
            "item_id": item_id, "item_name": item.name if item else f"#{item_id}", "emoji": item.emoji if item else None,
            "unit": look["units"].get(item.standard_unit_id) if item else None,
            "category": look["categories"].get(item.category_id) if item else None,
            "purchases": len(ls), "quantity": q(quantity), "spent": m(spent), "average_price": m(average),
            "last_price": m(last), "last_purchase_date": ls[-1]["purchase_date"].isoformat(),
            "change_percent": f"{change.quantize(Decimal('0.1'))}" if change is not None else None,
            "supplier_count": len(supplier_avg), "cheapest_supplier": look["suppliers"].get(cheapest_id),
            "cheapest_price": m(supplier_avg[cheapest_id]), "possible_savings": m(max(savings, ZERO)),
        })
    rows.sort(key=lambda r: Decimal(r["spent"]), reverse=True)
    changes = [r for r in rows if r["change_percent"] is not None]
    up = [r for r in changes if Decimal(r["change_percent"]) > 0]
    down = [r for r in changes if Decimal(r["change_percent"]) < 0]
    total_spent = sum((Decimal(r["spent"]) for r in rows), ZERO)
    total_savings = sum((Decimal(r["possible_savings"]) for r in rows), ZERO)
    return {
        "period": {"date_from": date_from.isoformat(), "date_to": date_to.isoformat()},
        "kpis": {"total_spent": m(total_spent), "items_bought": len(rows), "going_up": len(up), "going_down": len(down),
                 "possible_savings": m(total_savings)},
        "biggest_changes": sorted(changes, key=lambda r: abs(Decimal(r["change_percent"])), reverse=True)[:10],
        "savings_by_item": [r for r in sorted(rows, key=lambda r: Decimal(r["possible_savings"]), reverse=True)
                            if Decimal(r["possible_savings"]) > 0][:10],
        "items": rows,
        "basis": ("Prices are per item unit (bill line total / quantity in the item's unit). Change compares the first "
                  "and last purchase price in the period. Possible savings = what was spent minus the same quantity "
                  "at the cheapest supplier's average price in the period."),
    }


def price_item(db: Session, campus_id: int, item_id: int, date_from: date, date_to: date) -> dict:
    look = lookups(db, campus_id)
    item = look["items"].get(item_id)
    lines = price_lines(db, campus_id, date_from, date_to, item_id=item_id)
    suppliers: dict[int, dict] = {}
    for l in lines:
        s = suppliers.setdefault(l["supplier_id"], {"spent": ZERO, "quantity": ZERO, "prices": [], "last": None})
        s["spent"] += l["line_total"]
        s["quantity"] += l["standard_quantity"]
        s["prices"].append(l["price"])
        s["last"] = (l["purchase_date"], l["price"])
    compare = []
    for sid, s in suppliers.items():
        compare.append({"supplier_id": sid, "supplier_name": look["suppliers"].get(sid), "purchases": len(s["prices"]),
                        "quantity": q(s["quantity"]), "spent": m(s["spent"]), "average_price": m(s["spent"] / s["quantity"]),
                        "lowest_price": m(min(s["prices"])), "highest_price": m(max(s["prices"])),
                        "last_price": m(s["last"][1]), "last_date": s["last"][0].isoformat()})
    compare.sort(key=lambda r: Decimal(r["average_price"]))
    return {"item_id": item_id, "item_name": item.name if item else None, "emoji": item.emoji if item else None,
            "unit": look["units"].get(item.standard_unit_id) if item else None,
            "suppliers": compare,
            "history": [{"date": l["purchase_date"].isoformat(), "supplier_name": look["suppliers"].get(l["supplier_id"]),
                         "invoice_number": None if (l["invoice_number"] or "").startswith("NO-INVOICE-") else l["invoice_number"],
                         "quantity": q(l["standard_quantity"]),
                         "price": m(l["price"]), "line_total": m(l["line_total"])} for l in lines]}


# ============================================================
# EXCEL
# ============================================================

def workbook(title: str, period: dict, sheets: list[tuple[str, list[str], list[list]]]) -> bytes:
    from io import BytesIO

    import xlsxwriter

    buffer = BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True})
    bold = book.add_format({"bold": True})
    for name, columns, rows in sheets:
        sheet = book.add_worksheet(name[:31])
        sheet.write(0, 0, f"{title} — {period['date_from']} to {period['date_to']}", bold)
        for c, col in enumerate(columns):
            sheet.write(2, c, col, bold)
            sheet.set_column(c, c, max(12, len(col) + 2))
        for r, row in enumerate(rows, start=3):
            for c, value in enumerate(row):
                if isinstance(value, str):
                    try:
                        sheet.write_number(r, c, float(value)) if value and value.replace(".", "", 1).replace("-", "", 1).isdigit() else sheet.write(r, c, value)
                    except ValueError:
                        sheet.write(r, c, value)
                elif value is None:
                    sheet.write_blank(r, c, None)
                else:
                    sheet.write(r, c, value)
    book.close()
    return buffer.getvalue()


def cost_workbook(report: dict) -> bytes:
    k = report["kpis"]
    summary = [["Food used (₹)", k["food_used"]], ["Average daily cost (₹)", k["average_daily"]],
               ["Busiest day", (k["busiest_day"] or {}).get("date", "")], ["Food wasted (₹)", k["food_wasted"]],
               ["Total purchases (₹)", k["total_purchases"]], ["Purchase expenses (₹)", k["purchase_expenses"]],
               ["Current stock value (₹)", k["stock_value"]]]
    return workbook("Cost tracking", report["period"], [
        ("Summary", ["Measure", "Value"], summary),
        ("Daily", ["Date", "Food used (₹)", "Food wasted (₹)"], [[d["date"], d["used"], d["wasted"]] for d in report["daily"]]),
        ("By meal", ["Meal", "Cost (₹)"], [[r["name"], r["cost"]] for r in report["by_meal"]]),
        ("By category", ["Category", "Cost (₹)"], [[r["name"], r["cost"]] for r in report["by_category"]]),
        ("Top items", ["Item", "Quantity", "Unit", "Unit cost (₹)", "Cost (₹)"],
         [[r["item_name"], r["quantity"], r["unit"], r["unit_cost"], r["cost"]] for r in report["top_items"]]),
        ("Waste by reason", ["Reason", "Cost (₹)"], [[r["name"], r["cost"]] for r in report["waste_by_reason"]]),
    ])


def price_workbook(report: dict) -> bytes:
    return workbook("Price analysis", report["period"], [
        ("Prices", ["Item", "Category", "Unit", "Purchases", "Quantity", "Spent (₹)", "Average price (₹)",
                    "Last price (₹)", "Change %", "Suppliers", "Cheapest supplier", "Cheapest price (₹)",
                    "Possible savings (₹)"],
         [[r["item_name"], r["category"], r["unit"], r["purchases"], r["quantity"], r["spent"], r["average_price"],
           r["last_price"], r["change_percent"], r["supplier_count"], r["cheapest_supplier"], r["cheapest_price"],
           r["possible_savings"]] for r in report["items"]]),
    ])
