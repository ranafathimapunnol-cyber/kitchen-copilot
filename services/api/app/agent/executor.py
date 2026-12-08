"""Human approval and execution of agent proposals (Stage 12, ADR-010).

Interim in-process form of the Actions boundary (ADR-005 names a separate
Flask Actions service; see docs). The contract is the same:
1. load the proposal within the approver's campus and lock it;
2. it must be PENDING and not expired (idempotent: a second approval is
   refused, so there is never a duplicate business effect);
3. re-check the approver's role and permission now, not when proposed;
4. execute only through the existing application function for that action
   (which validates, writes its own audit row and commits);
5. record the decision and result on the proposal plus an audit row.

The approver is always a person; the agent never approves.

Since 4 Dec 2026 requests the agent prepares start as DRAFT; the requester
submits them (PENDING) and an authorised person decides. Statuses:
DRAFT -> PENDING -> APPROVED -> EXECUTED | FAILED, or REJECTED, CANCELLED,
EXPIRED. A stock receipt (RECORD_STOCK_RECEIPT) is re-validated at approval:
item, unit, supplier and invoice reference.

Owner decision 4 Dec 2026: the requester may approve their own stock receipt
when they hold the rights to record it (no separate approver). Deciding a
stock receipt needs exactly what recording the purchase directly needs:
purchase_bill.create plus goods_receipt.create or inventory.create (Admin,
Kitchen Manager, or Staff granted them).
"""

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import user_has_permission
from app.api.routes.master_data import record_audit
from app.core.config import settings
from app.models.agent import AgentProposal
from app.models.user import User, UserRole

logger = logging.getLogger(__name__)
PLANNERS = (UserRole.ADMIN, UserRole.KITCHEN_MANAGER)
ACTION_ROLES = {
    "RECORD_STOCK_RECEIPT": (UserRole.ADMIN, UserRole.KITCHEN_MANAGER, UserRole.STAFF),
    "CREATE_PURCHASE_ORDER_DRAFT": (UserRole.ADMIN, UserRole.KITCHEN_MANAGER, UserRole.STAFF),
    "RAISE_STOCK_ADJUSTMENT_REQUEST": PLANNERS,
}


def expired(p: AgentProposal) -> bool:
    created = p.created_at if p.created_at.tzinfo else p.created_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - created > timedelta(hours=settings.AGENT_PROPOSAL_TTL_HOURS)


# Besides the proposal's required permission, the rights the application
# route itself checks (simple purchase: needs("purchase_bill.create",
# any_of=("goods_receipt.create", "inventory.create"))), because the executor
# calls that function directly.
ALSO_ONE_OF = {"RECORD_STOCK_RECEIPT": ("goods_receipt.create", "inventory.create")}


def can_decide(db: Session, user: User, p: AgentProposal) -> bool:
    """Role and permissions, checked now; the requester included."""
    if user.campus_id != p.campus_id or not user.is_active:
        return False
    if user.role not in ACTION_ROLES.get(p.action_type, ()) or not user_has_permission(db, user, p.required_permission):
        return False
    extra = ALSO_ONE_OF.get(p.action_type)
    return not extra or any(user_has_permission(db, user, code) for code in extra)


def notify(db: Session, campus_id: int, user_ids, title: str, body: str) -> None:
    from app.models.kitchen_ops import Notification

    now = datetime.now(timezone.utc)
    for uid in sorted(set(user_ids)):
        db.add(Notification(campus_id=campus_id, user_id=uid, title=title[:200], body=body[:2000],
                            link="/dashboard/approvals", created_at=now))


def approvers(db: Session, p: AgentProposal) -> list[int]:
    roles = ACTION_ROLES.get(p.action_type, ())
    people = db.query(User).filter(User.campus_id == p.campus_id, User.is_active.is_(True), User.role.in_(roles)).all()
    return [u.id for u in people if can_decide(db, u, p)]


def own_request(db: Session, user: User, proposal_id: int) -> AgentProposal:
    p = (db.query(AgentProposal).filter(AgentProposal.id == proposal_id, AgentProposal.campus_id == user.campus_id,
                                        AgentProposal.created_by == user.id).with_for_update().first())
    if not p:
        raise HTTPException(status_code=404, detail="Request not found")
    return p


