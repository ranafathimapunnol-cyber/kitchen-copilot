"""Kitchen Copilot agent engine (Stage 12, PROPOSAL.md §7.2).

One turn: understand the request -> make a plan (shown to the user) ->
run permission-checked tools -> explain the findings with the
application's own figures -> store any consequential action as a PENDING
proposal for human approval (app/agent/executor.py). Nothing here writes
business data.

Workflows: plan_procure, explain_spending, stock_difference, and the
read-only attention summary (what needs attention, optionally focused on
the screen the person is viewing).
"""

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from app.agent import tools as T
from app.agent.intent import Intent, understand
from app.core.clock import campus_today
from app.core.config import settings
from app.models.agent import AgentMessage, AgentProposal
from app.models.master_data import Item, MealSession, Menu
from app.models.user import User

WORKFLOW_TITLES = {
    "plan_procure": "Plan and procure",
    "explain_spending": "Explain spending",
    "stock_difference": "Investigate a stock difference",
    "attention": "What needs attention",
}
logger = logging.getLogger(__name__)
HELP = ("I can help with these jobs:\n"
        "• What needs attention — e.g. \"What needs my attention today?\" (on any screen, I focus on that screen)\n"
        "• Explain spending — e.g. \"Why did food spending go up this month compared with last month?\"\n"
        "• Investigate a stock difference — e.g. \"Today's rice count is 12 kg below the system. Find out why.\"")


class Reply:
    def __init__(self, intent: Intent):
        self.intent = intent
        self.text: list[str] = []
        self.plan: list[str] = []
        self.blocks: list[dict] = []
        self.choices: list[dict] = []
        self.links: list[dict] = []
        self.sources: list[dict] = []
        self.proposals: list[AgentProposal] = []
        self.status = "answered"
        # True when `plan` was written from what this turn actually did (a
        # prepared request); otherwise the steps are taken from the trace.
        self.exact_steps = False

    def say(self, line: str):
        self.text.append(line)

    page: str | None = None

    def payload(self) -> dict:
        return {"status": self.status, "workflow": self.intent.workflow, "intent": self.intent.as_dict(),
                "page": self.page,
                "plan": self.plan, "blocks": self.blocks, "choices": self.choices, "links": self.links,
                "sources": self.sources, "proposal_ids": [p.id for p in self.proposals],
                "reader": self.intent.reader, "notes": self.intent.notes}


def money(value) -> str:
    amount = Decimal(str(value))
    sign = "−" if amount < 0 else ""
    return f"{sign}₹{abs(amount):,.2f}"


def pct(value) -> str:
    return "not comparable" if value is None else f"{Decimal(str(value)):+.1f}%"


def day_text(value: str | date) -> str:
    d = date.fromisoformat(value) if isinstance(value, str) else value
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b %Y')}"


# How an item compares between the two periods (purchase_analytics statuses).
STATUS_TEXT = {"NEW": "not bought before", "NOT_BOUGHT_NOW": "not bought this period",
               "INCOMPATIBLE": "units not comparable"}


def ask(reply: Reply, question: str, choices: list[tuple[str, str]]):
    reply.status = "needs_info"
    reply.say(question)
    reply.choices = [{"label": label, "text": text} for label, text in choices[:12]]


def deny(reply: Reply, what: str):
    reply.status = "not_allowed"
    reply.say(f"You don't have access to {what}, so I can't do this for you. "
              "Ask your Admin if you need this permission.")


def add_procedures(trace: T.Trace, reply: Reply, topic: str):
    found = T.call(trace, "procedures", topic=topic)
    if found["matches"]:
        reply.sources = [{"source": m["source"], "title": m["title"], "excerpt": m["excerpt"]} for m in found["matches"]]
    else:
        reply.sources = []
        reply.say("Procedure guidance: unavailable from the approved sources (no approved procedure document "
                  "covers this yet).")


def same_pending(trace: T.Trace, action: str, payload: dict) -> AgentProposal | None:
    """An identical proposal on this campus still waiting for a decision (or,
    for the same person, still a draft)."""
    from app.agent.executor import expired

    wanted = json.dumps(jsonable_encoder({k: v for k, v in payload.items() if k not in ("requested_on", "current_stock",
                                                                                       "expected_stock")}), sort_keys=True)
    for p in trace.db.query(AgentProposal).filter(AgentProposal.campus_id == trace.user.campus_id,
                                                  AgentProposal.action_type == action,
                                                  AgentProposal.status.in_(["PENDING", "DRAFT"])):
        if p.status == "DRAFT" and p.created_by != trace.user.id:
            continue
        have = json.dumps(jsonable_encoder({k: v for k, v in (p.payload or {}).items()
                                            if k not in ("requested_on", "current_stock", "expected_stock")}), sort_keys=True)
        if not expired(p) and have == wanted:
            return p
    return None


def propose(trace: T.Trace, reply: Reply, workflow: str, action: str, title: str, rationale: str, payload: dict,
            permission: str, status: str = "PENDING") -> AgentProposal | None:
    # Asking again must not queue the same action twice: in this conversation
    # the waiting proposal is shown again; from another one it is named.
    existing = same_pending(trace, action, payload)
    if existing:
        trace.record("plan", "propose", {"action": action, "title": title},
                     {"existing_proposal_id": existing.id, "created": False})
        # In this conversation, or the person's own draft: show it again.
        if existing.conversation_id == trace.conversation_id or (existing.status == "DRAFT"
                                                                 and existing.created_by == trace.user.id):
            reply.proposals.append(existing)
        else:
            reply.say(f"The same proposal (\u201c{existing.title}\u201d) is already waiting for a decision under "
                      "Proposals to review, so I have not prepared it again.")
        return existing
    p = AgentProposal(campus_id=trace.user.campus_id, conversation_id=trace.conversation_id, workflow=workflow,
                      action_type=action, title=title[:300], rationale=rationale, payload=payload,
                      required_permission=permission, status=status, created_by=trace.user.id, result={})
    trace.db.add(p)
    trace.db.flush()
    trace.record("plan", "propose", {"action": action, "title": title}, {"proposal_id": p.id})
    reply.proposals.append(p)
    return p


