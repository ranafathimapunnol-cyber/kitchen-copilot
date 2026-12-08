"""Kitchen Copilot hardening (1 Dec 2026): conversation ownership, rate
limiting, proposal execution guards (campus, role, expiry, stale payload),
and turns that survive internal errors without losing the question."""

from datetime import datetime, timedelta, timezone

import pytest

from app.agent import engine, executor
from app.core.config import settings
from app.models import AuditLog
from app.models.agent import AgentConversation, AgentMessage, AgentProposal
from app.models.purchases import PurchaseOrder

from tests.test_operational_authority import act_as, client, db, world  # noqa: F401

AGENT = "/api/agent"


@pytest.fixture
def agent_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)


def conversation(db, user, title="Earlier chat"):
    c = AgentConversation(campus_id=user.campus_id, user_id=user.id, title=title)
    db.add(c)
    db.flush()
    return c


def proposal(db, user, payload, created_at=None, action="CREATE_PURCHASE_ORDER_DRAFT", permission="purchase_order.create"):
    c = conversation(db, user)
    p = AgentProposal(campus_id=user.campus_id, conversation_id=c.id, workflow="plan_procure", action_type=action,
                      title="Order rice", rationale="test", payload=payload, required_permission=permission,
                      status="PENDING", created_by=user.id, result={},
                      created_at=created_at or datetime.now(timezone.utc))
    db.add(p)
    db.commit()
    return p


def order_payload(a):
    return {"supplier_id": a.supplier.id, "order_date": datetime.now(timezone.utc).date().isoformat(),
            "items": [{"item_id": a.item.id, "quantity": "2", "unit_id": a.kg.id}]}


