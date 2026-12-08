"""Kitchen Copilot answers (4 Dec 2026).

Turns a planned tool call into the reply: the tool runs with the user's own
permissions and campus (app/agent/tools.call), and the text, tables and links
here are built only from its structured result. Nothing is invented: missing
data is said to be missing. Requests that would change data only become DRAFT
approval requests (app/agent/requests.py, app/agent/executor.py).
"""

from __future__ import annotations

from decimal import Decimal

from app.agent import tools as T
from app.agent.ops_tools import OPS_ARGS
from app.agent.planner import REQUEST_ARGS, Plan
from app.agent.requests import ORDER_ACTION, RECEIPT_ACTION, order_payload, prepare_purchase_request, prepare_stock_receipt
from app.api.dependencies import user_has_permission

ASK = {"item": "Which item?", "quantity": "How much (with the unit, e.g. 400 kg)?", "supplier": "Which supplier?",
       "unit_price": "What is the unit price (e.g. ₹48 per kg)?"}


def rupees(value) -> str:
    n = Decimal(str(value or 0))
    whole, _, frac = f"{abs(n):.2f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join(([head] if head else []) + groups + [tail])
    return f"{'−' if n < 0 else ''}₹{whole}.{frac}"


def table(reply, title: str, columns: list[str], rows: list[list], note: str | None = None) -> None:
    reply.blocks.append({"type": "table", "title": title, "columns": columns, "rows": rows, "note": note})


def link(reply, label: str, href: str) -> None:
    if {"label": label, "href": href} not in reply.links:
        reply.links.append({"label": label, "href": href})


def run(trace: T.Trace, reply, plan: Plan) -> None:
    """Answers one planned tool call (ToolDenied is handled by the caller)."""
    reply.intent.workflow = "ops"
    if plan.tool in REQUEST_ARGS:
        return request(trace, reply, plan)
    model = OPS_ARGS[plan.tool]
    result = T.call(trace, plan.tool, args=model(**plan.args))
    reply.plan = [f"Check {T.REGISTRY[plan.tool].description[0].lower()}{T.REGISTRY[plan.tool].description[1:].split('.')[0]}"]
    RENDER[plan.tool](reply, result)


# ============================================================
# READ ANSWERS
# ============================================================

def r_inventory(reply, d):
    if d["searched"] and not d["items"]:
        reply.say(f"I could not find an active item called “{d['searched']}” on this campus.")
        return
    rows = [[i["item"], f"{i['on_hand']} {i['unit']}", f"{i['minimum']} {i['unit']}", i["status"]]
            + ([rupees(i["value"]) if i["value"] is not None else "—"] if d["valued"] else []) for i in d["items"][:40]]
    if d["searched"] and len(d["items"]) == 1:
        i = d["items"][0]
        reply.say(f"{i['item']}: {i['on_hand']} {i['unit']} on hand (minimum {i['minimum']} {i['unit']}) — {i['status'].lower()}."
                  + (f" Value at average purchase cost: {rupees(i['value'])}." if d["valued"] and i["value"] else ""))
    else:
        reply.say(f"Stock of {len(d['items'])} item(s){' matching ' + repr(d['searched']) if d['searched'] else ''}.")
    table(reply, "Current stock (from the stock ledger)", ["Item", "On hand", "Minimum", "Status"] + (["Value"] if d["valued"] else []),
          rows, d["reserved_note"])
    link(reply, "Items", "/dashboard/items")


def r_low(reply, d):
    if not d["items"]:
        reply.say("No item is below its minimum level right now.")
        return
    names = ", ".join(f"{i['item']} ({i['on_hand']} {i['unit']} left)".replace("  ", " ") for i in d["items"][:3])
    more = len(d["items"]) - 3
    reply.say(f"{plural(len(d['items']), 'item is', 'items are')} below the minimum level: {names}"
              f"{f' and {more} more' if more > 0 else ''}.")
    table(reply, "Below minimum", ["Item", "On hand", "Minimum", "Short by", "Status"],
          [[i["item"], f"{i['on_hand']} {i['unit']}", f"{i['minimum']} {i['unit']}", f"{i['shortfall']} {i['unit']}", i["status"]]
           for i in d["items"][:40]])
    link(reply, "Low-stock alerts", "/dashboard/operational-alerts?type=LOW_STOCK")