# ============================================================
# 1. PLAN AND PROCURE
# ============================================================

def plan_procure(trace: T.Trace, reply: Reply, today: date):
    """Meal plans were removed from the application (owner request 4 Dec
    2026), so Copilot no longer drafts meal plans or plan-based orders."""
    reply.plan = ["Explain where planning moved"]
    reply.say("Meal planning was removed from Kitchen Copilot, so I can't draft meal plans. Low-stock and "
              "overdue-delivery tasks are created automatically under Tasks, and purchase orders are prepared on the "
              "Purchases screen.")
    reply.links.append({"label": "Tasks", "href": "/dashboard/tasks"})


# ============================================================
# 2. EXPLAIN SPENDING (read-only)
# ============================================================

def explain_spending(trace: T.Trace, reply: Reply, today: date):
    db, user, intent = trace.db, trace.user, reply.intent
    reply.plan = ["Work out the period and the comparison period (and whether the period is still running)",
                  "Read purchase quantities, prices and totals with the spending-analysis tool",
                  "Separate price effects from quantity effects (application formula)",
                  "Add headcount from meal records", "Explain the main drivers with links to the source bills"]
    if not T.allowed(db, user, "spending_comparison"):
        return deny(reply, "supplier bills and spending figures")
    if not intent.date_from:
        intent.date_from, intent.date_to = today.replace(day=1).isoformat(), today.isoformat()
        intent.notes.append("No period was given, so I used this month to date.")
    start, end = date.fromisoformat(intent.date_from), date.fromisoformat(intent.date_to)
    if end > today:
        end = today
        intent.date_to = end.isoformat()
    # An item named in the request narrows to that item; otherwise a category.
    scope = {"item_id": intent.item_id} if intent.item_id else {"category_id": intent.category_id} if intent.category_id else {}
    data = T.call(trace, "spending_comparison", date_from=start, date_to=end, compare=intent.compare, **scope)
    cur, prev = data["periods"]["current"], data["periods"]["previous"]
    t = data["totals"]
    running = end == today and (end + timedelta(days=1)).month == end.month
    scope_name = (data.get("filters") or {}).get("item_name") or (data.get("filters") or {}).get("category_name")
    if scope_name:
        reply.say(f"This covers {scope_name} only, from the bill lines (bill-level discounts and charges belong to no "
                  "item or category, so they are not included).")
    reply.say(f"{scope_name + ' spending' if scope_name else 'Spending'} from {day_text(cur['date_from'])} to {day_text(cur['date_to'])} was {money(t['current'])}, "
              f"against {money(t['previous'])} for {day_text(prev['date_from'])} to {day_text(prev['date_to'])}: "
              f"a change of {money(t['change'])} ({pct(t['change_percent'])}).")
    if running:
        reply.say("This period is still running, so it is compared with the same number of days earlier "
                  "rather than a whole month." if intent.compare == "elapsed" else "This period is still running.")
    if Decimal(t["line_change"]) != 0:
        reply.say(f"On the item lines, price changes account for {money(t['price_effect'])} and quantity changes for "
                  f"{money(t['quantity_effect'])}; {money(t['unexplained_by_items'])} comes from items bought in only "
                  "one period or without a comparable unit.")
    drivers = [r for r in data["items"] if Decimal(r["value_change"]) != 0][:6]
    if drivers:
        reply.blocks.append({"type": "table", "title": "Main drivers (largest changes)",
                             "columns": ["Item", "Spend change", "Avg price change", "Quantity change",
                                         "Price effect", "Quantity effect"],
                             "rows": [[r["item_name"], money(r["value_change"]), pct(r["price_change_percent"]),
                                       f'{r["quantity_change"]} {r["standard_unit_symbol"] or ""}'.strip()
                                       if r["status"] == "COMPARABLE" else STATUS_TEXT.get(r["status"], r["status"].lower()),
                                       money(r["price_effect"]) if r["price_effect"] else "—",
                                       money(r["quantity_effect"]) if r["quantity_effect"] else "—"] for r in drivers]})
        top = drivers[0]
        cause = ("price" if top["price_effect"] and top["quantity_effect"] and
                 abs(Decimal(top["price_effect"])) >= abs(Decimal(top["quantity_effect"])) else "quantity")
        if top["status"] == "COMPARABLE":
            reply.say(f"The biggest single driver is {top['item_name']} ({money(top['value_change'])}), mostly from "
                      f"{'a higher average price' if cause == 'price' and Decimal(top['price_effect']) > 0 else 'a lower average price' if cause == 'price' else 'buying more' if Decimal(top['quantity_effect']) > 0 else 'buying less'}.")
    cats = [c for c in data["categories"] if Decimal(c["value_change"]) != 0][:5]
    if cats:
        reply.blocks.append({"type": "table", "title": "By category", "columns": ["Category", "Current", "Previous", "Change"],
                             "rows": [[c["category_name"] or "—", money(c["current_value"]), money(c["previous_value"]),
                                       f'{money(c["value_change"])} ({pct(c["value_change_percent"])})'] for c in cats]})
    if T.allowed(db, user, "headcount_summary"):
        heads = T.call(trace, "headcount_summary", periods={"current": cur, "previous": prev})
        c, p = heads["current"]["average_daily_headcount"], heads["previous"]["average_daily_headcount"]
        if c or p:
            reply.say(f"Average daily headcount (meal records): {c if c is not None else 'not recorded'} now, "
                      f"{p if p is not None else 'not recorded'} before.")
    if t["excluded_lines"]:
        reply.say(f"{t['excluded_lines']} bill line(s) had no explicit unit conversion and were left out of the "
                  "price comparison.")
    reply.say("Bill-level discounts and extra charges are not shared out to items (open question Q5).")
    q = f"?date_from={cur['date_from']}&date_to={cur['date_to']}&compare={intent.compare}"
    q += "".join(f"&{key}={value}" for key, value in scope.items())
    reply.links.append({"label": "Open in Spending Analysis (source bills)", "href": f"/dashboard/analytics{q}"})


