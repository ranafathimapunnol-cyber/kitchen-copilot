"""Row locking and transactions on PostgreSQL (kitchen_copilot_test_db, the
shared tests/conftest.py fixtures), with real concurrent requests:

- an alert email sent from several sessions at once goes out exactly once;
- two deliveries of one pending run (evaluation and a manual send) send once;
- concurrent rule evaluations never create duplicate unresolved alerts;
- a Kitchen Copilot proposal approved from several sessions executes once;
- the per-person Copilot rate limit holds under concurrent messages.
"""

import threading
import time
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.core.clock import campus_today
from app.core.config import settings
from app.models import Category, Item, Supplier, Unit
from app.models.agent import AgentConversation, AgentMessage, AgentProposal
from app.models.kitchen_ops import Alert, AlertActionRun, AlertRule
from app.models.purchases import PurchaseOrder
from app.services import alerts as alert_service

from tests.test_stock_ledger_postgres import engine_factory, parallel_clients, race  # noqa: F401 (fixtures)


@pytest.fixture
def pg_world(db, setup_data):
    campus_id = setup_data["campus"].id
    kg = Unit(campus_id=campus_id, name="Kilogram", symbol="kg", dimension="weight")
    category = Category(campus_id=campus_id, name="Grains")
    supplier = Supplier(campus_id=campus_id, name="Rice Traders", is_active=True)
    db.add_all([kg, category, supplier])
    db.flush()
    rice = Item(campus_id=campus_id, name="Rice", category_id=category.id, standard_unit_id=kg.id, minimum_stock=Decimal("5"))
    db.add(rice)
    db.commit()
    return {"campus_id": campus_id, "user": setup_data["user"], "kg": kg, "supplier": supplier, "rice": rice}


def failed_email_run(db, w):
    rule = AlertRule(campus_id=w["campus_id"], name="Low rice", condition_type="LOW_STOCK", severity="HIGH",
                     is_enabled=True, send_email=True, notify_managers=False, notify_in_app=False,
                     recipient_user_ids=[w["user"].id], created_by=w["user"].id)
    db.add(rule)
    db.flush()
    alert = Alert(campus_id=w["campus_id"], rule_id=rule.id, subject_key=f"item:{w['rice'].id}", title="Low stock: Rice",
                  message="Rice is low.", severity="HIGH", status="OPEN", context={})
    db.add(alert)
    db.flush()
    run = AlertActionRun(campus_id=w["campus_id"], alert_id=alert.id, action_type="EMAIL", channel="EMAIL",
                         recipient_user_id=w["user"].id, recipient_email=w["user"].email, status="FAILED",
                         error="SMTP delivery failed (timeout).", attempts=1)
    db.add(run)
    db.commit()
    return run


def slow_counter(monkeypatch):
    sent = []
    lock = threading.Lock()

    def send(to, subject, body, html=None):
        time.sleep(0.3)                      # hold the row lock long enough for the others to queue
        with lock:
            sent.append(to)

    monkeypatch.setattr(alert_service, "send_email", send)
    return sent


def test_email_retried_from_several_sessions_is_sent_once(db, pg_world, parallel_clients, monkeypatch):
    run_id = failed_email_run(db, pg_world).id          # read before the threads start
    email = pg_world["user"].email
    sent = slow_counter(monkeypatch)

    statuses = race(parallel_clients, [lambda c: c.post(f"/api/alerts/actions/{run_id}/retry")] * 4)

    assert statuses == [200, 409, 409, 409], statuses
    assert sent == [email]
    db.expire_all()
    stored = db.get(AlertActionRun, run_id)
    assert (stored.status, stored.attempts) == ("SENT", 2)