def r_movements(reply, d):
    if not d["found"]:
        reply.say(f"I could not find an item called “{d['searched']}”.")
        return
    moves = d.get("movements", [])
    reply.say(f"{len(moves)} stock movement(s) of {d['item']} in {d['period']}." if moves else
              f"No stock movements of {d['item']} in {d['period']}.")
    if moves:
        table(reply, f"{d['item']}: stock movements", ["When", "Type", "Quantity", "Balance"],
              [[m.get("effective_at", "")[:10], m.get("movement_type_label") or m.get("movement_type"),
                m.get("signed_quantity") or m.get("quantity"), m.get("running_balance") or m.get("balance_after", "—")]
               for m in moves[-25:]])
    link(reply, "Stock movements", "/dashboard/ledger")


def r_suppliers(reply, d):
    if not d["suppliers"]:
        reply.say("No supplier matches that name on this campus.")
        return
    reply.say(f"{len(d['suppliers'])} supplier(s).")
    cols = ["Supplier", "Phone", "Active"] + (["Last purchase"] if d["with_purchase_dates"] else [])
    table(reply, "Suppliers", cols, [[s["name"], s["phone"] or "—", "Yes" if s["is_active"] else "No"]
                                     + ([s["last_purchase"] or "Never"] if d["with_purchase_dates"] else []) for s in d["suppliers"][:40]])
    link(reply, "Suppliers", "/dashboard/supplier-directory")


def r_prices(reply, d):
    if not d["found"]:
        reply.say(f"I could not find an item called “{d['searched']}” on this campus.")
        return
    if not d["prices"]:
        reply.say(f"No supplier bill records a price for {d['item']} in its unit ({d['unit']}) yet.")
        return
    reply.say(f"Recorded purchase prices of {d['item']}, per {d['unit']}, newest first.")
    table(reply, f"{d['item']}: purchase prices", ["Date", "Supplier", f"Price per {d['unit']}", "Quantity", "Invoice"],
          [[p["date"], p["supplier"], rupees(p["price_per_unit"]), f"{p['quantity']} {d['unit']}", p["invoice"] or "—"] for p in d["prices"]])
    link(reply, "Price analysis", "/dashboard/price-analysis")


def r_compare(reply, d):
    if not d["found"]:
        reply.say(f"I could not find an item called “{d['searched']}” on this campus, so there is nothing to compare.")
        return
    if not d["suppliers"]:
        reply.say(f"No supplier bill records a price for {d['item']} yet, so I cannot compare suppliers.")
        return
    rec = d["recommended"]
    if rec:
        reply.say(f"Recommendation: {rec['supplier']} has the lowest recent recorded price for {d['item']}: "
                  f"{rupees(rec['latest_price'])} per {d['unit']} (last bought {rec['last_purchase']}). This is a recommendation "
                  "from recorded bills only; nothing has been ordered.")
    else:
        reply.say(f"Every recorded price for {d['item']} is older than {d['stale_after_days']} days, so none is a reliable "
                  "current comparison. Ask the suppliers for current prices.")
    table(reply, f"{d['item']}: suppliers by latest price per {d['unit']}",
          ["Supplier", f"Latest per {d['unit']}", "Last purchase", "Lowest", "Highest", "Purchases", "Note"],
          [[s["supplier"], rupees(s["latest_price"]), s["last_purchase"], rupees(s["lowest"]), rupees(s["highest"]),
            s["purchases"], f"Stale ({s['days_old']} days)" if s["stale"] else "Recorded purchase"] for s in d["suppliers"]],
          f"Prices are normalised to {d['unit']}. {d['excluded']} {d['unconvertible']}")
    if d["other_matches"]:
        reply.say("Other items with a similar name: " + ", ".join(d["other_matches"]) + ".")
    link(reply, "Price analysis", "/dashboard/price-analysis")