# ============================================================
# 3. INVESTIGATE A STOCK DIFFERENCE
# ============================================================

def stock_difference(trace: T.Trace, reply: Reply, today: date, text: str):
    db, user, intent = trace.db, trace.user, reply.intent
    reply.plan = ["Find the physical count of the item", "Read stock movements up to the count time",
                  "Look for receipts, kitchen issues and returns recorded but not posted",
                  "Check the approved stock verification procedure",
                  "Explain the difference; propose an adjustment request only if records don't explain it"]
    if not (T.allowed(db, user, "latest_count_line") and T.allowed(db, user, "item_movements")):
        return deny(reply, "stock counts and the stock ledger")
    if not intent.item_id:
        from app.models.stock import StockCount, StockCountItem
        recent = (db.query(Item.name).join(StockCountItem, StockCountItem.item_id == Item.id)
                  .join(StockCount, StockCount.id == StockCountItem.count_id)
                  .filter(StockCount.campus_id == user.campus_id, StockCountItem.difference != 0)
                  .order_by(StockCount.counted_at.desc()).limit(30).all())
        names = list(dict.fromkeys(n for (n,) in recent))[:8]
        return ask(reply, "Which item's count should I look into?" +
                   ("" if names else " (No recent count shows a difference.)"), [(n, n) for n in names])
    item = T.call(trace, "find_item", item_id=intent.item_id)
    found = T.call(trace, "latest_count_line", item_id=intent.item_id,
                   on_or_before=date.fromisoformat(intent.plan_date) if intent.plan_date else None)
    if not found["count"]:
        reply.say(f"No physical count of {item['name']} is recorded"
                  f"{' on or before ' + day_text(intent.plan_date) if intent.plan_date else ''}. "
                  "Record the count on the Stock Counts screen first, then ask me again.")
        reply.links.append({"label": "Stock counts", "href": "/dashboard/stock-counts"})
        return
    count, line = found["count"], found["line"]
    unit = line["standard_unit_symbol"]
    diff = Decimal(line["difference"])
    counted_at = datetime.fromisoformat(count["counted_at"].replace("Z", "+00:00"))
    reply.say(f"{count['count_number']} ({day_text(counted_at.date())}, counted by {count['counted_by_name']}): "
              f"{item['name']} physical {line['physical_quantity']} {unit}, system {line['system_balance']} {unit}, "
              f"difference {diff:+} {unit}.")
    reply.links.append({"label": count["count_number"], "href": "/dashboard/stock-counts"})
    if diff == 0:
        reply.say("The count matches the system; there is nothing to investigate.")
        return
    moves = T.call(trace, "item_movements", item_id=intent.item_id, since=counted_at - timedelta(days=14),
                   until=counted_at)
    if moves["movements"]:
        reply.blocks.append({"type": "table", "title": "Movements in the 14 days before the count",
                             "columns": ["When", "Type", "Change", "Balance after", "Reference"],
                             "rows": [[m["effective_at"][:16].replace("T", " "), m["movement_type"].replace("_", " ").lower(),
                                       f'{m["signed_quantity"]} {unit}', f'{m["balance_after"]} {unit}',
                                       m.get("document_number") or m.get("invoice_number") or "—"]
                                      for m in moves["movements"][:20]]})
    else:
        reply.say("No stock movement was recorded for this item in the 14 days before the count.")
    drafts = T.call(trace, "unposted_documents", item_id=intent.item_id)
    findings = []
    if line["ledger_changed"]:
        findings.append("Stock records were posted or reversed after the count for a time before it, so the system "
                        "balance at the count time has changed since the count was recorded.")
    if drafts["draft_receipts"] and diff > 0:
        findings.append(f"{len(drafts['draft_receipts'])} goods receipt(s) with this item are still drafts: goods may "
                        "be on the shelf but not yet in the system (would explain a surplus).")
    if drafts["draft_issues"] and diff < 0:
        findings.append(f"{len(drafts['draft_issues'])} kitchen issue(s) with this item are still drafts: stock may "
                        "have gone to the kitchen without being posted (would explain a shortage).")
    if drafts["draft_returns"] and diff > 0:
        findings.append(f"{len(drafts['draft_returns'])} kitchen return(s) with this item are still drafts (would "
                        "explain a surplus).")
    if line["unit_symbol"] != unit:
        findings.append(f"The count was entered in {line['unit_symbol']} and converted with factor "
                        f"{line['conversion_factor']}; check the unit if the difference is a round multiple.")
    if line["other_pending_adjustment"]:
        findings.append(f"Another adjustment request for this item is pending "
                        f"({line['other_pending_adjustment']['count_number']}).")
    add_procedures(trace, reply, "stock verification physical count adjustment difference")
    if findings:
        reply.blocks.append({"type": "list", "title": "Possible explanations from the records", "items": findings})
    else:
        reply.say("The recorded receipts, issues, returns and corrections don't explain the difference.")
    if line["adjustment"]:
        reply.say(f"An adjustment request already exists for this count line ({line['adjustment']['status'].lower()}).")
        return
    explained = bool(drafts["draft_receipts"] or drafts["draft_issues"] or drafts["draft_returns"]
                     or line["ledger_changed"])
    if explained or not line["can_raise"]:
        reply.say("I'm not proposing an adjustment: resolve the records above first (post or cancel the drafts, "
                  "or recount), then ask again.")
        return
    propose(trace, reply, "stock_difference", "RAISE_STOCK_ADJUSTMENT_REQUEST",
            f"Adjustment request: {item['name']} {diff:+} {unit} ({count['count_number']})",
            "The records don't explain the difference. This only raises a request; posting needs approval on the "
            "Stock Counts screen by an Admin or Kitchen Manager who did not do the count.",
            {"count_id": count["id"], "line_id": line["id"], "count_number": count["count_number"],
             "item_name": item["name"], "difference": str(diff), "unit": unit,
             "reason": f"Physical count {count['count_number']} differs by {diff:+} {unit}; no unposted or "
                       "corrected records explain it (Kitchen Copilot investigation)."},
            "stock_count.create")


