"""Kitchen Copilot operations agent (4 Dec 2026): tool planning (Gemini
mocked; names only), database-aware answers, supplier comparison with unit
normalisation, and the approval-based stock receipt workflow."""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.agent import planner
from app.core.clock import campus_today
from app.core.config import settings
from app.models import AuditLog, User
from app.models.agent import AgentProposal
from app.models.kitchen_ops import Notification
from app.models.master_data import Supplier, Unit, UnitConversion
from app.models.purchases import GoodsReceipt, Purchase, PurchaseItem, StockMovement
from app.models.user import UserRole

from tests.test_operational_authority import PASSWORD_HASH, act_as, client, db, grant, world  # noqa: F401

AGENT = "/api/agent"


def ok(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


@pytest.fixture
def agent_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)


def ask(client, text, conversation_id=None):
    return ok(client.post(f"{AGENT}/messages", json={"text": text, "conversation_id": conversation_id}))


def bill(db, a, supplier, qty, unit, rate, days_ago=1, invoice=None):
    b = Purchase(campus_id=a.campus.id, supplier_id=supplier.id, invoice_number=invoice or f"INV-{supplier.id}-{days_ago}-{qty}",
                 purchase_date=campus_today() - timedelta(days=days_ago), subtotal=Decimal(qty) * Decimal(rate), discount=0,
                 extra_charges=0, grand_total=Decimal(qty) * Decimal(rate), status="DRAFT", created_by=a.admin.id)
    db.add(b)
    db.flush()
    db.add(PurchaseItem(campus_id=a.campus.id, purchase_id=b.id, item_id=a.item.id, quantity=Decimal(qty), unit_id=unit.id,
                        unit_rate=Decimal(rate), line_total=(Decimal(qty) * Decimal(rate)).quantize(Decimal("0.01"))))
    db.commit()
    return b


@pytest.fixture
def market(db, world):
    """Rice bought from three suppliers: one priced per gram (converted), one stale."""
    a = world.a
    g = Unit(campus_id=a.campus.id, name="Gram", symbol="g", dimension="weight")
    db.add(g)
    db.flush()
    db.add(UnitConversion(campus_id=a.campus.id, from_unit_id=g.id, to_unit_id=a.kg.id, factor=Decimal("0.001")))
    b_sup = Supplier(campus_id=a.campus.id, name="Grain Mart", is_active=True)
    c_sup = Supplier(campus_id=a.campus.id, name="Old Traders", is_active=True)
    db.add_all([b_sup, c_sup])
    db.commit()
    bill(db, a, a.supplier, "10", a.kg, "55", days_ago=40)
    bill(db, a, a.supplier, "10", a.kg, "52", days_ago=5)
    bill(db, a, b_sup, "5000", g, "0.049", days_ago=3)          # 49 per kg
    bill(db, a, c_sup, "10", a.kg, "45", days_ago=120)          # cheaper but stale
    a.g, a.grain_mart, a.old_traders = g, b_sup, c_sup
    return a


# ---------------- planning ----------------

NAMES = {"items": ["Rice", "Basmati Rice", "Sugar", "Cooking Oil"], "suppliers": ["Supplier A", "Grain Mart"],
         "sessions": ["Breakfast", "Lunch", "Evening Snack", "Dinner"]}