def r_purchase_summary(reply, d):
    if not d["bills"]:
        reply.say(f"No supplier bills are recorded for {d['period']}.")
        return
    reply.say(f"Purchases in {d['period']}: {rupees(d['total'])} on {d['bills']} bill(s).")
    table(reply, "Spending by supplier", ["Supplier", "Amount"], [[s["supplier"], rupees(s["amount"])] for s in d["by_supplier"]])
    link(reply, "Purchase analysis", "/dashboard/analysis/purchases")


def r_purchase_history(reply, d):
    if not d["found"]:
        reply.say(f"I could not find “{d['searched']}” on this campus.")
        return
    if not d["lines"]:
        reply.say(f"No purchases match in {d['period']}.")
        return
    reply.say(f"{d['count']} bill line(s) in {d['period']}, {rupees(d['total'])} in all.")
    table(reply, "Purchase history", ["Date", "Supplier", "Item", "Quantity", "Rate", "Total", "Invoice"],
          [[l["date"], l["supplier"], l["item"], f"{l['quantity']} {l['unit']}", rupees(l["rate"]), rupees(l["total"]), l["invoice"]]
           for l in d["lines"]])
    link(reply, "Purchases", "/dashboard/purchases")


def r_suggest(reply, d):
    if not d["items"]:
        reply.say("Nothing is below its minimum level, so nothing needs buying to restore minimums.")
        return
    reply.say(f"{len(d['items'])} item(s) are below their minimum. Suggested quantities restore each minimum. {d['note']} "
              "These are suggestions only; nothing has been ordered.")
    cols = ["Item", "Buy", "Last supplier", "Last price", "Estimated cost"] if d["with_prices"] else ["Item", "Buy"]
    table(reply, "Suggested purchases", cols,
          [[i["item"], f"{i['shortfall']} {i['unit']}"] + ([i["supplier"] or "No purchase recorded",
                                                            rupees(i["last_price"]) if i["last_price"] else "—",
                                                            rupees(i["estimated_cost"]) if i["estimated_cost"] else "—"] if d["with_prices"] else [])
           for i in d["items"][:40]])
    link(reply, "Low-stock alerts", "/dashboard/operational-alerts?type=LOW_STOCK")


def r_approvals(reply, d):
    if not d["requests"] and not d["other"]:
        reply.say("Nothing is waiting for a decision.")
        return
    if d["requests"]:
        reply.say(f"{len(d['requests'])} Kitchen Copilot request(s) are waiting for a decision.")
        table(reply, "Approval requests", ["#", "Request", "Yours", "You can decide"],
              [[r["id"], r["title"], "Yes" if r["yours"] else "No", "Yes" if r["can_decide"] else "No"] for r in d["requests"]])
    for o in d["other"]:
        reply.say(f"Also waiting: {o['title']}.")
    link(reply, "Approvals", "/dashboard/approvals")


def plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def r_expiry(reply, d):
    if not d["items"]:
        reply.say("No stock has expired or expires in the next 7 days.")
        return
    expired = [i for i in d["items"] if i["expired"]]
    soon = [i for i in d["items"] if not i["expired"]]
    parts = []
    if expired:
        parts.append(f"{plural(len(expired), 'batch has', 'batches have')} expired")
    if soon:
        parts.append(f"{plural(len(soon), 'batch expires', 'batches expire')} within 7 days")
    reply.say(" and ".join(parts) + ".")
    table(reply, "Expired and expiring stock", ["Item", "Expiry date", "When", "Quantity left"],
          [[i["item"], i["expiry_date"], "Expired" if i["expired"] else "Today" if i["days_left"] == 0 else
            f"In {plural(i['days_left'], 'day', 'days')}", f"{i['quantity']} {i['unit']}".strip() if i["quantity"] else "—"]
           for i in d["items"][:40]])
    link(reply, "Expiry alerts", "/dashboard/operational-alerts?type=EXPIRING")