# ============================================================
# WHAT NEEDS ATTENTION (read only)
# ============================================================

# Screens (path prefixes) and the overview sections that matter there.
PAGE_FOCUS = (
    (("/dashboard/stock", "/dashboard/items", "/dashboard/opening-stock", "/dashboard/kitchen-issues",
      "/dashboard/waste-tracking", "/dashboard/categories", "/dashboard/units", "/dashboard/unit-conversions"),
     "stock", ("stock", "counts", "kitchen")),
    (("/dashboard/purchase-orders", "/dashboard/receipts", "/dashboard/supplier", "/dashboard/purchase-payment-report"),
     "purchasing", ("payments", "spending", "stock")),
    (("/dashboard/meals", "/dashboard/meal-sessions", "/dashboard/menus",
      "/dashboard/menu-main-items", "/dashboard/portion-standards"),
     "meals and planning", ("headcount", "meals", "planning", "outsourced")),
    (("/dashboard/outsourced-food",), "outsourced food", ("outsourced", "meals")),
    (("/dashboard/analytics", "/dashboard/reports"), "spending and reports", ("spending", "payments", "stock")),
)
ALL_SECTIONS = ("headcount", "meals", "planning", "stock", "counts", "kitchen", "outsourced", "spending", "payments")

# Follow-up questions offered with the summary, by screen.
FOLLOW_UPS = {
    "stock": [("Investigate a count difference", "Investigate the latest stock count difference")],
    "purchasing": [("Explain spending", "Why did spending change this month?"),
                   ("Plan and procure", "Plan tomorrow's lunch and tell me what to buy")],
    "meals and planning": [("Plan tomorrow", "Plan tomorrow's lunch and tell me what to buy")],
    "spending and reports": [("Explain spending", "Why did spending change this month?")],
}


def page_focus(page: str | None) -> tuple[str | None, tuple[str, ...]]:
    for prefixes, label, keys in PAGE_FOCUS:
        if page and any(page == p or page.startswith(p + "/") or (p.endswith("supplier") and page.startswith(p))
                        for p in prefixes):
            return label, keys
    return None, ALL_SECTIONS


def qty(value) -> str:
    text = f"{Decimal(str(value)):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def findings(data: dict, keys: tuple[str, ...]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(needs attention, for information): sentences with the screen to act on."""
    act: list[tuple[str, str]] = []
    info: list[tuple[str, str]] = []
    for key in keys:
        d = data.get(key)
        if d is None:
            continue
        if key == "headcount":
            if d["today"] is None:
                act.append(("Today's headcount has not been recorded on a meal record yet.", "/dashboard/meals"))
            else:
                basis = "actual" if d.get("today_basis") == "actual" else "expected"
                info.append((f"Today's headcount: {d['today']:,} ({basis}).", "/dashboard/meals"))
        elif key == "meals":
            if d["awaiting_close_count"]:
                act.append((f"{plural(d['awaiting_close_count'], 'meal record')} from earlier days "
                            f"{'is' if d['awaiting_close_count'] == 1 else 'are'} still open.", "/dashboard/meals"))
            if d["open_count"]:
                info.append((f"{plural(d['open_count'], 'meal record')} open in total.", "/dashboard/meals"))
        elif key == "planning":
            if d["draft_standards"]:
                act.append((f"{plural(d['draft_standards'], 'portion standard')} still in draft.",
                            "/dashboard/portion-standards"))
        elif key == "stock":
            if d["below_minimum"]:
                names = ", ".join(f"{r['item_name']} ({qty(r['balance'])} of {qty(r['minimum'])}{' ' + r['unit'] if r['unit'] else ''})"
                                  for r in d["lowest"][:4])
                act.append((f"{plural(d['below_minimum'], 'item')} below minimum stock: {names}"
                            f"{' and more' if d['below_minimum'] > 4 else ''}.", "/dashboard/stock"))
            if d["out_of_stock"]:
                act.append((f"{d['out_of_stock']} of {d['items_tracked']} tracked items are out of stock.",
                            "/dashboard/stock"))
            if not d["below_minimum"] and not d["out_of_stock"]:
                info.append((f"All {d['items_tracked']} tracked items are at or above minimum.", "/dashboard/stock"))
        elif key == "counts" and d["pending_adjustments"]:
            act.append((f"{plural(d['pending_adjustments'], 'stock adjustment')} waiting for approval.",
                        "/dashboard/stock-adjustments"))
        elif key == "kitchen" and d["draft_issues"]:
            act.append((f"{plural(d['draft_issues'], 'kitchen issue')} recorded but not posted.",
                        "/dashboard/kitchen-issues"))
        elif key == "outsourced":
            if d["draft_deliveries"]:
                act.append((f"{plural(d['draft_deliveries'], 'outsourced delivery', 'outsourced deliveries')} "
                            "to confirm.", "/dashboard/outsourced-food"))
            if d["waiting_for_meal_record"]:
                act.append((f"{plural(d['waiting_for_meal_record'], 'outsourced order')} waiting for a meal record.",
                            "/dashboard/meals"))
        elif key == "spending":
            change = pct(d["change_percent"])
            info.append((f"Purchases this month: {money(d['current'])} ({change} against the same days last month).",
                         "/dashboard/analytics"))
        elif key == "payments":
            if d["open_bill_count"]:
                info.append((f"Outstanding payables: {money(d['outstanding'])} on {plural(d['open_bill_count'], 'open bill')} "
                             f"to {plural(d['suppliers_owed'], 'supplier')}.", "/dashboard/supplier-balances"))
    return act, info


HERE = (" here ", "this screen", "this page", "on screen", "current page", "current screen")


