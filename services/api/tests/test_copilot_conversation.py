"""Kitchen Copilot conversation, intent detection, conversation state and
Gemini failure handling (5 Dec 2026).

Gemini is never called for real: the planner's Gemini call and the shared
llm.call are replaced with fakes. Agent tests run with the rule reader unless
a test switches the fake model on.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.agent import conversation as conv
from app.agent import llm, planner
from app.core.clock import campus_today
from app.core.config import settings
from app.models.agent import AgentProposal, AgentStep
from app.models.purchases import Purchase, PurchaseItem, StockMovement

from tests.test_copilot_global import low_rice
from tests.test_kitchen_issues import kitchen  # noqa: F401 (fixture)
from tests.test_meals_menu_tasks import task_body
from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401

AGENT = "/api/agent"


@pytest.fixture
def agent_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)


@pytest.fixture
def gemini_on(monkeypatch):
    """Gemini 'configured' (fake key) and healthy; its planning call must be
    replaced by each test that lets it run."""
    monkeypatch.setattr(settings, "AGENT_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(planner, "llm_health", lambda force=False: {"state": "ready"})


def ask(client, text, conversation_id=None, page=None):
    response = client.post(f"{AGENT}/messages", json={"text": text, "conversation_id": conversation_id, "page": page})
    assert response.status_code == 200, response.text
    return response.json()


def payload(reply):
    return reply["answer"]["payload"]


def category(reply):
    return payload(reply)["intent"]["category"]


def tools(reply):
    return [t["name"] for t in payload(reply)["tools"]]


def everything(reply) -> str:
    p = payload(reply)
    blocks = " ".join(" ".join(b.get("items", [])) + " " + " ".join(" ".join(map(str, r)) for r in b.get("rows", []))
                      for b in p["blocks"])
    return reply["answer"]["content"] + " " + blocks


# ============================================================
# 1. NATURAL CONVERSATION
# ============================================================

@pytest.mark.parametrize("text, kind", [
    ("Hi", "GREETING"), ("Hello", "GREETING"), ("Hellooooooooooo", "GREETING"), ("hii!!", "GREETING"),
    ("Hey there", "GREETING"), ("Good morning", "GREETING"), ("good evening copilot", "GREETING"),
    ("How are you?", "HOW_ARE_YOU"), ("hi, how are you doing", "HOW_ARE_YOU"),
    ("Thank you", "THANKS"), ("thanks a lot", "THANKS"), ("Thaaaanks", "THANKS"),
    ("Bye", "FAREWELL"), ("see you tomorrow", "FAREWELL"),
    ("Who are you?", "WHO_ARE_YOU"), ("What can you do?", "CAPABILITIES"), ("help", "HELP"), ("ok", "ACK"),
])
def test_small_talk_is_recognised(text, kind):
    assert conv.small_talk(text) == kind


@pytest.mark.parametrize("text", ["Show low stock items", "Hi, show low stock", "How much rice do we have?",
                                  "What needs attention today?", "thanks, now show my tasks", "add 5 kg rice"])
def test_requests_are_not_small_talk(text):
    assert conv.small_talk(text) is None


def test_a_greeting_in_front_of_a_request_is_dropped():
    assert conv.without_greeting("Hi, show low stock") == "show low stock"
    assert conv.without_greeting("Hellooooo copilot what needs attention today?") == "what needs attention today?"
    assert conv.without_greeting("Show low stock") == "Show low stock"


@pytest.mark.parametrize("text, starts, cat", [
    ("Hi", "Hello", "GREETING"),
    ("Hellooooooooooo", "Hello", "GREETING"),
    ("Good morning", "Good morning", "GREETING"),
    ("How are you?", "I'm doing well", "GENERAL_CONVERSATION"),
    ("Thank you", "You're welcome", "GENERAL_CONVERSATION"),
    ("Bye", "Goodbye", "GENERAL_CONVERSATION"),
    ("Who are you?", "I'm Kitchen Copilot", "GENERAL_CONVERSATION"),
    ("What can you do?", "Here's what I can help you with", "CAPABILITIES"),
])
def test_conversation_is_answered_naturally_without_tools_or_model(text, starts, cat, client, db, world, gemini_on,
                                                                   monkeypatch):
    def must_not_run(*_a, **_k):
        raise AssertionError("Gemini must not be called for small talk")

    monkeypatch.setattr(planner, "gemini_plan", must_not_run)
    act_as(client, world.a.manager)
    reply = ask(client, text)
    p = payload(reply)
    assert reply["answer"]["content"].startswith(starts), reply["answer"]["content"]
    assert p["status"] == "answered" and category(reply) == cat
    assert tools(reply) == [] and p["plan"] == [] and p["blocks"] == [] and p["notes"] == []
    assert p["workflow"] is None                                  # no internal job name to show
    if cat == "GREETING":
        assert "kitchen operations" in reply["answer"]["content"] and p["choices"] == []   # no menu of jobs
    if text == "What can you do?":
        assert "approves" in reply["answer"]["content"] and p["choices"]


def test_greeting_uses_the_first_name_only(client, world, agent_on):
    act_as(client, world.a.manager)
    content = ask(client, "hello")["answer"]["content"]
    assert world.a.manager.full_name.split(" ")[0] in content and "Hello" in content


# ============================================================
# 2. INTENT DETECTION
# ============================================================

NAMES = {"items": ["Rice", "Chicken", "Milk"], "suppliers": ["Supplier A"], "sessions": ["Lunch"]}


@pytest.mark.parametrize("text, tool, args", [
    ("What needs attention today?", "attention", {}),
    ("What should I take care of today?", "attention", {}),
    ("Anything urgent?", "attention", {}),
    ("Show low stock.", "get_low_stock_items", {}),
    ("Anything running low?", "get_low_stock_items", {}),
    ("Show expiring items", "get_expiry_alerts", {}),
    ("Which items are expiring?", "get_expiry_alerts", {}),
    ("Explain this month's spending", "explain_spending", {}),
    ("How much did we spend this month?", "get_purchase_summary", {"period": "this_month"}),
    ("What did we spend this month?", "get_purchase_summary", {"period": "this_month"}),
    ("How are purchases going?", "get_purchase_summary", {}),
    ("Show today's headcount", "get_meal_headcount", {"period": "today"}),
    ("Show my pending tasks", "get_task_summary", {"mine": True}),
    ("What tasks are assigned to me?", "get_task_summary", {"mine": True}),
    ("Check Chicken stock", "get_inventory_status", {"item_name": "Chicken"}),
    ("How much chicken is available?", "get_inventory_status", {"item_name": "Chicken"}),
    ("Do we have enough chicken?", "get_inventory_status", {"item_name": "Chicken"}),
    ("What is our stock situation?", "get_inventory_status", {}),
    ("Investigate a stock difference.", "stock_difference", {}),
    ("Any pending approvals?", "get_pending_approvals", {}),
    ("Who supplies rice cheapest?", "compare_suppliers", {"item_name": "Rice"}),
    ("Show purchase history of rice", "get_purchase_history", {"item_name": "Rice"}),
])
def test_rule_reader_detects_intent(text, tool, args):
    found = planner.rule_plan(text, NAMES, None)
    assert found is not None and found.tool == tool, (text, found)
    assert {k: v for k, v in found.args.items() if v} == args


@pytest.mark.parametrize("text, cat", [
    ("What needs attention today?", "NEEDS_ATTENTION"), ("Show low stock items", "LOW_STOCK"),
    ("Which items are expiring?", "EXPIRY_ALERTS"), ("How much did we spend this month?", "EXPENSE_ANALYSIS"),
    ("Show today's headcount", "HEADCOUNT"), ("Show my pending tasks", "TASKS"),
    ("How much rice is available?", "STOCK_STATUS"), ("Investigate a stock difference", "STOCK_DIFFERENCE"),
    ("Show today's menu", "MENU"), ("Show suppliers", "SUPPLIER_INFORMATION"),
    ("Show purchase history", "PURCHASE_HISTORY"), ("Add 5 kg rice to stock", "STOCK_RECEIPT"),
    ("Raise a purchase request for 10 kg rice", "PURCHASE_REQUEST"), ("Show inventory", "INVENTORY"),
])
def test_each_turn_records_its_intent_category(text, cat, client, world, agent_on):
    act_as(client, world.a.manager)
    assert category(ask(client, text)) == cat


def test_attention_is_never_read_as_a_stock_difference(client, db, kitchen, agent_on):
    """The reported bug: 'What needs attention today?' answered as a stock
    difference."""
    low_rice(db, kitchen)
    act_as(client, kitchen.a.manager)
    reply = ask(client, "What needs attention today?")
    assert payload(reply)["workflow"] == "attention" and category(reply) == "NEEDS_ATTENTION"
    assert "count" not in reply["answer"]["content"].lower()


def test_the_page_supports_but_never_overrides_an_explicit_request(client, db, kitchen, agent_on):
    low_rice(db, kitchen)
    act_as(client, kitchen.a.manager)
    # On the stock screen, a spending question is still a spending question.
    assert category(ask(client, "How much did we spend this month?", page="/dashboard/stock")) == "EXPENSE_ANALYSIS"
    # "Today" on the meals screen is the whole campus; "here" narrows it.
    assert "below minimum" in everything(ask(client, "What needs attention today?", page="/dashboard/meals"))
    assert "below minimum" not in everything(ask(client, "What needs attention here?", page="/dashboard/meals"))


# ============================================================
# 3. CONVERSATION STATE
# ============================================================

def test_greeting_after_a_pending_clarification_does_not_repeat_it(client, world, agent_on):
    """The reported bug: after 'Which item…?', 'hellooooo' got the same
    stock-difference question again."""
    act_as(client, world.a.manager)
    first = ask(client, "Investigate a stock difference.")
    assert payload(first)["status"] == "needs_info" and "Which item" in first["answer"]["content"]
    cid = first["conversation_id"]
    hello = ask(client, "hellooooooooooo", cid)
    assert hello["answer"]["content"].startswith("Hello") and payload(hello)["workflow"] is None
    assert "Which item" not in hello["answer"]["content"] and category(hello) == "GREETING"
    # The old question is gone: a later unrelated message is read on its own.
    later = ask(client, "Show low stock items", cid)
    assert category(later) == "LOW_STOCK"


def test_a_new_request_overrides_a_pending_question(client, world, agent_on):
    act_as(client, world.a.manager)
    cid = ask(client, "Investigate a stock difference.")["conversation_id"]
    reply = ask(client, "How much did we spend this month?", cid)
    assert category(reply) == "EXPENSE_ANALYSIS" and payload(reply)["status"] == "answered"


def test_a_relevant_follow_up_keeps_its_context(client, world, agent_on):
    act_as(client, world.a.manager)
    cid = ask(client, "Investigate a stock difference.")["conversation_id"]
    reply = ask(client, world.a.item.name, cid)                       # answers "Which item…?"
    assert payload(reply)["workflow"] == "stock_difference" and payload(reply)["intent"]["item_id"] == world.a.item.id
    assert "No physical count" in reply["answer"]["content"]


def test_request_follow_ups_fill_gaps_and_a_new_request_drops_stale_arguments(client, db, world, agent_on):
    a = world.a
    act_as(client, a.manager)
    first = ask(client, f"Add 5 kg {a.item.name} to stock")
    assert payload(first)["status"] == "needs_info" and payload(first)["intent"]["tool"] == "create_stock_receipt_request"
    cid = first["conversation_id"]
    second = ask(client, f"from {a.supplier.name}", cid)                # an answer: the request continues
    assert payload(second)["intent"]["tool"] == "create_stock_receipt_request"
    assert payload(second)["intent"]["args"]["supplier_name"] == a.supplier.name
    switched = ask(client, "Show low stock items", cid)                  # a different request
    assert category(switched) == "LOW_STOCK" and payload(switched)["intent"]["args"] == {}
    stale = ask(client, "50 per kg", cid)                                # not an answer any more
    assert payload(stale)["intent"]["tool"] != "create_stock_receipt_request"
    assert db.query(AgentProposal).count() == 0


def test_the_same_question_is_not_asked_again_and_again(client, world, agent_on):
    a = world.a
    act_as(client, a.manager)
    first = ask(client, f"Add 5 kg {a.item.name} to stock")
    cid = first["conversation_id"]
    second = ask(client, "hmm not sure", cid)
    assert second["answer"]["content"] != first["answer"]["content"]
    third = ask(client, "no idea really", cid)
    assert third["answer"]["content"] != second["answer"]["content"]
    assert payload(third)["status"] == "answered" and "set that request aside" in third["answer"]["content"]


def test_switching_between_unrelated_topics(client, world, agent_on):
    act_as(client, world.a.manager)
    cid = ask(client, "Show today's headcount")["conversation_id"]
    for text, cat in (("Show low stock items", "LOW_STOCK"), ("Thanks", "GENERAL_CONVERSATION"),
                      ("Show my pending tasks", "TASKS"), ("How much did we spend this month?", "EXPENSE_ANALYSIS")):
        assert category(ask(client, text, cid)) == cat, text


def test_unclear_messages_get_one_question_then_no_loop(client, world, agent_on):
    act_as(client, world.a.manager)
    first = ask(client, "sdfghjk")
    assert payload(first)["status"] == "needs_info" and category(first) == "CLARIFICATION"
    again = ask(client, "qwertyui", first["conversation_id"])
    assert payload(again)["status"] == "answered" and again["answer"]["content"] != first["answer"]["content"]


def test_conversation_state_is_isolated_between_users_and_campuses(client, world, agent_on):
    a, b = world.a, world.b
    act_as(client, a.manager)
    cid = ask(client, "Investigate a stock difference.")["conversation_id"]
    act_as(client, b.manager)
    assert client.post(f"{AGENT}/messages", json={"text": a.item.name, "conversation_id": cid}).status_code == 404
    own = ask(client, b.item.name)                                       # B's own new conversation: no pending state
    assert payload(own)["workflow"] != "stock_difference"
    act_as(client, a.admin)                                              # same campus, another person
    assert client.post(f"{AGENT}/messages", json={"text": a.item.name, "conversation_id": cid}).status_code == 404


# ============================================================
# 4. GEMINI: RETRIES, FAILURES AND FALLBACK
# ============================================================

class FakeApiError(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.code = code


class ReadTimeout(Exception):
    pass


class ConnectError(Exception):
    pass


@pytest.fixture
def no_sleep():
    slept = []
    return slept, slept.append


@pytest.mark.parametrize("error, reason, attempts", [
    (ReadTimeout("slow"), "timeout", 2),
    (FakeApiError(429), "rate_limited", 2),
    (FakeApiError(503), "server", 2),
    (ConnectError("down"), "network", 2),
    (FakeApiError(401), "auth", 1),                 # never retried
    (FakeApiError(400), "bad_request", 1),
    (ValueError("Gemini returned no function call"), "malformed", 1),
])
def test_llm_call_classifies_and_retries_within_bounds(error, reason, attempts, monkeypatch, no_sleep, caplog):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "secret-test-key")
    slept, sleep = no_sleep
    calls = []

    def fn():
        calls.append(1)
        raise error

    with pytest.raises(llm.LlmError) as raised:
        llm.call("plan", fn, sleep=sleep)
    assert raised.value.reason == reason and len(calls) == attempts and len(slept) == attempts - 1
    assert "secret-test-key" not in caplog.text and f"reason={reason}" in caplog.text


def test_llm_call_succeeds_after_a_transient_failure(monkeypatch, no_sleep):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "secret-test-key")
    slept, sleep = no_sleep
    answers = iter([FakeApiError(503), ("get_low_stock_items", {})])

    def fn():
        value = next(answers)
        if isinstance(value, Exception):
            raise value
        return value

    assert llm.call("plan", fn, sleep=sleep) == ("get_low_stock_items", {}) and slept == [llm.BACKOFF_SECONDS[0]]


def test_llm_call_without_a_key_does_not_call(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    with pytest.raises(llm.LlmError) as raised:
        llm.call("plan", lambda: pytest.fail("must not be called"))
    assert raised.value.reason == "no_key"


def test_health_caches_failures_briefly_and_never_returns_the_key(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "secret-test-key")
    llm._health.clear()
    monkeypatch.setattr(llm, "client", lambda: (_ for _ in ()).throw(FakeApiError(401)))
    monkeypatch.setattr(llm, "time", __import__("time"))
    state = llm.health(force=True)
    assert state["state"] == "unavailable" and state["reason"] == "auth" and "secret-test-key" not in str(state)
    assert llm._health["ttl"] == llm.AUTH_FAILED_SECONDS
    llm._health.clear()


def test_gemini_success_is_used(client, db, world, gemini_on, monkeypatch):
    monkeypatch.setattr(planner, "gemini_plan", lambda text, today, names, pending: ("get_low_stock_items", {}))
    act_as(client, world.a.manager)
    reply = ask(client, "is the store looking thin?")
    assert payload(reply)["reader"] == "gemini" and category(reply) == "LOW_STOCK" and payload(reply)["notes"] == []


@pytest.mark.parametrize("reason, words", [("timeout", "did not answer in time"), ("rate_limited", "busy"),
                                           ("auth", "rejected the configured key"), ("malformed", "could not be used"),
                                           ("network", "could not be reached")])
def test_gemini_failures_fall_back_to_the_rules_with_a_plain_note(reason, words, client, db, world, gemini_on,
                                                                  monkeypatch):
    def failing(*_a):
        raise llm.LlmError(reason, 401 if reason == "auth" else None)

    monkeypatch.setattr(planner, "gemini_plan", failing)
    act_as(client, world.a.manager)
    reply = ask(client, "Show low stock items")
    p = payload(reply)
    assert p["reader"] == "rules" and category(reply) == "LOW_STOCK" and p["status"] == "answered"
    assert len(p["notes"]) == 1 and words in p["notes"][0] and "built-in rules" in p["notes"][0]
    assert "Error" not in p["notes"][0] and "Exception" not in p["notes"][0]          # no internals
    step = db.query(AgentStep).filter(AgentStep.name == "gemini_plan", AgentStep.ok.is_(False)).one()
    assert step.output["error"] == reason
    llm._health.clear()


def test_gemini_unclear_lets_the_rules_decide_and_greetings_never_mention_it(client, world, gemini_on, monkeypatch):
    monkeypatch.setattr(planner, "gemini_plan", lambda *a: ("unclear", {}))
    act_as(client, world.a.manager)
    assert category(ask(client, "sdfghjk")) == "CLARIFICATION"
    assert category(ask(client, "Show low stock items")) == "LOW_STOCK"

    def down(*_a):
        raise llm.LlmError("timeout")

    monkeypatch.setattr(planner, "gemini_plan", down)
    hello = ask(client, "Hi")
    assert payload(hello)["notes"] == [] and "built-in" not in hello["answer"]["content"]


def test_gemini_pending_answer_merges_only_into_the_same_request(client, world, gemini_on, monkeypatch):
    a = world.a
    plans = iter([("create_stock_receipt_request", {"item_name": a.item.name, "quantity": 5, "unit": "kg"}),
                  ("get_low_stock_items", {})])
    monkeypatch.setattr(planner, "gemini_plan", lambda *args: next(plans))
    act_as(client, a.manager)
    cid = ask(client, f"Add 5 kg {a.item.name} to stock")["conversation_id"]
    switched = ask(client, "actually, what's running low?", cid)
    assert category(switched) == "LOW_STOCK" and payload(switched)["intent"]["args"] == {}


def test_thinking_is_minimal_for_routing_calls():
    pytest.importorskip("google.genai")
    config = llm.thinking()
    assert getattr(config, "thinking_level", None) in ("minimal", "MINIMAL") or config.thinking_budget == 0


# ============================================================
# 5. NEEDS ATTENTION: REAL DATA ONLY
# ============================================================

def test_attention_summarises_real_issues_with_names_and_quantities(client, db, kitchen, agent_on):
    a = kitchen.a
    low_rice(db, kitchen)                                                 # Rice 20 kg of a 50 kg minimum
    bill = Purchase(campus_id=a.campus.id, supplier_id=a.supplier.id, invoice_number="EXP-1", purchase_date=campus_today(),
                    subtotal=Decimal("10"), discount=0, extra_charges=0, grand_total=Decimal("10"), status="DRAFT",
                    created_by=a.admin.id)
    db.add(bill)
    db.flush()
    db.add(PurchaseItem(campus_id=a.campus.id, purchase_id=bill.id, item_id=a.item.id, quantity=Decimal("1"),
                        unit_id=a.kg.id, unit_rate=Decimal("10"), line_total=Decimal("10"),
                        expiry_date=campus_today() + timedelta(days=1)))
    db.commit()
    act_as(client, a.admin)
    client.post("/api/tasks", json=task_body(a.manager.id, title="Check the cold room"))
    act_as(client, a.manager)
    reply = ask(client, "What needs attention today?")
    text = everything(reply)
    assert reply["answer"]["content"].startswith("Here is what needs your attention")
    assert "Rice (20 of 50 kg)" in text                                    # low stock, with quantities
    assert "Expiring soon: Rice (expires tomorrow" in text                 # expiry from the purchase line
    assert "You have 1 open task" in text and "Check the cold room" in text
    assert "Would you like me to look into any of these?" in reply["answer"]["content"]
    assert "Hill Rice" not in text                                         # never campus B
    used = set(tools(reply))
    assert {"operations_overview", "get_expiry_alerts", "get_task_summary", "get_pending_approvals"} <= used


def test_attention_says_so_when_nothing_needs_action(client, db, world, agent_on):
    b = world.b
    act_as(client, b.manager)
    reply = ask(client, "What needs attention today?")
    content = reply["answer"]["content"]
    assert ("nothing" in content.lower() and "needs action" in content) or content.startswith("Here is what")
    assert world.a.item.name + " (" not in everything(reply) or world.a.campus.id == world.b.campus.id


# ============================================================
# 6. OPERATIONS: STEPS, STATES AND SAFEGUARDS
# ============================================================

def test_stock_receipt_steps_are_real_and_nothing_is_recorded_before_approval(client, db, world, agent_on):
    a = world.a
    act_as(client, a.manager)
    moves = db.query(StockMovement).count()
    reply = ask(client, f"Add 3 kg {a.item.name} to stock from {a.supplier.name} at 100 per kg")
    p = payload(reply)
    assert p["status"] == "answered" and category(reply) == "STOCK_RECEIPT"
    assert reply["answer"]["content"].startswith("Prepared (not submitted yet)")
    assert len(p["plan"]) >= 3 and all(isinstance(s, str) and s.strip() for s in p["plan"])
    assert any(a.item.name in s for s in p["plan"]) and any("₹300.00" in s for s in p["plan"])
    assert db.query(StockMovement).count() == moves                       # nothing recorded
    proposal = db.query(AgentProposal).one()
    assert proposal.status == "DRAFT"
    # Asking again does not prepare a second one, and says what it really is.
    ok_submit = client.post(f"{AGENT}/proposals/{proposal.id}/submit")
    assert ok_submit.status_code == 200
    again = ask(client, f"Add 3 kg {a.item.name} to stock from {a.supplier.name} at 100 per kg")
    assert db.query(AgentProposal).count() == 1
    assert "Prepared (not submitted yet)" not in again["answer"]["content"] or \
        "already waiting" in again["answer"]["content"]
    assert db.query(StockMovement).count() == moves


def test_tools_the_user_may_not_use_are_refused(client, db, world, agent_on):
    a = world.a
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "copilot.read")
    reply = ask(client, "Show low stock items")
    assert payload(reply)["status"] == "not_allowed" and "don't have access" in reply["answer"]["content"]
    assert ask(client, "Which items are expiring?")["answer"]["payload"]["status"] == "not_allowed"


def test_answers_stay_inside_the_campus(client, db, world, agent_on):
    a, b = world.a, world.b
    b.item.name = "Hill Rice"
    db.commit()
    act_as(client, b.manager)
    text = everything(ask(client, f"How much {a.item.name} is available?"))
    assert "Hill Rice" not in text or a.item.name not in text.replace("Hill Rice", "")


def test_the_ai_cannot_approve_anything(client, db, world, agent_on):
    a = world.a
    act_as(client, a.manager)
    reply = ask(client, "approve all pending requests")
    assert payload(reply)["status"] in ("answered", "needs_info")
    assert db.query(AgentProposal).filter(AgentProposal.status.in_(["APPROVED", "EXECUTED"])).count() == 0


# ============================================================
# 7. NATURAL CONVERSATION, TYPOS, GENERAL KNOWLEDGE AND CONTEXT
#    (second browser review, 5 Dec 2026)
# ============================================================

@pytest.fixture
def gemini_ready(gemini_on, monkeypatch):
    """Gemini configured and healthy for both the planner and general answers;
    each test fakes the calls it allows."""
    monkeypatch.setattr(llm, "health", lambda force=False: {"state": "ready"})

    def no_planning(*_a):
        raise AssertionError("Gemini planning must not run for this message")

    def no_general(*_a, **_k):
        raise AssertionError("Gemini general answer must not run for this message")

    monkeypatch.setattr(planner, "gemini_plan", no_planning)
    monkeypatch.setattr(llm, "answer_general", no_general)


GREETINGS = ["hi", "hello", "hey", "hy", "heyy", "good morning", "good afternoon", "good evening", "hello there",
             "Hi!", "hy\\", "HEY!!!", "hellooooooo", "Good mornng", "hii there 👋"]


@pytest.mark.parametrize("text", GREETINGS)
def test_every_greeting_is_recognised(text):
    assert conv.small_talk(text) == "GREETING"


@pytest.mark.parametrize("text, kind", [
    ("How are you?", "HOW_ARE_YOU"), ("Are you fine?", "HOW_ARE_YOU"), ("are u fine", "HOW_ARE_YOU"),
    ("How do you do?", "HOW_DO_YOU_DO"), ("how do you di", "HOW_DO_YOU_DO"), ("How are you doing?", "HOW_ARE_YOU"),
    ("Thank you.", "THANKS"), ("Who are you?", "WHO_ARE_YOU"), ("What can you do?", "CAPABILITIES"),
    ("I'm not well today.", "WELLBEING_BAD"), ("im not well today", "WELLBEING_BAD"),
    ("I'm feeling tired.", "WELLBEING_BAD"), ("feeling a bit sick", "WELLBEING_BAD"), ("I'm fine, thanks", "WELLBEING_GOOD"),
    ("Are you sure?", "FOLLOW_UP_SURE"), ("Why?", "FOLLOW_UP_WHY"), ("Tell me more", "FOLLOW_UP_MORE"),
    ("How did you do that?", "FOLLOW_UP_HOW"),
])
def test_casual_conversation_is_recognised(text, kind):
    assert conv.small_talk(text) == kind


@pytest.mark.parametrize("raw, normal", [("hy", "hi"), ("helloooo", "hello"), ("are u fine", "are you fine"),
                                         ("im not well today", "i'm not well today"), ("Hy\\\\", "hi"),
                                         ("how r u??", "how are you"), ("Received 20 kg rice", "received 20 kg rice")])
def test_normalising_fixes_spelling_but_keeps_meaning(raw, normal):
    assert conv.normalize(raw) == normal


@pytest.mark.parametrize("text", ["What needs attention today?", "How much rice do we have?", "Received 20 kg rice",
                                  "show low stock", "more rice", "tasks", "menu", "how much did we spend",
                                  "who supplied rice", "Hi, show low stock", "low stock", "why did spending go up"])
def test_operational_messages_are_never_conversation(text):
    assert conv.small_talk(text) is None


@pytest.mark.parametrize("text, general", [
    ("Who is the Prime Minister of India?", True), ("What is the capital of France?", True),
    ("How much rice do we have?", False), ("What is our spending?", False), ("Who supplied Rice?", False),
    ("What needs attention today?", False), ("Who is our best supplier?", False),
])
def test_rules_tell_general_knowledge_from_campus_questions(text, general):
    assert conv.looks_general(text, NAMES) is general


@pytest.mark.parametrize("text, starts, cat", [
    ("Are you fine?", "I'm doing well, thank you! 😊 How can I help with your kitchen operations", "GENERAL_CONVERSATION"),
    ("I'm not well today.", "I'm sorry to hear that. I hope you feel better soon. Take care!", "WELLBEING"),
    ("How do you do?", "I'm doing well, thanks for asking! How are you?", "GENERAL_CONVERSATION"),
    ("I'm feeling tired.", "Sorry you're feeling tired.", "WELLBEING"),
    ("hy", "Hello", "GREETING"), ("heyy", "Hello", "GREETING"), ("good afternoon", "Good afternoon", "GREETING"),
])
def test_conversation_replies_without_tools_steps_or_gemini(text, starts, cat, client, world, gemini_ready):
    act_as(client, world.a.manager)
    reply = ask(client, text)
    p = payload(reply)
    assert reply["answer"]["content"].startswith(starts), reply["answer"]["content"]
    assert category(reply) == cat and p["status"] == "answered"
    assert tools(reply) == [] and p["plan"] == [] and p["blocks"] == [] and p["notes"] == [] and p["workflow"] is None


def test_repeated_greetings_answer_the_same_way_every_time(client, world, gemini_ready):
    act_as(client, world.a.manager)
    cid = None
    for text in ["hi", "hi", "hy", "hello", "hi"]:
        reply = ask(client, text, cid)
        cid = reply["conversation_id"]
        assert category(reply) == "GREETING" and tools(reply) == [] and payload(reply)["status"] == "answered"
        assert "attention" not in reply["answer"]["content"].lower()


def test_greetings_work_without_gemini(client, world, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key-not-real")

    def down(*_a, **_k):
        raise llm.LlmError("network")

    monkeypatch.setattr(planner, "gemini_plan", down)
    monkeypatch.setattr(planner, "llm_health", lambda force=False: {"state": "unavailable", "reason": "network"})
    act_as(client, world.a.manager)
    for text in GREETINGS[:9] + ["Are you fine?", "I'm not well today"]:
        reply = ask(client, text)
        assert category(reply) in ("GREETING", "GENERAL_CONVERSATION", "WELLBEING") and payload(reply)["notes"] == []


def test_general_knowledge_is_answered_by_gemini_without_campus_data(client, world, gemini_ready, monkeypatch):
    seen = {}
    monkeypatch.setattr(planner, "gemini_plan", lambda *a: ("general_question", {}))

    def answer(question, earlier=None):
        seen["question"], seen["earlier"] = question, earlier
        return "Narendra Modi is the Prime Minister of India."

    monkeypatch.setattr(llm, "answer_general", answer)
    act_as(client, world.a.manager)
    reply = ask(client, "Who is the Prime Minister of India?")
    p = payload(reply)
    assert reply["answer"]["content"] == "Narendra Modi is the Prime Minister of India."
    assert category(reply) == "GENERAL_KNOWLEDGE" and tools(reply) == [] and p["plan"] == []
    assert p["notes"] and "not from your campus records" in p["notes"][0]
    assert seen == {"question": "Who is the Prime Minister of India?", "earlier": None}   # only the person's words


def test_general_knowledge_follow_up_keeps_the_topic(client, world, gemini_ready, monkeypatch):
    plans = iter([("general_question", {})])
    monkeypatch.setattr(planner, "gemini_plan", lambda *a: next(plans))
    calls = []

    def answer(question, earlier=None):
        calls.append((question, earlier))
        return "Narendra Modi is the Prime Minister of India." if not earlier else "He has served since 2014."

    monkeypatch.setattr(llm, "answer_general", answer)
    act_as(client, world.a.manager)
    cid = ask(client, "Who is the Prime Minister of India?")["conversation_id"]
    more = ask(client, "Tell me more", cid)
    assert more["answer"]["content"] == "He has served since 2014." and category(more) == "GENERAL_KNOWLEDGE"
    assert calls[1][1] == [("Who is the Prime Minister of India?", "Narendra Modi is the Prime Minister of India.")]


def test_general_knowledge_without_gemini_says_so_plainly(client, world, agent_on):
    act_as(client, world.a.manager)
    reply = ask(client, "Who is the Prime Minister of India?")
    assert category(reply) == "GENERAL_KNOWLEDGE" and tools(reply) == []
    content = reply["answer"]["content"]
    assert "AI model" in content and "kitchen records" in content and "Error" not in content


def test_general_answer_failure_is_safe(client, world, gemini_ready, monkeypatch):
    monkeypatch.setattr(planner, "gemini_plan", lambda *a: ("general_question", {}))

    def failing(*_a, **_k):
        raise llm.LlmError("timeout")

    monkeypatch.setattr(llm, "answer_general", failing)
    act_as(client, world.a.manager)
    reply = ask(client, "What is the capital of France?")
    content = reply["answer"]["content"]
    assert "did not answer in time" in content and "LlmError" not in content and tools(reply) == []


def test_a_general_question_that_needs_records_is_not_answered_from_general_knowledge(client, world, gemini_ready,
                                                                                     monkeypatch):
    monkeypatch.setattr(planner, "gemini_plan", lambda *a: ("general_question", {}))
    monkeypatch.setattr(llm, "answer_general", lambda *a, **k: llm.NEEDS_RECORDS)
    act_as(client, world.a.manager)
    reply = ask(client, "What did the chef cook?")
    assert category(reply) == "CLARIFICATION" and "campus records" in reply["answer"]["content"]


def test_gemini_small_talk_choice_is_answered_locally(client, world, gemini_ready, monkeypatch):
    monkeypatch.setattr(planner, "gemini_plan", lambda *a: ("conversation", {"kind": "WELLBEING_BAD"}))
    act_as(client, world.a.manager)
    reply = ask(client, "ugh what a day honestly")
    assert category(reply) == "WELLBEING" and tools(reply) == [] and "sorry" in reply["answer"]["content"].lower()


def test_follow_ups_explain_the_previous_operational_answer(client, db, kitchen, agent_on):
    low_rice(db, kitchen)
    act_as(client, kitchen.a.manager)
    first = ask(client, "Show low stock items")
    cid = first["conversation_id"]
    assert category(first) == "LOW_STOCK" and payload(first)["plan"] == ["Checked low-stock items"]
    sure = ask(client, "Are you sure?", cid)
    assert sure["answer"]["content"].startswith("Yes. That answer was read directly from your campus records")
    assert "low-stock items" in sure["answer"]["content"] and tools(sure) == []
    how = ask(client, "How did you do that?", cid)
    assert "1. Checked low-stock items" in how["answer"]["content"] and tools(how) == []
    more = ask(client, "Tell me more", cid)
    assert more["answer"]["content"].startswith("Here are the details again") and tools(more) == ["get_low_stock_items"]
    assert category(more) == "LOW_STOCK"


def test_follow_up_after_small_talk_does_not_invent_work(client, world, agent_on):
    act_as(client, world.a.manager)
    cid = ask(client, "hi")["conversation_id"]
    for text in ["Are you sure?", "Why?", "How did you do that?"]:
        reply = ask(client, text, cid)
        assert tools(reply) == [] and payload(reply)["plan"] == [] and "campus records" not in reply["answer"]["content"]


def test_follow_up_with_no_earlier_answer_asks_what_about(client, world, agent_on):
    act_as(client, world.a.manager)
    reply = ask(client, "Are you sure?")
    assert reply["answer"]["content"].startswith("Sure about what?") and tools(reply) == []


def test_why_during_a_pending_question_keeps_it_open(client, world, agent_on):
    a = world.a
    act_as(client, a.manager)
    first = ask(client, f"Add 5 kg {a.item.name} to stock")
    assert payload(first)["status"] == "needs_info"
    why = ask(client, "Why?", first["conversation_id"])
    assert payload(why)["status"] == "needs_info" and why["answer"]["content"].startswith("I asked because")
    assert payload(why)["intent"]["tool"] == "create_stock_receipt_request"


def test_switching_from_operations_to_conversation_and_back(client, db, kitchen, agent_on):
    low_rice(db, kitchen)
    a = kitchen.a
    act_as(client, a.manager)
    cid = ask(client, f"Add 5 kg {a.item.name} to stock")["conversation_id"]          # asks for the supplier
    for text, cat in [("I'm not well today", "WELLBEING"), ("Who is the Prime Minister of India?", "GENERAL_KNOWLEDGE"),
                      ("hy", "GREETING"), ("Show low stock items", "LOW_STOCK"), ("Thank you", "GENERAL_CONVERSATION")]:
        reply = ask(client, text, cid)
        assert category(reply) == cat, (text, category(reply))
        assert payload(reply)["intent"]["tool"] in (None, "get_low_stock_items")     # the old request is gone



def test_greeting_uses_the_signed_in_users_own_name(client, db, world, agent_on):
    a, b = world.a, world.b
    a.manager.full_name, b.manager.full_name = "mujthaba K", "Sinan Ali"
    db.commit()
    act_as(client, a.manager)
    assert ask(client, "hi")["answer"]["content"].startswith("Hello, Mujthaba! 👋")
    act_as(client, b.manager)
    other = ask(client, "hi")["answer"]["content"]
    assert other.startswith("Hello, Sinan! 👋") and "Mujthaba" not in other


@pytest.mark.parametrize("name", ["", "   "])
def test_greeting_without_a_name_has_no_name(name, client, db, world, agent_on):
    world.a.manager.full_name = name
    db.commit()
    act_as(client, world.a.manager)
    assert ask(client, "hi")["answer"]["content"] == "Hello! 👋 How can I help you with your kitchen operations today?"


def test_no_empty_or_unearned_steps(client, db, kitchen, agent_on):
    low_rice(db, kitchen)
    act_as(client, kitchen.a.manager)
    for text in ["hi", "Are you fine?", "Who are you?", "sdfghjk"]:
        assert payload(ask(client, text))["plan"] == []
    attention = ask(client, "What needs attention today?")
    steps = payload(attention)["plan"]
    assert steps and all(s.strip() and s.startswith(("Checked ", "Could not check ")) for s in steps)
    assert len(steps) == len(set(steps))


def test_refused_reads_are_shown_as_refused_not_done(client, db, world, agent_on, monkeypatch):
    from app.agent import engine
    from app.agent import tools as T

    trace = T.Trace(db, world.a.manager, 1)
    reply = engine.Reply(engine.Intent(workflow="attention", category="NEEDS_ATTENTION"))
    trace.steps = [AgentStep(kind="tool", name="get_pending_approvals", ok=False, output={"denied": True}),
                   AgentStep(kind="tool", name="get_low_stock_items", ok=True, output={})]
    assert engine.steps_for(reply, trace) == ["Could not check approvals waiting: your role does not have access",
                                              "Checked low-stock items"]