@pytest.mark.parametrize("text, tool, args", [
    ("Which supplier has the lowest rice price?", "compare_suppliers", {"item_name": "Rice"}),
    ("Compare all suppliers for cooking oil", "compare_suppliers", {"item_name": "Cooking Oil"}),
    ("Show me the best supplier for sugar based on recorded prices", "compare_suppliers", {"item_name": "Sugar"}),
    ("What is our current rice stock?", "get_inventory_status", {"item_name": "Rice"}),
    ("Which items are below minimum stock?", "get_low_stock_items", {}),
    ("Which items are low in stock?", "get_low_stock_items", {}),
    ("What should we purchase this week?", "suggest_purchases", {}),
    ("How much did we spend on purchases this month?", "get_purchase_summary", {"period": "this_month"}),
    ("Show outsourced food expenditure", "get_outsourced_food", {}),
    ("What was today's lunch headcount?", "get_meal_headcount", {"period": "today", "meal_session": "lunch"}),
    ("What is the consumption trend?", "get_consumption_summary", {}),
    ("Which tasks are overdue?", "get_task_summary", {}),
    ("What approvals are waiting?", "get_pending_approvals", {}),
    ("Add 400 kg of rice to stock", "create_stock_receipt_request", {"item_name": "Rice", "quantity": "400", "unit": "kg"}),
    ("Prepare a purchase request for 100 kg of sugar", "create_purchase_request", {"item_name": "Sugar", "quantity": "100", "unit": "kg"}),
])
def test_rule_reader_picks_the_tool_and_arguments(text, tool, args):
    found = planner.rule_plan(text, NAMES, None)
    assert found is not None and found.tool == tool
    assert planner.validated(found.tool, found.args) == {**args, **({"quantity": args["quantity"]} if "quantity" in args else {})}


def test_stage12_workflows_are_chosen_by_the_same_planner():
    """5 Dec 2026: the planner picks the Stage 12 workflows too (one decision
    per turn); their details are then read by the rule reader."""
    for text, workflow in (("Why did food spending go up this month compared with last month?", "explain_spending"),
                           ("Today's rice count is 12 kg below the system. Find out why.", "stock_difference"),
                           ("What needs my attention today?", "attention")):
        assert planner.rule_plan(text, NAMES, None).tool == workflow, text


def test_arguments_are_validated_and_model_supplied_ids_ignored():
    assert planner.validated("compare_suppliers", {"item_name": " Rice ", "campus_id": 99, "user_id": 1, "role": "ADMIN"}) == {
        "item_name": "Rice"}
    assert planner.validated("create_stock_receipt_request", {"item_name": "Rice", "quantity": "-5", "unit_price": "abc"}) == {
        "item_name": "Rice"}
    assert planner.validated("get_purchase_summary", {"period": "since forever"}) == {}
    assert planner.validated("no_such_tool", {"x": 1}) == {}


def test_gemini_plans_with_names_only_and_failures_fall_back(client, db, market, agent_on, monkeypatch):
    seen = {}

    def fake(text, today, names, pending):
        seen.update(text=text, names=names, pending=pending)
        return "compare_suppliers", {"item_name": "Rice", "campus_id": 999}

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(planner, "llm_health", lambda force=False: {"state": "ready"})
    monkeypatch.setattr(planner, "gemini_plan", fake)
    act_as(client, market.manager)
    reply = ask(client, "best place to buy rice?")
    assert reply["answer"]["payload"]["reader"] == "gemini"
    assert "Grain Mart" in reply["answer"]["content"]
    assert set(seen["names"]) == {"items", "suppliers", "sessions"}
    assert all(isinstance(n, str) for group in seen["names"].values() for n in group)      # names only, no figures

    def broken(*_a):
        raise TimeoutError("offline")

    monkeypatch.setattr(planner, "gemini_plan", broken)
    fallback = ask(client, "Which supplier has the lowest rice price?")
    assert fallback["answer"]["payload"]["reader"] == "rules" and "Grain Mart" in fallback["answer"]["content"]


def test_health_reports_missing_or_unreachable_model_without_the_key(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    assert planner.llm_health()["state"] == "no_key"
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "secret-test-key")
    planner._health.clear()

    class Boom:
        def __init__(self, *a, **k):
            raise ConnectionError("down")

    import google.genai as genai
    monkeypatch.setattr(genai, "Client", Boom)
    health = planner.llm_health(force=True)
    assert health["state"] == "unavailable" and "secret-test-key" not in str(health)
    planner._health.clear()