def extra_findings(trace: T.Trace, keys: tuple[str, ...]) -> list[tuple[str, str]]:
    """What the overview does not cover: expired and expiring batches, late
    deliveries, approval requests waiting for this person and their own open
    tasks. Each comes from a permission-checked tool; one the person may not
    use is skipped (never guessed)."""
    db, user = trace.db, trace.user
    out: list[tuple[str, str]] = []
    if "stock" in keys and T.allowed(db, user, "get_expiry_alerts"):
        from app.agent.ops_tools import NamedArgs

        rows = T.call(trace, "get_expiry_alerts", args=NamedArgs())["items"]
        expired = [r for r in rows if r["expired"]]
        soon = [r for r in rows if not r["expired"]]

        def batch(r):
            left = f", {r['quantity']} {r['unit']}".rstrip() + " left" if r["quantity"] else ""
            when = ("expired " + day_text(r["expiry_date"]) if r["expired"] else
                    "expires today" if r["days_left"] == 0 else "expires tomorrow" if r["days_left"] == 1 else
                    f"expires {day_text(r['expiry_date'])}")
            return f"{r['item']} ({when}{left})"
        if expired:
            out.append((f"Expired stock: {', '.join(batch(r) for r in expired[:3])}"
                        f"{' and more' if len(expired) > 3 else ''}.", "/dashboard/operational-alerts"))
        if soon:
            out.append((f"Expiring soon: {', '.join(batch(r) for r in soon[:3])}"
                        f"{' and more' if len(soon) > 3 else ''}.", "/dashboard/operational-alerts"))
    if ("payments" in keys or "stock" in keys) and T.allowed(db, user, "get_operational_alerts"):
        from app.agent.ops_tools import NamedArgs

        late = [a for a in T.call(trace, "get_operational_alerts", args=NamedArgs())["items"]
                if a.get("type") in ("OVERDUE_DELIVERY", "DELAYED_DELIVERY", "NOT_RECEIVED")]
        for a in late[:3]:
            out.append((f"{a['title']}.", "/dashboard/purchases"))
        if len(late) > 3:
            out.append((f"{len(late) - 3} more deliveries or receipts are late.", "/dashboard/operational-alerts"))
    from app.agent.ops_tools import NamedArgs, TaskArgs

    if T.allowed(db, user, "get_pending_approvals"):
        requests = T.call(trace, "get_pending_approvals", args=NamedArgs())["requests"]
        decide = [r for r in requests if r["can_decide"]]
        waiting = [r for r in requests if r["yours"] and not r["can_decide"]]
        if decide:
            out.append((f"{plural(len(decide), 'request')} waiting for your approval: "
                        f"{'; '.join(r['title'] for r in decide[:2])}{' and more' if len(decide) > 2 else ''}.",
                        "/dashboard/approvals"))
        if waiting:
            out.append((f"{plural(len(waiting), 'request')} of yours waiting for someone to approve.", "/dashboard/approvals"))
    if T.allowed(db, user, "get_task_summary"):
        mine = T.call(trace, "get_task_summary", args=TaskArgs(mine=True))
        active = mine["counts"]["pending"] + mine["counts"]["in_progress"]
        if active:
            overdue = mine["counts"]["overdue"]
            titles = "; ".join(t["title"] for t in mine["open"][:2])
            out.append((f"You have {plural(active, 'open task')}{f' ({overdue} overdue)' if overdue else ''}: {titles}"
                        f"{' and more' if active > 2 else ''}.", "/dashboard/tasks"))
    return out


def attention(trace: T.Trace, reply: Reply, page: str | None, text: str = ""):
    """What needs attention: the dashboard overview's findings, plus expiry,
    late deliveries, approvals and the person's own tasks. The screen the
    person is on narrows it only when they ask about "this screen" / "here"."""
    plain = " " + re.sub(r"[^a-z0-9]+", " ", text.lower()) + " "
    asked_here = any(h in plain for h in HERE)
    label, keys = page_focus(page) if asked_here else (None, ALL_SECTIONS)
    reply.plan = ["Read the campus overview through the dashboard's own permission checks",
                  "Check expiring stock, late deliveries, approvals waiting for you and your tasks",
                  f"Pick out what matters for {label}" if label else "Pick out anything that needs action",
                  "List each finding with the screen where it can be handled"]
    data = T.call(trace, "operations_overview")
    act, info = findings(data, keys)
    act += extra_findings(trace, keys)
    if label and not act and not info:
        # Nothing on this screen's topics is visible to this user; widen.
        label, keys = None, ALL_SECTIONS
        act, info = findings(data, keys)
        act += extra_findings(trace, keys)
    where = f" on {label}" if label else ""
    campus = data.get("campus_name") or "your campus"
    if act:
        reply.say(f"Here is what needs your attention{where} at {campus} today:")
        reply.blocks.append({"type": "list", "title": "Needs attention", "items": [t for t, _h in act]})
        reply.say("Would you like me to look into any of these?")
    elif info:
        reply.say(f"Good news: nothing at {campus} needs action{where} right now.")
    else:
        reply.say("You don't have access to any of the figures this summary uses. Ask your Admin if you need them.")
    if info:
        reply.blocks.append({"type": "list", "title": "For information", "items": [t for t, _h in info]})
    seen: set[str] = set()
    for _t, href in act + info:
        if href not in seen:
            seen.add(href)
            reply.links.append({"label": LINK_LABELS.get(href, "Open"), "href": href})
    reply.choices = [{"label": a, "text": b} for a, b in FOLLOW_UPS.get(label or "", [])] or [
        {"label": "Low stock", "text": "Show low stock items"}, {"label": "Expiring stock", "text": "Which items are expiring?"},
        {"label": "My tasks", "text": "Show my pending tasks"}]


LINK_LABELS = {"/dashboard/meals": "Meal records", "/dashboard/approvals": "Approvals", "/dashboard/tasks": "Tasks",
               "/dashboard/purchases": "Purchases", "/dashboard/operational-alerts": "Operational alerts",
               "/dashboard/portion-standards": "Portion standards", "/dashboard/stock": "Stock",
               "/dashboard/stock-adjustments": "Stock adjustments", "/dashboard/kitchen-issues": "Kitchen issues",
               "/dashboard/outsourced-food": "Outsourced food", "/dashboard/analytics": "Spending analytics",
               "/dashboard/supplier-balances": "Supplier balances"}