def submit(db: Session, user: User, proposal_id: int) -> AgentProposal:
    """The requester sends a DRAFT for approval."""
    p = own_request(db, user, proposal_id)
    if p.status != "DRAFT":
        raise HTTPException(status_code=409, detail=f"This request is already {p.status.lower()}.")
    if expired(p):
        raise HTTPException(status_code=409, detail="This draft is too old. Ask Kitchen Copilot to prepare it again.")
    who = approvers(db, p)
    if not who:
        raise HTTPException(status_code=409, detail="Nobody on this campus can approve this request yet.")
    p.status = "PENDING"
    record_audit(db, user, "SUBMIT", "AGENT_PROPOSAL", p.id, {"action": p.action_type, "title": p.title})
    others = [uid for uid in who if uid != user.id]
    if others:
        notify(db, p.campus_id, others, "Approval requested", f"{user.full_name} asks for approval: {p.title}")
    db.commit()
    return p


def cancel(db: Session, user: User, proposal_id: int, reason: str | None) -> AgentProposal:
    p = own_request(db, user, proposal_id)
    if p.status not in ("DRAFT", "PENDING"):
        raise HTTPException(status_code=409, detail=f"This request is already {p.status.lower()}.")
    p.status, p.decided_by, p.decided_at, p.decision_note = "CANCELLED", user.id, datetime.now(timezone.utc), reason
    record_audit(db, user, "CANCEL", "AGENT_PROPOSAL", p.id, {"action": p.action_type, "reason": reason})
    db.commit()
    return p


def load(db: Session, user: User, proposal_id: int) -> AgentProposal:
    p = (db.query(AgentProposal).filter(AgentProposal.id == proposal_id, AgentProposal.campus_id == user.campus_id)
         .with_for_update().first())
    if not p:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if p.status == "PENDING" and expired(p):
        p.status = "EXPIRED"
        db.commit()
    if p.status == "DRAFT":
        raise HTTPException(status_code=409, detail="This request has not been submitted for approval yet.")
    if p.status != "PENDING":
        raise HTTPException(status_code=409, detail=f"This proposal is already {p.status.lower()}.")
    if not can_decide(db, user, p):
        raise HTTPException(status_code=403, detail="You are not authorised to decide this proposal.")
    return p


def execute(db: Session, user: User, p: AgentProposal) -> dict:
    data = p.payload
    if p.action_type == "RECORD_STOCK_RECEIPT":
        return record_stock_receipt(db, user, {**data, "request_id": p.id})
    if p.action_type == "CREATE_PURCHASE_ORDER_DRAFT":
        from app.api.routes.purchase_orders import OrderInput, OrderLineInput, create_order
        payload = OrderInput(supplier_id=data["supplier_id"], order_date=data["order_date"],
                             expected_date=data.get("expected_date"), remarks=data.get("remarks"),
                             items=[OrderLineInput(item_id=i["item_id"], quantity=Decimal(i["quantity"]),
                                                   unit_id=i["unit_id"]) for i in data["items"]])
        order = create_order(payload=payload, db=db, user=user)
        return {"entity": "PURCHASE_ORDER", "id": order["id"], "number": order["order_number"],
                "href": f"/dashboard/purchase-orders/{order['id']}"}
    if p.action_type == "RAISE_STOCK_ADJUSTMENT_REQUEST":
        from app.api.routes.kitchen import Reason
        from app.api.routes.stock_counts import raise_adjustment
        result = raise_adjustment(count_id=data["count_id"], line_id=data["line_id"],
                                  payload=Reason(reason=data["reason"]), db=db, user=user)
        adjustment_id = result.get("id")
        return {"entity": "STOCK_ADJUSTMENT", "id": adjustment_id, "number": data.get("count_number"),
                "href": f"/dashboard/stock-adjustments/{adjustment_id}" if adjustment_id else "/dashboard/stock-counts"}
    raise HTTPException(status_code=422, detail="Unknown action")