# ---------------- answers from records ----------------

def test_supplier_comparison_normalises_units_and_flags_stale_prices(client, db, market, agent_on):
    act_as(client, market.manager)
    reply = ask(client, "Which supplier is best for purchasing rice?")
    table = next(b for b in reply["answer"]["payload"]["blocks"] if b["type"] == "table")
    rows = table["rows"]
    assert [r[0] for r in rows] == ["Grain Mart", "Supplier A", "Old Traders"]       # fresh by price, stale last
    assert rows[0][1] == "₹49.00" and rows[1][1] == "₹52.00" and rows[1][3] == "₹52.00" and rows[1][4] == "₹55.00"
    assert rows[2][6].startswith("Stale")
    assert "Grain Mart" in reply["answer"]["content"] and "nothing has been ordered" in reply["answer"]["content"]
    assert reply["proposals"] == [] and db.query(AgentProposal).count() == 0


def test_answers_come_from_records_and_say_when_data_is_missing(client, db, market, agent_on):
    act_as(client, market.manager)
    assert "No meal records" in ask(client, "What was today's lunch headcount?")["answer"]["content"]
    stock = ask(client, "What is our current rice stock?")
    assert "Rice: 0 kg on hand" in stock["answer"]["content"]
    spend = ask(client, "How much did we spend on purchases in the last 30 days?")
    assert "₹" in spend["answer"]["content"] and "bill(s)" in spend["answer"]["content"]
    assert "could not find" in ask(client, "Which supplier is best for saffron?")["answer"]["content"]


def test_tools_respect_roles_and_campus(client, db, market, agent_on):
    a, b = market, None
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "copilot.read")
    denied = ask(client, "Which supplier has the lowest rice price?")
    assert denied["answer"]["payload"]["status"] == "not_allowed"           # no purchase_bill.read
    grant(db, a.staff, a.admin, "purchase_bill.read")
    assert "Grain Mart" in ask(client, "Which supplier has the lowest rice price?")["answer"]["content"]
    from tests.test_operational_authority import world as _w  # noqa: F401
    other = db.query(User).filter(User.campus_id != a.campus.id, User.role == UserRole.ADMIN).first()
    act_as(client, other)
    reply = ask(client, "Which supplier has the lowest rice price?")
    assert "Grain Mart" not in reply["answer"]["content"]                    # campus B: its own Rice, no bills
    _ = b


# ---------------- approval-based stock receipt ----------------

def stock_of(db, a):
    db.expire_all()
    return sum((m.direction * Decimal(str(m.quantity)) for m in db.query(StockMovement).filter_by(item_id=a.item.id)), Decimal("0"))


def request_receipt(client, a, text="Add 400 kg of rice to stock"):
    first = ask(client, text)
    assert first["answer"]["payload"]["status"] == "needs_info"
    assert "Which supplier?" in first["answer"]["content"]
    assert {"Grain Mart", "Supplier A"} <= {c["label"] for c in first["answer"]["payload"]["choices"]}
    second = ask(client, "Grain Mart at ₹48 per kg, invoice GM-778", first["conversation_id"])
    assert second["answer"]["payload"]["status"] == "answered", second["answer"]["content"]
    [proposal] = second["proposals"]
    return proposal