# ============================================================
# TURN
# ============================================================

CLARIFY = ("I'm not sure what you'd like me to do. Could you tell me a little more? For example, ask about stock, "
           "purchases, spending, headcount, menus or your tasks.")
CLARIFY_AGAIN = ("I still couldn't work out the request. Try one of the suggestions below, or describe what you need "
                 "in a few words, like \u201cHow much rice do we have?\u201d")


def converse(reply: Reply, kind: str, text: str, user: User) -> None:
    from app.agent import conversation as conv

    answer, choices = conv.reply_for(kind, text, user.full_name)
    reply.say(answer)
    reply.choices = choices


def clarify(reply: Reply, page: str | None, earlier: dict | None) -> None:
    """One clear question, never the same one twice in a row."""
    from app.agent import conversation as conv

    reply.intent.category = conv.CLARIFICATION
    again = bool(earlier and earlier.get("category") == conv.CLARIFICATION)
    reply.status = "answered" if again else "needs_info"
    reply.say(CLARIFY_AGAIN if again else CLARIFY)
    label, _keys = page_focus(page)
    reply.choices = [{"label": "What needs attention" + (" here" if label else ""),
                      "text": "What needs attention" + (" on this screen?" if label else " today?")}] + [
        c for c in conv.EXAMPLES[1:]]


def answers_pending(db: Session, user: User, text: str, today: date, earlier: dict | None) -> bool:
    """Whether this message answers the Stage 12 question of the previous turn
    (which item to investigate) rather than asking something new."""
    from app.agent import planner
    from app.agent.intent import campus_names, rule_read

    if not earlier or earlier.get("workflow") != "stock_difference" or earlier.get("item_id"):
        return False
    if planner.rule_plan(text, planner.campus_names(db, user), None) is not None:
        return False                                 # a request of its own
    return rule_read(text, today, campus_names(db, user)).item_id is not None


STILL_NEED = "I still need that detail to continue."


def not_repeated(reply: Reply, earlier: dict | None) -> None:
    """A follow-up question identical to the one just asked is not asked
    again: it is put differently once, and then the request is set aside."""
    question = (earlier or {}).get("question")
    if reply.status != "needs_info" or not question:
        return
    asked = "\n\n".join(reply.text)
    if question.startswith(STILL_NEED):
        # Asked twice already: stop asking.
        reply.status = "answered"
        reply.intent.tool, reply.intent.args = None, {}
        reply.text = ["I've set that request aside. Ask me again whenever you're ready, or tell me what else you need."]
    elif asked == question:
        reply.text = [STILL_NEED + " Please answer the question above, or ask me something else and I'll set this "
                      "request aside."]


def run_workflow(trace: T.Trace, reply: Reply, today: date, text: str, page: str | None) -> None:
    db = trace.db
    intent = reply.intent
    try:
        # A savepoint: an unexpected failure (a database error, a bug) undoes
        # this turn's work, including half-prepared proposals, but keeps the
        # conversation and the question.
        with db.begin_nested():
            try:
                if intent.workflow == "attention":
                    attention(trace, reply, page, text)
                elif intent.workflow == "plan_procure":
                    plan_procure(trace, reply, today)
                elif intent.workflow == "explain_spending":
                    explain_spending(trace, reply, today)
                else:
                    stock_difference(trace, reply, today, text)
            except T.ToolDenied:
                deny(reply, "the records this needs")
            except HTTPException as exc:
                reply.status = "error"
                reply.say(f"The application refused this step: {exc.detail}")
    except Exception:  # noqa: BLE001 - logged; the person gets a clear answer
        logger.exception("Kitchen Copilot turn failed in conversation %s", trace.conversation_id)
        reply.proposals.clear()
        trace.steps[:] = [s for s in trace.steps if s in db]
        reply.status = "error"
        reply.text = ["I could not finish this request because of an internal error. Nothing was changed; "
                      "please try again."]


# ============================================================
# STEPS ("How I worked on this")
# ============================================================

STEP_LABELS = {
    "get_inventory_status": "current stock", "get_low_stock_items": "low-stock items",
    "get_expiry_alerts": "expiring stock", "get_stock_movements": "stock movements",
    "search_suppliers": "the supplier list", "get_supplier_item_prices": "supplier prices",
    "compare_suppliers": "supplier price comparison", "get_purchase_summary": "purchase spending",
    "get_purchase_history": "purchase history", "suggest_purchases": "purchase suggestions",
    "get_pending_approvals": "approvals waiting", "get_task_summary": "tasks",
    "get_operational_alerts": "operational alerts", "get_dashboard_summary": "dashboard figures",
    "get_meal_headcount": "meal headcount", "get_daily_menu": "the menu", "get_meal_records": "meal records",
    "get_outsourced_food": "outsourced food orders", "get_consumption_summary": "kitchen consumption",
    "generate_report": "the report", "last_suppliers": "recent suppliers", "procedures": "approved procedures",
    "spending_comparison": "the spending comparison", "operations_overview": "the campus overview",
    "headcount_summary": "the headcount summary", "find_item": "the item record",
    "latest_count_line": "the latest stock count", "item_movements": "the stock ledger",
    "unposted_documents": "unposted documents",
}


def step_label(name: str) -> str:
    return STEP_LABELS.get(name, name.replace("_", " "))