def r_tasks(reply, d):
    c = d["counts"]
    active = c["pending"] + c["in_progress"]
    if d["scope"] == "yours" and active == 0:
        reply.say("You have no pending tasks right now." + (f" {c['completed']} completed." if c["completed"] else ""))
        link(reply, "Tasks", "/dashboard/tasks")
        return
    reply.say(f"{'Campus' if d['scope'] == 'campus' else 'Your'} tasks: {c['pending']} pending, {c['in_progress']} in progress, "
              f"{c['completed']} completed; {c['overdue']} overdue.")
    if d["scope"] == "yours" and d["open"]:
        table(reply, "Your open tasks", ["Task", "Status", "Type"],
              [[t["title"], "In progress" if t["status"] == "IN_PROGRESS" else "Pending",
                "System" if t["source"] == "SYSTEM" else "Assigned"] for t in d["open"]])
    if d["overdue"]:
        table(reply, "Overdue tasks", ["Task", "Assigned to", "Due", "Days overdue", "Type"],
              [[t["title"], t["assigned_to"], t["due_date"], t["days"], "System" if t["source"] == "SYSTEM" else "Assigned"] for t in d["overdue"]])
    link(reply, "Tasks", "/dashboard/tasks")


def r_alerts(reply, d):
    if not d["total"]:
        reply.say("No operational alerts right now.")
        return
    reply.say(f"{d['total']} operational alert(s): " + ", ".join(f"{n} {k.lower()}" for k, n in d["counts"].items()) + ".")
    table(reply, "Operational alerts", ["Severity", "Type", "Alert"], [[a["severity"].title(), a["type_label"], a["title"]] for a in d["items"]])
    link(reply, "Operational alerts", "/dashboard/operational-alerts")


def r_dashboard(reply, d):
    k = d["kpis"]
    labels = {"total_items": "Inventory items", "stock_value": "Stock value", "low_stock_items": "Low-stock items",
              "expiring_items": "Expiring items", "pending_purchases": "Pending purchases", "overdue_deliveries": "Overdue deliveries",
              "today_headcount": "Today's headcount", "pending_tasks": "Pending tasks"}
    rows = [[labels[key], rupees(v) if key == "stock_value" else v] for key, v in k.items() if key in labels]
    reply.say(f"Key figures for {d['period']}.")
    table(reply, "Dashboard", ["Figure", "Value"], rows)
    link(reply, "Dashboard", "/dashboard")


def r_headcount(reply, d):
    if not d["recorded"]:
        reply.say(f"No meal records{' for ' + d['session'] if d['session'] else ''} for {d['period']}, so the headcount is not available.")
        return
    reply.say(f"{d['total']} people served{' at ' + d['session'] if d['session'] else ''} ({d['period']}).")
    table(reply, "Headcount by meal session", ["Session", "People served", "Records"], [[s["session"], s["headcount"], s["records"]] for s in d["sessions"]])
    link(reply, "Meal records", "/dashboard/daily-meals")


def r_menu(reply, d):
    if not d["menus"]:
        reply.say("No menu is saved for that day." if d["date_from"] == d["date_to"] else "No menus are saved for that week.")
        return
    reply.say(f"Menu from {d['date_from']}" + (f" to {d['date_to']}." if d["date_to"] != d["date_from"] else "."))
    table(reply, "Menu", ["Date", "Session", "Items"], [[x["date"], x["session"], ", ".join(x["items"])] for x in d["menus"]])
    link(reply, "Daily Menu", "/dashboard/daily-menu")


def r_meal_records(reply, d):
    if not d["records"]:
        reply.say(f"No meal records for {d['period']}.")
        return
    table(reply, f"Meal records ({d['period']})", ["Date", "Session", "Menu item", "Headcount"],
          [[r["date"], r["session"], r["item"], r["headcount"]] for r in d["records"]])
    reply.say(f"{len(d['records'])} meal record(s).")
    link(reply, "Meal records", "/dashboard/daily-meals")