def test_stock_receipt_changes_stock_only_on_approval_and_once(client, db, market, agent_on):
    a = market
    act_as(client, a.manager)
    before = stock_of(db, a)
    purchases = db.query(Purchase).count()
    proposal = request_receipt(client, a)
    assert proposal["status"] == "DRAFT" and proposal["action_type"] == "RECORD_STOCK_RECEIPT" and proposal["can_submit"]
    s = proposal["payload"]
    assert (s["item_name"], s["quantity"], s["unit"], s["supplier_name"], s["unit_rate"], s["total"], s["reference"]) == (
        "Rice", "400", "kg", "Grain Mart", "48.00", "19200.00", "GM-778")
    assert (s["current_stock"], s["expected_stock"]) == ("0", "400")
    assert stock_of(db, a) == before and db.query(Purchase).count() == purchases          # nothing yet
    assert client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}).status_code == 409   # a draft

    submitted = ok(client.post(f"{AGENT}/proposals/{proposal['id']}/submit"))
    assert submitted["status"] == "PENDING"
    assert db.query(Notification).filter_by(user_id=a.admin.id, title="Approval requested").count() == 1
    # 4 Dec 2026: the requester may approve their own request (not done here).
    assert ok(client.get(f"{AGENT}/proposals/{proposal['id']}"))["can_decide"] is True
    assert stock_of(db, a) == before

    act_as(client, a.admin)
    listed = ok(client.get(f"{AGENT}/proposals", params={"status": "PENDING"}))["items"]
    assert [p["id"] for p in listed] == [proposal["id"]] and listed[0]["can_decide"]
    done = ok(client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={"note": "Checked the bill"}))
    assert done["status"] == "EXECUTED" and done["result"]["entity"] == "PURCHASE"
    assert done["result"]["new_stock"] == "400"
    assert stock_of(db, a) == before + Decimal("400")
    bill_ = db.get(Purchase, done["result"]["id"])
    assert bill_.invoice_number == "GM-778" and bill_.supplier_id == a.grain_mart.id
    assert db.query(GoodsReceipt).filter_by(purchase_id=bill_.id, status="ACCEPTED").count() == 1
    assert client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}).status_code == 409   # never twice
    assert stock_of(db, a) == before + Decimal("400")
    detail = ok(client.get(f"{AGENT}/proposals/{proposal['id']}"))
    assert [h["action"] for h in detail["history"]] == ["REQUESTED", "SUBMIT", "APPROVE", "EXECUTED"]
    assert db.query(Notification).filter_by(user_id=a.manager.id, title="Request approved and carried out").count() == 1


def test_rejected_and_cancelled_requests_never_change_stock(client, db, market, agent_on):
    a = market
    act_as(client, a.manager)
    first = request_receipt(client, a)
    ok(client.post(f"{AGENT}/proposals/{first['id']}/submit"))
    act_as(client, a.admin)
    assert client.post(f"{AGENT}/proposals/{first['id']}/reject", json={"reason": "No"}).status_code == 422    # too short
    rejected = ok(client.post(f"{AGENT}/proposals/{first['id']}/reject", json={"reason": "Wrong supplier"}))
    assert rejected["status"] == "REJECTED"
    act_as(client, a.manager)
    second = request_receipt(client, a, "Add 50 kg of rice to stock")
    cancelled = ok(client.post(f"{AGENT}/proposals/{second['id']}/cancel", json={"note": "Not needed"}))
    assert cancelled["status"] == "CANCELLED"
    assert client.post(f"{AGENT}/proposals/{second['id']}/submit").status_code == 409
    assert stock_of(db, a) == Decimal("0") and db.query(Purchase).filter_by(invoice_number="GM-778").count() == 0
    actions = {r.action for r in db.query(AuditLog).filter_by(entity_type="AGENT_PROPOSAL")}
    assert {"SUBMIT", "REJECT", "CANCEL"} <= actions


def test_request_quantities_are_converted_and_bad_requests_refused(client, db, market, agent_on):
    a = market
    act_as(client, a.manager)
    reply = ask(client, "Add 5000 g of rice to stock from Grain Mart at 0.05 per g")
    assert len(reply["proposals"]) == 1, reply["answer"]["content"]
    [p] = reply["proposals"]
    assert (p["payload"]["quantity"], p["payload"]["unit"], p["payload"]["unit_rate"], p["payload"]["total"]) == ("5", "kg", "50.00", "250.00")
    refused = ask(client, "Add 10 kg of saffron to stock from Grain Mart at 400 per kg")
    assert refused["answer"]["payload"]["status"] == "error" and refused["proposals"] == []
    assert "Nothing was requested or changed" in refused["answer"]["content"]
    # Asking again does not queue a second identical draft.
    again = ask(client, "Add 5000 g of rice to stock from Grain Mart at 0.05 per g")
    assert again["proposals"][0]["id"] == p["id"]