def steps_for(reply: Reply, trace: T.Trace) -> list[str]:
    """The steps shown under "How I worked on this": only what this turn
    really did. Conversation, general questions and clarifying questions have
    none; a failed or refused read is shown as such, never as done."""
    from app.agent import conversation as conv

    if reply.intent.category in conv.CONVERSATIONAL or reply.status == "needs_info":
        return []
    if reply.exact_steps and reply.status == "answered":
        return [s for s in reply.plan if isinstance(s, str) and s.strip()]
    out: list[str] = []
    for step in trace.steps:
        if step.kind != "tool":
            continue
        label = step_label(step.name)
        if step.ok:
            line = f"Checked {label}"
        elif (step.output or {}).get("denied"):
            line = f"Could not check {label}: your role does not have access"
        else:
            line = f"Could not check {label}: the application refused it"
        if line not in out:
            out.append(line)
    return out


# ============================================================
# FOLLOW-UPS AND GENERAL QUESTIONS
# ============================================================

def general_answer(trace: T.Trace, reply: Reply, text: str, earlier: list[tuple[str, str]] | None = None,
                   planning_failed: bool = False, chat: bool = False) -> None:
    """A general-knowledge question (or casual chat the patterns did not
    know), answered by Gemini from the person's words alone: no campus data is
    sent and no tool runs."""
    from app.agent import conversation as conv
    from app.agent import llm

    reply.intent.category = conv.GENERAL_CONVERSATION if chat else conv.GENERAL_KNOWLEDGE
    later = "I can still help with your kitchen records: stock, purchases, headcount, menus or tasks."
    if not llm.available():
        reply.say("I can answer general questions only when the AI model is set up, and it isn't set up here. " + later)
        return
    state = {} if planning_failed else llm.health()
    if planning_failed or state.get("state") == "unavailable":
        reason = llm.REASON_TEXT.get(state.get("reason"), "is unavailable") if state else "is unavailable"
        reply.say(f"I can't answer general questions right now because the AI model {reason}. " + later)
        return
    try:
        answer = llm.answer_general(text, earlier)
    except llm.LlmError as exc:
        llm.mark_failed(exc)
        trace.record("llm", "general_answer", {"model": settings.GEMINI_MODEL}, {"error": exc.reason,
                                                                                "status": exc.status}, ok=False)
        reply.say(f"Sorry, I couldn't answer that just now: the AI model {exc.friendly}. Please try again in a "
                  "moment. " + later)
        return
    trace.record("llm", "general_answer", {"model": settings.GEMINI_MODEL, "campus_data": False},
                 {"chars": len(answer)})
    if answer == llm.NEEDS_RECORDS:
        reply.intent.category = conv.CLARIFICATION
        reply.say("That sounds like a question about your campus records. Could you tell me which ones, for example "
                  "stock, purchases, headcount or tasks?")
        reply.choices = conv.EXAMPLES
        return
    reply.intent.reader = "gemini"
    reply.say(answer)
    if not chat:
        reply.intent.notes.append("General knowledge from the AI model, not from your campus records. Facts that "
                                  "change over time may be out of date.")


def follow_up(trace: T.Trace, reply: Reply, kind: str, text: str, previous: dict | None, page: str | None,
              today: date) -> None:
    """"Are you sure?", "Why?", "Tell me more", "How did you do that?" about
    the previous answer of this conversation (same user and campus)."""
    from app.agent import answers, planner
    from app.agent import conversation as conv

    prev = previous or {}
    category = prev.get("category")
    if not prev.get("text"):
        reply.say("Sure about what? Ask me anything about your kitchen and I'll check the records for you."
                  if kind == "FOLLOW_UP_SURE" else
                  "Could you tell me what you'd like to know more about? For example, ask about stock, purchases, "
                  "headcount or your tasks.")
        reply.choices = conv.EXAMPLES
        return
    if prev.get("status") == "needs_info":
        # Keep the open question, and say why it was asked.
        reply.intent.workflow, reply.intent.tool = prev.get("workflow"), prev.get("tool")
        reply.intent.args, reply.intent.category = prev.get("args") or {}, category
        reply.status = "needs_info"
        reply.say("I asked because I need that detail before I can continue: " + prev["text"])
        return
    if category == conv.GENERAL_KNOWLEDGE:
        question = {"FOLLOW_UP_SURE": "Are you sure? Please double-check that answer and say if it may have changed.",
                    "FOLLOW_UP_WHY": "Why? Please explain briefly.",
                    "FOLLOW_UP_HOW": "How do you know that?",
                    "FOLLOW_UP_MORE": "Tell me more about that."}.get(kind, text)
        general_answer(trace, reply, question, earlier=[(prev.get("asked") or "", prev["text"])])
        return
    worked = category not in conv.CONVERSATIONAL and (prev.get("tool") or prev.get("workflow") not in (None, "ops"))
    if not worked:
        reply.say({"FOLLOW_UP_SURE": "Yes! 😊 Is there anything you'd like me to check for you?",
                   "FOLLOW_UP_MORE": "There isn't more to it, that was just a quick chat! What would you like me to "
                                     "look into?"}.get(kind, "I didn't need to check any records for that. Ask me about "
                                                            "stock, purchases, headcount or tasks and I'll show you "
                                                            "how I work it out."))
        return
    steps = [s for s in prev.get("plan") or [] if isinstance(s, str) and s.strip()]
    tools = prev.get("tools") or []
    checked = list(dict.fromkeys(step_label(t["name"]) for t in tools if t.get("ok")))
    failed = list(dict.fromkeys(step_label(t["name"]) for t in tools if not t.get("ok")))
    if kind == "FOLLOW_UP_MORE":
        tool, args = prev.get("tool"), prev.get("args") or {}
        if tool and tool in planner.OPS_ARGS:
            # Read it again, in full and up to date.
            reply.intent.workflow, reply.intent.tool, reply.intent.args = "ops", tool, args
            reply.intent.category = conv.category_of(tool, args)
            try:
                answers.run(trace, reply, planner.Plan(tool, planner.validated(tool, args), "rules"))
            except T.ToolDenied:
                deny(reply, "the records this needs")
                return
            reply.text.insert(0, "Here are the details again, freshly checked:")
            return
        if prev.get("workflow") in ("attention", "explain_spending"):
            reply.intent.workflow = prev["workflow"]
            reply.intent.category = conv.category_of(prev["workflow"])
            run_workflow(trace, reply, today, prev.get("asked") or "", page)
            return
    if kind == "FOLLOW_UP_SURE":
        line = ("Yes. That answer was read directly from your campus records"
                + (f" ({', '.join(checked)})" if checked else "") + ", not guessed. Records change as people work, "
                "so ask again any time for the latest figures.")
        if failed:
            line += f" One part may be incomplete: I could not check {', '.join(failed)}."
        reply.say(line)
        return
    if steps:
        reply.say("Here's how I worked it out:\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)) +
                  "\n\nEverything came from your campus records, through the same permission checks as the screens.")
    else:
        reply.say("I read that directly from your campus records"
                  + (f" ({', '.join(checked)})" if checked else "")
                  + ", through the same permission checks as the screens.")