def test_ai_disabled_refuses_everything_but_status(client, world, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_ENABLED", False)
    act_as(client, world.a.manager)
    assert client.get(f"{AGENT}/status").json()["enabled"] is False
    for method, path in (("get", "/conversations"), ("post", "/messages"), ("post", "/messages/stream")):
        response = getattr(client, method)(f"{AGENT}{path}", **({"json": {"text": "hello there"}} if method == "post" else {}))
        assert response.status_code == 503, path
    # 4 Dec 2026: requests already waiting can still be reviewed and decided.
    assert client.get(f"{AGENT}/proposals").status_code == 200


def test_conversations_belong_to_their_owner(client, db, world, agent_on):
    a, b = world.a, world.b
    mine = conversation(db, a.manager, "Manager chat")
    db.commit()
    act_as(client, a.admin)                                    # same campus, other person
    assert client.get(f"{AGENT}/conversations/{mine.id}").status_code == 404
    assert client.get(f"{AGENT}/conversations/{mine.id}/trace").status_code == 404
    assert client.post(f"{AGENT}/messages", json={"text": "what needs attention", "conversation_id": mine.id}).status_code == 404
    assert all(c["id"] != mine.id for c in client.get(f"{AGENT}/conversations").json()["items"])
    act_as(client, b.admin)                                    # other campus
    assert client.get(f"{AGENT}/conversations/{mine.id}").status_code == 404
    act_as(client, a.manager)
    assert client.get(f"{AGENT}/conversations/{mine.id}").status_code == 200


def test_messages_are_rate_limited(client, db, world, agent_on):
    a = world.a
    c = conversation(db, a.manager)
    for i in range(30):
        db.add(AgentMessage(conversation_id=c.id, campus_id=a.campus.id, role="user", content=f"q{i}", payload={}))
    db.commit()
    act_as(client, a.manager)
    response = client.post(f"{AGENT}/messages", json={"text": "what needs attention today"})
    assert response.status_code == 429
    act_as(client, a.admin)                                    # the limit is per person
    assert client.post(f"{AGENT}/messages", json={"text": "what needs attention today"}).status_code == 200


def test_unauthorized_and_cross_campus_proposals_are_not_executed(client, db, world, agent_on):
    a, b = world.a, world.b
    p = proposal(db, a.manager, order_payload(a))
    act_as(client, b.admin)                                    # other campus: not found
    assert client.post(f"{AGENT}/proposals/{p.id}/approve", json={}).status_code == 404
    assert client.post(f"{AGENT}/proposals/{p.id}/reject", json={"reason": "not mine"}).status_code == 404
    act_as(client, a.staff)                                    # no copilot.read
    assert client.post(f"{AGENT}/proposals/{p.id}/approve", json={}).status_code == 403
    db.refresh(p)
    assert p.status == "PENDING" and db.query(PurchaseOrder).count() == 0


def test_expired_proposal_cannot_be_executed(client, db, world, agent_on):
    a = world.a
    old = datetime.now(timezone.utc) - timedelta(hours=settings.AGENT_PROPOSAL_TTL_HOURS + 1)
    p = proposal(db, a.manager, order_payload(a), created_at=old)
    act_as(client, a.manager)
    listed = client.get(f"{AGENT}/proposals").json()["items"]
    assert next(i for i in listed if i["id"] == p.id)["status"] == "EXPIRED"
    response = client.post(f"{AGENT}/proposals/{p.id}/approve", json={})
    assert response.status_code == 409 and "expired" in response.text
    db.refresh(p)
    assert p.status == "EXPIRED" and db.query(PurchaseOrder).count() == 0
    assert client.post(f"{AGENT}/proposals/{p.id}/reject", json={"reason": "too late"}).status_code == 409


def test_stale_payload_fails_safely_and_rolls_back(client, db, world, agent_on):
    a = world.a
    p = proposal(db, a.manager, {"supplier_id": a.supplier.id})          # items missing
    act_as(client, a.manager)
    response = client.post(f"{AGENT}/proposals/{p.id}/approve", json={"note": "go"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "FAILED" and "no longer valid" in body["error"]
    assert "KeyError" not in body["error"] and "items" not in body["error"]          # no internal detail
    db.expire_all()
    assert db.query(PurchaseOrder).count() == 0
    assert db.get(AgentProposal, p.id).status == "FAILED"
    assert db.query(AuditLog).filter_by(entity_type="AGENT_PROPOSAL", action="EXECUTION_FAILED").count() == 1
    assert client.post(f"{AGENT}/proposals/{p.id}/approve", json={}).status_code == 409   # never retried silently


def test_valid_proposal_executes_once(client, db, world, agent_on):
    a = world.a
    p = proposal(db, a.manager, order_payload(a))
    act_as(client, a.manager)
    done = client.post(f"{AGENT}/proposals/{p.id}/approve", json={}).json()
    assert done["status"] == "EXECUTED" and db.query(PurchaseOrder).count() == 1
    assert client.post(f"{AGENT}/proposals/{p.id}/approve", json={}).status_code == 409
    assert db.query(PurchaseOrder).count() == 1


def test_internal_error_in_a_turn_keeps_the_question_and_writes_nothing_else(client, db, world, agent_on, monkeypatch):
    def broken(trace, reply, page):
        trace.record("tool", "half_done", {}, {})
        raise RuntimeError("database went away")

    monkeypatch.setattr(engine, "attention", broken)
    act_as(client, world.a.manager)
    response = client.post(f"{AGENT}/messages", json={"text": "what needs attention today"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer"]["payload"]["status"] == "error" and "internal error" in body["answer"]["content"]
    assert "database went away" not in body["answer"]["content"] and body["proposals"] == []
    roles = [m.role for m in db.query(AgentMessage).filter_by(conversation_id=body["conversation_id"]).order_by(AgentMessage.id)]
    assert roles == ["user", "assistant"]


def test_gemini_failure_falls_back_to_rules(client, db, world, monkeypatch):
    from app.agent import planner

    monkeypatch.setattr(settings, "AGENT_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(planner, "llm_health", lambda force=False: {"state": "ready"})

    def down(*_args, **_kwargs):
        raise TimeoutError("model timed out")

    monkeypatch.setattr(planner, "gemini_plan", down)
    act_as(client, world.a.manager)
    body = client.post(f"{AGENT}/messages", json={"text": "what needs attention today"}).json()
    assert body["answer"]["payload"]["status"] != "error"
    assert any("built-in rules" in n for n in body["answer"]["payload"]["notes"])


def test_executor_never_lets_staff_decide_planner_actions(db, world):
    p = proposal(db, world.a.manager, {"x": 1}, action="CREATE_MEAL_PLAN_DRAFT", permission="meal_plan.create")
    assert executor.can_decide(db, world.a.staff, p) is False