def test_staff_need_purchase_or_receipt_rights_to_request(client, db, market, agent_on):
    a = market
    grant(db, a.staff, a.admin, "copilot.read")
    act_as(client, a.staff)
    assert ask(client, "Add 400 kg of rice to stock")["answer"]["payload"]["status"] == "not_allowed"
    grant(db, a.staff, a.admin, "goods_receipt.create")
    grant(db, a.staff, a.admin, "purchase_bill.read")
    proposal = request_receipt(client, a)
    ok(client.post(f"{AGENT}/proposals/{proposal['id']}/submit"))
    # Without purchase_bill.create this Staff member cannot decide it, even
    # their own request; the Kitchen Manager may.
    purchases = db.query(Purchase).count()
    assert client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}).status_code == 403
    assert db.query(Purchase).count() == purchases and stock_of(db, a) == Decimal("0")
    act_as(client, a.manager)
    assert ok(client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}))["status"] == "EXECUTED"


def test_approvals_work_while_the_assistant_is_off(client, db, market, agent_on, monkeypatch):
    a = market
    act_as(client, a.manager)
    proposal = request_receipt(client, a)
    ok(client.post(f"{AGENT}/proposals/{proposal['id']}/submit"))
    monkeypatch.setattr(settings, "AGENT_ENABLED", False)
    assert client.post(f"{AGENT}/messages", json={"text": "hello there"}).status_code == 503
    act_as(client, a.admin)
    assert ok(client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}))["status"] == "EXECUTED"


def test_other_campus_cannot_see_or_decide(client, db, market, agent_on):
    a = market
    act_as(client, a.manager)
    proposal = request_receipt(client, a)
    ok(client.post(f"{AGENT}/proposals/{proposal['id']}/submit"))
    other = db.query(User).filter(User.campus_id != a.campus.id, User.role == UserRole.ADMIN).first()
    act_as(client, other)
    assert ok(client.get(f"{AGENT}/proposals"))["items"] == []
    assert client.get(f"{AGENT}/proposals/{proposal['id']}").status_code == 404
    assert client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}).status_code == 404
    assert stock_of(db, a) == Decimal("0")


# ---------------- streaming ----------------

def test_stream_sends_plan_tools_text_and_the_saved_message(client, db, market, agent_on):
    act_as(client, market.manager)
    with client.stream("POST", f"{AGENT}/messages/stream", json={"text": "Which supplier has the lowest rice price?"}) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    events = [chunk.split("\n")[0].removeprefix("event: ") for chunk in body.strip().split("\n\n")]
    assert events[0] == "plan" and "tool" in events and "delta" in events and events[-1] == "done"
    assert '"compare_suppliers"' in body and "Grain Mart" in body
    assert client.post(f"{AGENT}/messages/stream", json={"text": "x"}).status_code == 422       # validated before streaming


_ = PASSWORD_HASH


# ---- Self-approval (owner decision 4 Dec 2026) ----