def run_turn(db: Session, user: User, conversation_id: int, text: str, earlier: dict | None,
             page: str | None = None, previous: dict | None = None) -> tuple[Reply, T.Trace]:
    """One turn. `earlier` is the previous answer's intent when it asked a
    question (plus the question itself); it is used only when this message
    answers that question. `previous` is the previous answer of this
    conversation (its category, tool, steps and text, and the question it
    answered), for follow-ups like "Are you sure?". Both come from the same
    conversation, which belongs to one user and campus. `page` is the screen
    the person is viewing (a /dashboard path): supporting context only, used
    when the message refers to "this screen" or "here"; access is decided by
    the user's own role and permissions, never by the page."""
    reply, trace = _turn(db, user, conversation_id, text, earlier, page, previous)
    reply.plan = steps_for(reply, trace)
    return reply, trace


def _turn(db: Session, user: User, conversation_id: int, text: str, earlier: dict | None,
          page: str | None, previous: dict | None) -> tuple[Reply, T.Trace]:
    from app.agent import answers, planner
    from app.agent import conversation as conv
    from app.agent.intent import understand

    trace = T.Trace(db, user, conversation_id)
    today = campus_today()

    # 1. Conversation is answered here without reading records or calling a
    #    model, and any question left from an earlier turn is dropped (a
    #    follow-up about it keeps it).
    kind = conv.small_talk(text)
    if kind:
        reply = Reply(Intent(reader="local", category=conv.CATEGORY_OF_KIND[kind]))
        reply.page = page
        trace.record("understand", "small_talk", {"text": text[:200]}, {"kind": kind})
        if kind in conv.FOLLOW_UPS:
            follow_up(trace, reply, kind, text, previous, page, today)
        else:
            converse(reply, kind, text, user)
        return reply, trace
    text = conv.without_greeting(text)               # "Hi, show low stock" -> "show low stock"

    # 2. The answer to "Which item should I investigate?" continues that job.
    if answers_pending(db, user, text, today, earlier):
        intent = understand(db, user, text, today, trace, workflow="stock_difference", earlier=earlier)
        intent.category = conv.category_of("stock_difference")
        reply = Reply(intent)
        reply.page = page
        run_workflow(trace, reply, today, text, page)
        not_repeated(reply, earlier)
        trace.record("plan", "reply", {"workflow": intent.workflow}, {"status": reply.status,
                                                                         "proposals": len(reply.proposals)})
        return reply, trace

    # 3. Everything else is planned once (Gemini or the rules). A pending
    #    approval-request question is passed on only so that an answer can
    #    fill it; a new request replaces it.
    pending = earlier if earlier and earlier.get("tool") else None
    planned = planner.plan(db, user, text, today, pending, trace)
    notes = planned.notes if planned else []
    if planned is not None and planned.tool in ("conversation", "general_question"):
        kind = planned.args.get("kind")
        reply = Reply(Intent(reader=planned.reader, notes=list(notes),
                             category=conv.CATEGORY_OF_KIND.get(kind, conv.GENERAL_KNOWLEDGE)))
        reply.page = page
        if planned.tool == "general_question" or kind == "OTHER":
            general_answer(trace, reply, text, planning_failed=bool(notes), chat=kind == "OTHER")
        elif kind in conv.FOLLOW_UPS:
            follow_up(trace, reply, kind, text, previous, page, today)
        else:
            converse(reply, kind, text, user)
        return reply, trace
    if planned is not None and planned.tool not in planner.WORKFLOW_TOOLS:
        reply = Reply(Intent(workflow="ops", reader=planned.reader, tool=planned.tool, args=planned.args,
                             category=conv.category_of(planned.tool, planned.args), notes=list(notes)))
        reply.page = page
        try:
            with db.begin_nested():
                try:
                    answers.run(trace, reply, planned)
                except T.ToolDenied:
                    deny(reply, "the records this needs")
                except HTTPException as exc:
                    reply.status = "error"
                    reply.say(f"The application refused this step: {exc.detail}")
        except Exception:  # noqa: BLE001 - logged; the person gets a clear answer
            logger.exception("Kitchen Copilot turn failed in conversation %s", conversation_id)
            reply.proposals.clear()
            trace.steps[:] = [s for s in trace.steps if s in db]
            reply.status = "error"
            reply.text = ["I could not finish this request because of an internal error. Nothing was changed; "
                          "please try again."]
        not_repeated(reply, earlier)
        trace.record("plan", "reply", {"workflow": "ops", "tool": planned.tool}, {"status": reply.status,
                                                                                   "proposals": len(reply.proposals)})
        return reply, trace

    workflow = planned.tool if planned is not None and planned.tool != "unclear" else None
    intent = understand(db, user, text, today, trace, workflow=workflow,
                        reader=planned.reader if planned is not None else "rules")
    intent.notes.extend(notes)
    reply = Reply(intent)
    reply.page = page
    if not intent.workflow:
        clarify(reply, page, earlier)
        return reply, trace
    intent.category = conv.category_of(intent.workflow)
    run_workflow(trace, reply, today, text, page)
    trace.record("plan", "reply", {"workflow": intent.workflow}, {"status": reply.status,
                                                                     "proposals": len(reply.proposals)})
    return reply, trace
