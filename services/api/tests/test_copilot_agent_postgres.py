"""Kitchen Copilot stock receipt requests on PostgreSQL (4 Dec 2026): four
approvers pressing Approve at once execute the request exactly once."""

from datetime import timezone
from decimal import Decimal

from app.core.config import settings
from app.core.security import hash_password
from app.models import User, UserRole
from app.models.agent import AgentConversation, AgentProposal
from app.models.purchases import Purchase, StockMovement

from tests.test_concurrency_postgres import pg_world  # noqa: F401 (fixture)
from tests.test_stock_ledger_postgres import engine_factory, parallel_clients, race  # noqa: F401 (fixtures)

_ = timezone


def test_stock_receipt_approved_from_several_sessions_executes_once(db, pg_world, parallel_clients, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "AGENT_ENABLED", False)          # approvals work with the assistant off
    w = pg_world
    requester = User(campus_id=w["campus_id"], full_name="Requesting Manager", email="req.km@test.com",
                     password_hash=hash_password("Start-Pass-123"), role=UserRole.KITCHEN_MANAGER, is_active=True)
    db.add(requester)
    db.flush()
    conversation = AgentConversation(campus_id=w["campus_id"], user_id=requester.id, title="Receive rice")
    db.add(conversation)
    db.flush()
    proposal = AgentProposal(
        campus_id=w["campus_id"], conversation_id=conversation.id, workflow="stock_receipt", action_type="RECORD_STOCK_RECEIPT",
        title="Receive 400 kg of Rice", rationale="test", status="PENDING", required_permission="purchase_bill.create",
        created_by=requester.id, result={},
        payload={"item_id": w["rice"].id, "item_name": "Rice", "supplier_id": w["supplier"].id, "supplier_name": "Rice Traders",
                 "quantity": "400", "unit_id": w["kg"].id, "unit": "kg", "unit_rate": "48.00", "total": "19200.00",
                 "reference": "RT-1", "requested_quantity": "400", "requested_unit": "kg"})
    db.add(proposal)
    db.commit()
    proposal_id, rice_id = proposal.id, w["rice"].id

    statuses = race(parallel_clients, [lambda c: c.post(f"/api/agent/proposals/{proposal_id}/approve", json={})] * 4)

    assert sorted(statuses) == [200, 409, 409, 409], statuses
    db.expire_all()
    assert db.get(AgentProposal, proposal_id).status == "EXECUTED"
    assert db.query(Purchase).filter_by(campus_id=w["campus_id"], invoice_number="RT-1").count() == 1
    moved = sum(m.direction * Decimal(str(m.quantity)) for m in db.query(StockMovement).filter_by(item_id=rice_id))
    assert moved == Decimal("400")