def r_outsourced(reply, d):
    if Decimal(d["total"]) == 0:
        reply.say(f"No outsourced food was ordered in {d['period']}.")
        return
    reply.say(f"Outsourced food ordered in {d['period']}: {rupees(d['total'])}.")
    table(reply, "By meal session", ["Session", "Amount"], [[s["session"], rupees(s["amount"])] for s in d["by_session"]])
    table(reply, "By supplier", ["Supplier", "Amount"], [[s["supplier"], rupees(s["amount"])] for s in d["by_supplier"]])
    link(reply, "Outsourced food analysis", "/dashboard/analysis/outsourced")


def r_consumption(reply, d):
    if Decimal(d["total"]) == 0:
        reply.say(f"No consumption is recorded for {d['period']}.")
        return
    trend = f" The trend is {d['trend']}." if d["trend"] else " There are too few days to call a trend."
    reply.say(f"Stock issued to the kitchen in {d['period']}: {rupees(d['total'])} at average purchase cost.{trend}")
    table(reply, "Items used most", ["Item", "Value"], [[i["item"], rupees(i["value"])] for i in d["top_items"]])
    link(reply, "Consumption analysis", "/dashboard/analysis/consumption")


def r_report(reply, d):
    if not d["found"]:
        reply.say(f"There is no report called “{d['searched']}”. Available: {', '.join(d['available'])}.")
        return
    if not d.get("allowed"):
        reply.say(f"You do not have access to the {d['title']} report.")
        return
    reply.say(f"{d['title']} for {d['period']}: {d['rows']} row(s).")
    if d["totals"]:
        table(reply, d["title"], ["Total", "Value"], [[t["label"], rupees(t["value"]) if t.get("kind") == "money" else t["value"]] for t in d["totals"]])
    link(reply, "Open the report", "/dashboard/reports")


RENDER = {
    "get_inventory_status": r_inventory, "get_low_stock_items": r_low, "get_stock_movements": r_movements,
    "search_suppliers": r_suppliers, "get_supplier_item_prices": r_prices, "compare_suppliers": r_compare,
    "get_purchase_summary": r_purchase_summary, "get_purchase_history": r_purchase_history, "suggest_purchases": r_suggest,
    "get_pending_approvals": r_approvals, "get_expiry_alerts": r_expiry, "get_task_summary": r_tasks, "get_operational_alerts": r_alerts,
    "get_dashboard_summary": r_dashboard, "get_meal_headcount": r_headcount, "get_daily_menu": r_menu,
    "get_meal_records": r_meal_records, "get_outsourced_food": r_outsourced, "get_consumption_summary": r_consumption,
    "generate_report": r_report,
}


# ============================================================
# APPROVAL REQUESTS (DRAFT only)
# ============================================================

STATE_TEXT = {"DRAFT": "Prepared (not submitted yet)", "PENDING": "Already submitted and waiting for approval",
              "APPROVED": "Approved", "EXECUTED": "Approved and recorded", "REJECTED": "Rejected",
              "FAILED": "Failed (nothing recorded)", "CANCELLED": "Cancelled", "EXPIRED": "Expired"}


def state_of(proposal) -> str:
    """The real state of the request, so the answer never claims more."""
    return STATE_TEXT.get(getattr(proposal, "status", None), "Prepared (not submitted yet)")