def approve(db: Session, user: User, proposal_id: int, note: str | None) -> AgentProposal:
    p = load(db, user, proposal_id)
    now = datetime.now(timezone.utc)
    p.status, p.decided_by, p.decided_at, p.decision_note = "APPROVED", user.id, now, note
    record_audit(db, user, "APPROVE", "AGENT_PROPOSAL", p.id, {"action": p.action_type, "title": p.title,
                                                               "note": note})
    db.flush()
    proposal_id = p.id
    try:
        # The application function validates, writes its audit row and commits
        # (the approval above commits with it).
        result = execute(db, user, p)
    except Exception as exc:  # noqa: BLE001 - any failure is recorded; nothing half-done stays
        db.rollback()
        if isinstance(exc, HTTPException):
            error = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        else:
            # A stale or malformed payload (validation, missing key) or a
            # database error: record a safe message, keep the detail in the log.
            logger.exception("Agent proposal %s could not be executed", proposal_id)
            error = ("The proposal could not be carried out because its data is no longer valid. "
                     "Ask Kitchen Copilot again to prepare a fresh proposal.")
        p = db.query(AgentProposal).filter(AgentProposal.id == proposal_id).with_for_update().one()
        p.status, p.decided_by, p.decided_at, p.decision_note = "FAILED", user.id, now, note
        p.error = error[:1000]
        record_audit(db, user, "EXECUTION_FAILED", "AGENT_PROPOSAL", p.id, {"action": p.action_type, "error": p.error})
        notify(db, p.campus_id, [p.created_by], "Request could not be carried out", f"{p.title}: {p.error}")
        db.commit()
        return p
    p = db.query(AgentProposal).filter(AgentProposal.id == proposal_id).with_for_update().one()
    p.status, p.result = "EXECUTED", result
    record_audit(db, user, "EXECUTED", "AGENT_PROPOSAL", p.id, {"action": p.action_type, "result": result})
    if p.created_by != user.id:
        notify(db, p.campus_id, [p.created_by], "Request approved and carried out", f"{p.title} (approved by {user.full_name}).")
    db.commit()
    return p


def reject(db: Session, user: User, proposal_id: int, reason: str) -> AgentProposal:
    p = load(db, user, proposal_id)
    p.status, p.decided_by, p.decided_at, p.decision_note = "REJECTED", user.id, datetime.now(timezone.utc), reason
    record_audit(db, user, "REJECT", "AGENT_PROPOSAL", p.id, {"action": p.action_type, "reason": reason})
    if p.created_by != user.id:
        notify(db, p.campus_id, [p.created_by], "Request rejected", f"{p.title}: {reason}")
    db.commit()
    return p


def record_stock_receipt(db: Session, user: User, data: dict) -> dict:
    """Runs the existing simple purchase (bill + accepted receipt + stock
    movements, one transaction) after re-checking everything the request
    was based on. Nothing else ever changes stock for the agent."""
    from app.api.routes.simple_ops import PurchaseLineIn, RecordPurchase, record_purchase
    from app.core.clock import campus_today
    from app.models.master_data import Item, Supplier
    from app.services.operations import _balances

    item = db.query(Item).filter(Item.id == data["item_id"], Item.campus_id == user.campus_id).first()
    if not item or not item.is_active or (item.item_kind or "RAW") == "OUTSOURCED":
        raise HTTPException(status_code=422, detail="The item is no longer an active stocked item of this campus.")
    if item.standard_unit_id != data["unit_id"]:
        raise HTTPException(status_code=422, detail="The item's unit has changed since the request; prepare it again.")
    supplier = db.query(Supplier).filter(Supplier.id == data["supplier_id"], Supplier.campus_id == user.campus_id).first()
    if not supplier or not getattr(supplier, "is_active", True):
        raise HTTPException(status_code=422, detail="The supplier is no longer active.")
    quantity = Decimal(data["quantity"])
    if quantity <= 0:
        raise HTTPException(status_code=422, detail="The quantity must be more than zero.")
    payload = RecordPurchase(supplier_id=supplier.id, purchase_date=campus_today(), invoice_number=data.get("reference"),
                             notes=f"Stock receipt requested through Kitchen Copilot (request #{data.get('request_id', '?')}).",
                             lines=[PurchaseLineIn(item_id=item.id, quantity=quantity, unit_rate=Decimal(data["unit_rate"]))])
    bill = record_purchase(payload=payload, db=db, user=user)
    after = _balances(db, user.campus_id).get(item.id, Decimal("0"))
    return {"entity": "PURCHASE", "id": bill["id"], "number": bill.get("invoice_number") or bill.get("reference"),
            "href": f"/dashboard/purchases?purchase={bill['id']}", "item": item.name,
            "quantity": data["quantity"], "unit": data.get("unit"),
            "new_stock": format(after.quantize(Decimal("0.001")).normalize(), "f"),
            "total": bill.get("total")}