def test_two_deliveries_of_one_pending_run_send_once(db, pg_world, engine_factory, monkeypatch):
    run = failed_email_run(db, pg_world)
    run.status = "PENDING"
    db.commit()
    run_id = run.id                                     # read before the threads start
    sent = slow_counter(monkeypatch)
    barrier = threading.Barrier(2)

    def deliver():
        session = engine_factory()
        try:
            barrier.wait()
            alert_service.deliver_email(session, session.get(AlertActionRun, run_id))
        finally:
            session.close()

    threads = [threading.Thread(target=deliver) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert len(sent) == 1
    db.expire_all()
    assert db.get(AlertActionRun, run_id).status == "SENT"


def test_concurrent_evaluations_create_one_alert_per_subject(db, pg_world, parallel_clients, monkeypatch):
    monkeypatch.setattr(alert_service, "send_email", lambda *a, **k: None)
    # LOW_STOCK with a threshold needs stock above zero: 2 kg, limit 3 kg.
    response = parallel_clients[0].post("/api/stock/openings", json={
        "effective_date": campus_today().isoformat(), "lines": [{"item_id": pg_world["rice"].id, "quantity": "2"}]})
    assert response.status_code == 201, response.text
    db.add(AlertRule(campus_id=pg_world["campus_id"], name="Rice at or below 3", condition_type="LOW_STOCK",
                     threshold=Decimal("3"), item_id=pg_world["rice"].id, severity="MEDIUM", is_enabled=True,
                     send_email=False, notify_managers=False, notify_in_app=True,
                     recipient_user_ids=[pg_world["user"].id], created_by=pg_world["user"].id))
    db.commit()

    statuses = race(parallel_clients, [lambda c: c.post("/api/alerts/evaluate")] * 4)

    assert statuses == [200] * 4, statuses
    db.expire_all()
    alerts = db.query(Alert).filter_by(campus_id=pg_world["campus_id"]).all()
    assert len(alerts) == 1 and alerts[0].subject_key == f"item:{pg_world['rice'].id}"
    assert db.query(AlertActionRun).filter_by(alert_id=alerts[0].id).count() == 1     # one notification, not four


def test_proposal_approved_from_several_sessions_executes_once(db, pg_world, parallel_clients, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    user = pg_world["user"]
    conversation = AgentConversation(campus_id=pg_world["campus_id"], user_id=user.id, title="Order rice")
    db.add(conversation)
    db.flush()
    proposal = AgentProposal(
        campus_id=pg_world["campus_id"], conversation_id=conversation.id, workflow="plan_procure",
        action_type="CREATE_PURCHASE_ORDER_DRAFT", title="Order rice", rationale="test", status="PENDING",
        required_permission="purchase_order.create", created_by=user.id, result={},
        payload={"supplier_id": pg_world["supplier"].id, "order_date": campus_today().isoformat(),
                 "items": [{"item_id": pg_world["rice"].id, "quantity": "5", "unit_id": pg_world["kg"].id}]})
    db.add(proposal)
    db.commit()
    proposal_id = proposal.id                           # read before the threads start

    statuses = race(parallel_clients, [lambda c: c.post(f"/api/agent/proposals/{proposal_id}/approve", json={})] * 4)

    assert statuses == [200, 409, 409, 409], statuses
    db.expire_all()
    assert db.get(AgentProposal, proposal_id).status == "EXECUTED"
    assert db.query(PurchaseOrder).filter_by(campus_id=pg_world["campus_id"]).count() == 1


def test_copilot_rate_limit_holds_under_concurrent_messages(db, pg_world, parallel_clients, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    user = pg_world["user"]
    conversation = AgentConversation(campus_id=pg_world["campus_id"], user_id=user.id, title="Busy")
    db.add(conversation)
    db.flush()
    for i in range(29):                                   # one message left in the 10-minute window
        db.add(AgentMessage(conversation_id=conversation.id, campus_id=pg_world["campus_id"], role="user",
                            content=f"q{i}", payload={}, created_at=datetime.now(timezone.utc)))
    db.commit()

    statuses = race(parallel_clients,
                    [lambda c: c.post("/api/agent/messages", json={"text": "what needs attention today"})] * 4)

    assert statuses == [200, 429, 429, 429], statuses
    db.expire_all()
    assert db.query(AgentMessage).filter_by(role="user").count() == 30