def approve_own(client, db, a, who, text):
    """`who` requests, submits and approves their own stock receipt."""
    act_as(client, who)
    before, purchases = stock_of(db, a), db.query(Purchase).count()
    first = ask(client, text)
    [proposal] = first["proposals"]
    assert proposal["status"] == "DRAFT", first["answer"]["content"]
    submitted = ok(client.post(f"{AGENT}/proposals/{proposal['id']}/submit"))
    assert submitted["status"] == "PENDING" and submitted["can_decide"] and submitted["mine"]
    assert db.query(Notification).filter_by(user_id=who.id, title="Approval requested").count() == 0   # not told about own
    done = ok(client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={"note": "Received"}))
    assert done["status"] == "EXECUTED" and done["decided_by_name"] == who.full_name
    qty = Decimal(done["payload"]["quantity"])
    assert stock_of(db, a) == before + qty and db.query(Purchase).count() == purchases + 1
    # Never twice, by anyone.
    assert client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}).status_code == 409
    act_as(client, a.admin)
    assert client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}).status_code == 409
    assert stock_of(db, a) == before + qty and db.query(Purchase).count() == purchases + 1
    audit = db.query(AuditLog).filter_by(entity_type="AGENT_PROPOSAL", entity_id=proposal["id"]).all()
    assert {(r.action, r.user_id) for r in audit} >= {("SUBMIT", who.id), ("APPROVE", who.id), ("EXECUTED", who.id)}
    act_as(client, who)
    history = ok(client.get(f"{AGENT}/proposals/{proposal['id']}"))["history"]
    assert [h["action"] for h in history] == ["REQUESTED", "SUBMIT", "APPROVE", "EXECUTED"]
    return proposal


@pytest.mark.parametrize("role", ["admin", "manager"])
def test_admin_and_kitchen_manager_approve_their_own_stock_receipt(client, db, market, agent_on, role):
    a = market
    approve_own(client, db, a, getattr(a, role), "Add 40 kg of rice to stock from Grain Mart at 48 per kg")


def test_authorised_staff_approve_their_own_stock_receipt(client, db, market, agent_on):
    a = market
    for code in ("copilot.read", "purchase_bill.create", "purchase_bill.read", "goods_receipt.create"):
        grant(db, a.staff, a.admin, code)
    approve_own(client, db, a, a.staff, "Add 25 kg of rice to stock from Grain Mart at 50 per kg")


def test_unauthorised_people_cannot_approve_a_stock_receipt(client, db, market, agent_on, monkeypatch):
    a = market
    # Staff holding only purchase_bill.create (no goods_receipt.create or
    # inventory.create) may request but not approve, as on the purchase screen.
    for code in ("copilot.read", "purchase_bill.create", "purchase_bill.read"):
        grant(db, a.staff, a.admin, code)
    act_as(client, a.staff)
    purchases = db.query(Purchase).count()
    [proposal] = ask(client, "Add 30 kg of rice to stock from Grain Mart at 48 per kg")["proposals"]
    submitted = ok(client.post(f"{AGENT}/proposals/{proposal['id']}/submit"))
    assert submitted["status"] == "PENDING" and submitted["can_decide"] is False
    assert db.query(Notification).filter_by(user_id=a.manager.id, title="Approval requested").count() == 1
    assert client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}).status_code == 403
    assert client.post(f"{AGENT}/proposals/{proposal['id']}/reject", json={"reason": "Not mine to decide"}).status_code == 403
    # Another campus's Admin cannot see or decide it.
    other = db.query(User).filter(User.campus_id != a.campus.id, User.role == UserRole.ADMIN).first()
    act_as(client, other)
    assert client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}).status_code == 404
    # A Kitchen Manager who lost purchase_bill.create cannot approve either
    # (checked now, not when the request was made).
    import app.agent.executor as ex
    real = ex.user_has_permission
    monkeypatch.setattr(ex, "user_has_permission", lambda db_, user, code: False if (
        user.id == a.manager.id and code == "purchase_bill.create") else real(db_, user, code))
    act_as(client, a.manager)
    assert client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}).status_code == 403
    monkeypatch.setattr(ex, "user_has_permission", real)
    assert stock_of(db, a) == Decimal("0") and db.query(Purchase).count() == purchases
    act_as(client, a.manager)
    assert ok(client.post(f"{AGENT}/proposals/{proposal['id']}/approve", json={}))["status"] == "EXECUTED"
    assert stock_of(db, a) == Decimal("30")