def request(trace: T.Trace, reply, plan: Plan) -> None:
    from app.agent.engine import propose

    db, user = trace.db, trace.user
    receipt = plan.tool == "create_stock_receipt_request"
    if receipt:
        if not (user_has_permission(db, user, "purchase_bill.create") or user_has_permission(db, user, "goods_receipt.create")):
            raise T.ToolDenied(plan.tool)
        prepared = prepare_stock_receipt(db, user, REQUEST_ARGS[plan.tool](**plan.args))
    else:
        if not user_has_permission(db, user, "purchase_order.create"):
            raise T.ToolDenied(plan.tool)
        prepared = prepare_purchase_request(db, user, REQUEST_ARGS[plan.tool](**plan.args))
    trace.record("tool", plan.tool, plan.args, {k: v for k, v in prepared.items() if k != "summary"} | (
        {"complete": True} if "summary" in prepared else {}))
    if prepared["problems"]:
        reply.status = "error"
        for problem in prepared["problems"]:
            reply.say(problem)
        reply.say("Nothing was requested or changed.")
        return
    if prepared["missing"]:
        reply.status = "needs_info"
        first = prepared["missing"][0]
        known = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in plan.args.items())
        reply.say((f"To prepare this request I have {known}. " if known else "") + ASK[first])
        reply.choices = [{"label": c, "text": c} for c in prepared["choices"].get(first, [])][:6]
        # Remember the request so the next message fills the gap.
        reply.intent.tool, reply.intent.args = plan.tool, plan.args
        return
    s = prepared["summary"]
    reply.exact_steps = True
    reply.plan = [f"Identified the item: {s['item_name']}", f"Checked the supplier ({s['supplier_name']}) and the quantity "
                  f"({s['quantity']} {s['unit']})", f"Read the current stock: {s['current_stock']} {s['unit']}"]
    if receipt:
        reply.plan.append(f"Calculated the total: {rupees(s['total'])} at {rupees(s['unit_rate'])} per {s['unit']}")
    reply.plan.append("Prepared the request as a draft for approval (not submitted, nothing recorded)")
    if receipt:
        payload = {**s}
        title = f"Receive {s['quantity']} {s['unit']} of {s['item_name']} from {s['supplier_name']}"
        rationale = ("Stock receipt requested through Kitchen Copilot. On approval, the supplier bill and an accepted goods "
                     "receipt are recorded and the stock rises by the quantity received.")
        proposal = propose(trace, reply, "stock_receipt", RECEIPT_ACTION, title, rationale, payload, "purchase_bill.create",
                           status="DRAFT")
        reply.say(f"{state_of(proposal)}: a stock receipt request for {s['requested_quantity']} {s['requested_unit']} of "
                  f"{s['item_name']} from {s['supplier_name']} at {rupees(s['unit_rate'])} per {s['unit']}, "
                  f"{rupees(s['total'])} in all. Stock would go from {s['current_stock']} to {s['expected_stock']} {s['unit']}.")
        table(reply, "Confirm the request", ["Detail", "Value"], [
            ["Item", s["item_name"]], ["Current stock", f"{s['current_stock']} {s['unit']}"],
            ["Requested quantity", f"{s['requested_quantity']} {s['requested_unit']}" + (
                f" ({s['quantity']} {s['unit']})" if s["requested_unit"] != s["unit"] else "")],
            ["Supplier", s["supplier_name"]], ["Unit price", f"{rupees(s['unit_rate'])} per {s['unit']}"],
            ["Total cost", rupees(s["total"])], ["Purchase reference", s["reference"] or "None (an internal reference is used)"],
            ["Expected new stock", f"{s['expected_stock']} {s['unit']}"]])
    else:
        payload = order_payload(s)
        title = f"Purchase order request: {s['quantity']} {s['unit']} of {s['item_name']} from {s['supplier_name']}"
        rationale = "Purchase request through Kitchen Copilot. On approval, a DRAFT purchase order is created; placing it stays a separate step."
        proposal = propose(trace, reply, "purchase_request", ORDER_ACTION, title, rationale, payload, "purchase_order.create",
                           status="DRAFT")
        reply.say(f"{state_of(proposal)}: a purchase order request for {s['quantity']} {s['unit']} of {s['item_name']} from "
                  f"{s['supplier_name']}. Current stock is {s['current_stock']} {s['unit']}.")
    if proposal is not None and proposal.status != "DRAFT":
        reply.plan[-1] = f"Found the same request already in progress ({state_of(proposal).lower()}); did not prepare it again"
    if proposal is not None and proposal.status == "DRAFT":
        reply.say("Nothing has changed yet. Check the details and press “Submit for approval”; nothing is recorded until "
                  "a person with the right to record it (you included, if you have it) approves it.")
    link(reply, "Approvals", "/dashboard/approvals")
