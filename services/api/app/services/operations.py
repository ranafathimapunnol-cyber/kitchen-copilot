"""Operational issues and system-generated tasks (owner request 4 Dec 2026,
migration b2c6d8f0a4e1, M8).

current_issues() reads the campus's live records and lists what needs
attention: low stock, stock expiring or expired, purchases not received,
purchase orders past their expected delivery date (and delayed ones),
overdue tasks and pending approvals. It never writes.

sync_system_tasks() turns the task-worthy issues into tasks for the
Kitchen Manager: one active task per issue (issue_key; a partial unique
index makes duplicates impossible), escalated in place when an issue gets
worse (expiring -> expired, overdue -> delayed), and completed with
resolution SYSTEM_VERIFIED only when the issue is no longer detected. It
never changes stock, purchases, receipts or money. Every creation,
escalation and resolution is in the audit log.

Interim rules (not client decisions):
- Expiry window 7 days; HIGH priority at 2 days or less; expired is HIGH.
- Stock is not tracked by batch or location: the quantity left from a
  purchase line is estimated first-in-first-out from received stock in the
  item's standard unit (newer receipts are used last). Location is "not
  recorded".
- A purchase line counts as not received when its bill is at least one day
  old and accepted receipts cover less than the billed quantity.
- A placed purchase order is overdue the day after its expected date, and
  delayed (supplier follow-up) from 3 days overdue; without an expected
  date it is flagged as not received 7 days after the order date.
- System tasks go to the campus's first active Kitchen Manager, else to
  its Admin.

Purchase tracking (owner request 5 Dec 2026): a placed purchase order gets an
"Awaiting delivery" task due on its expected date (or 7 days after the order
without one). The same task escalates to overdue / delayed, and completes as
"Delivery reached" once every line is received (the assignee is notified).
A bill recorded against a purchase order, or given a due date, with money
still owed gets a "Pay bill" task due on the bill's due date (none without); it becomes overdue the
day after, and completes when the bill is paid in full. These two tracking
kinds are not "issues": current_issues() lists them only when asked by kind.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import campus_today
from app.models.audit_log import AuditLog
from app.models.kitchen_ops import Notification
from app.models.master_data import Item, Supplier, Unit
from app.models.purchases import (
    GoodsReceipt, GoodsReceiptItem, Purchase, PurchaseItem, PurchaseOrder, PurchaseOrderItem, StockMovement,
)
from app.models.stock import KitchenIssue, StockAdjustment
from app.models.tasks import StaffTask
from app.models.user import User, UserRole

logger = logging.getLogger(__name__)
ZERO = Decimal("0")
EXPIRY_DAYS = 7
DELAYED_AFTER_DAYS = 3
NO_DATE_AFTER_DAYS = 7
PAY_SOON_DAYS = 3
TRACKING_TYPES = ("AWAITING_DELIVERY", "PAYMENT_DUE")
TASK_TYPES = ("LOW_STOCK", "EXPIRING", "EXPIRED", "NOT_RECEIVED", "OVERDUE_DELIVERY", "DELAYED_DELIVERY",
              "AWAITING_DELIVERY", "PAYMENT_DUE", "PAYMENT_OVERDUE")
DELIVERY_TYPES = ("AWAITING_DELIVERY", "OVERDUE_DELIVERY", "DELAYED_DELIVERY", "NOT_RECEIVED")
TYPE_LABELS = {
    "LOW_STOCK": "Low stock", "EXPIRING": "Expiring stock", "EXPIRED": "Expired stock",
    "NOT_RECEIVED": "Stock not received", "OVERDUE_DELIVERY": "Overdue delivery",
    "DELAYED_DELIVERY": "Delayed delivery", "OVERDUE_TASK": "Overdue task", "PENDING_APPROVAL": "Pending approval",
    "AWAITING_DELIVERY": "Awaiting delivery", "PAYMENT_DUE": "Bill payment", "PAYMENT_OVERDUE": "Overdue bill payment",
}
CATEGORY = {"LOW_STOCK": "INVENTORY", "EXPIRING": "INVENTORY", "EXPIRED": "INVENTORY",
            "NOT_RECEIVED": "GOODS_RECEIPT", "OVERDUE_DELIVERY": "PURCHASE", "DELAYED_DELIVERY": "PURCHASE",
            "AWAITING_DELIVERY": "GOODS_RECEIPT", "PAYMENT_DUE": "PURCHASE", "PAYMENT_OVERDUE": "PURCHASE"}
SEVERITY_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def q(value) -> str:
    d = Decimal(str(value or 0)).quantize(Decimal("0.001")).normalize()
    return format(d, "f")


def now() -> datetime:
    return datetime.now(timezone.utc)


def issue(kind, key, severity, title, message, link, **details) -> dict:
    return {"type": kind, "type_label": TYPE_LABELS[kind], "key": key, "severity": severity, "title": title,
            "message": message, "link": link, "details": details}


# ============================================================
# DETECTION (read only)
# ============================================================

def _balances(db: Session, campus_id: int) -> dict[int, Decimal]:
    from app.api.routes.stock import balances_subquery

    sub = balances_subquery(db, campus_id)
    return {i: Decimal(str(b or 0)) for i, b in db.query(sub.c.item_id, sub.c.balance)}


def _items(db: Session, campus_id: int) -> dict[int, Item]:
    return {i.id: i for i in db.query(Item).filter(Item.campus_id == campus_id, Item.is_active.is_(True),
                                                   func.coalesce(Item.item_kind, "RAW") != "OUTSOURCED")}


def low_stock(db, campus_id, items, stock, units) -> list[dict]:
    out = []
    for item in items.values():
        minimum = Decimal(str(item.minimum_stock or 0))
        balance = stock.get(item.id, ZERO)
        if minimum > 0 and balance < minimum:
            unit = units.get(item.standard_unit_id, "")
            empty = balance <= 0
            out.append(issue("LOW_STOCK", f"low:item:{item.id}", "HIGH" if empty else "MEDIUM",
                             f"{'Out of stock' if empty else 'Low stock'}: {item.name}",
                             f"{item.name} is at {q(balance)} {unit}, below the minimum of {q(minimum)} {unit}. "
                             f"Replenish {q(minimum - balance)} {unit} or more.",
                             f"/dashboard/items?item={item.id}", item_id=item.id, item_name=item.name,
                             quantity=q(balance), minimum=q(minimum), shortfall=q(minimum - balance), unit=unit))
    return out


def expiry(db, campus_id, items, stock, units, today) -> list[dict]:
    """Purchase lines with an expiry date whose stock (estimated FIFO) is still on hand."""
    lines = (db.query(PurchaseItem, Purchase.invoice_number, Purchase.purchase_date, Supplier.name)
             .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
             .outerjoin(Supplier, Supplier.id == Purchase.supplier_id)
             .filter(Purchase.campus_id == campus_id, PurchaseItem.expiry_date.isnot(None),
                     PurchaseItem.expiry_date <= today + timedelta(days=EXPIRY_DAYS),
                     PurchaseItem.item_id.in_(list(items) or [0]))
             .all())
    if not lines:
        return []
    # Received quantity per purchase line and per item, in the item's standard unit, newest first.
    received = (db.query(GoodsReceiptItem.purchase_item_id, StockMovement.item_id, StockMovement.quantity,
                         StockMovement.unit_id, StockMovement.effective_at, StockMovement.id)
                .join(StockMovement, StockMovement.receipt_item_id == GoodsReceiptItem.id)
                .filter(StockMovement.campus_id == campus_id, StockMovement.movement_type == "RECEIPT",
                        StockMovement.direction == 1, StockMovement.item_id.in_({ln.item_id for ln, *_ in lines}))
                .all())
    by_item = defaultdict(list)
    for purchase_item_id, item_id, qty, unit_id, at, mid in received:
        by_item[item_id].append((at, mid, purchase_item_id, Decimal(str(qty)), unit_id))
    out = []
    for line, invoice, bought_on, supplier in lines:
        item = items[line.item_id]
        balance = stock.get(item.id, ZERO)
        if balance <= 0:
            continue
        unit = units.get(item.standard_unit_id, "")
        remaining = None
        moves = sorted(by_item.get(item.id, []), reverse=True)        # newest first
        if moves and all(m[4] == item.standard_unit_id for m in moves):
            newer = ZERO
            mine = ZERO
            for at, mid, pid, qty, _u in moves:
                if pid == line.id:
                    mine += qty
                elif mine == ZERO:
                    newer += qty                                       # received after this line
            if mine > 0:
                remaining = max(ZERO, min(mine, balance - newer))
        if remaining is not None and remaining <= 0:
            continue
        left = (line.expiry_date - today).days
        expired = left < 0
        qty_text = f"about {q(remaining)} {unit}" if remaining is not None else f"stock on hand {q(balance)} {unit}"
        when = (f"expired {-left} day{'s' if -left != 1 else ''} ago" if expired
                else "expires today" if left == 0 else f"expires in {left} day{'s' if left != 1 else ''}")
        out.append(issue("EXPIRED" if expired else "EXPIRING", f"expiry:line:{line.id}",
                         "CRITICAL" if expired else ("HIGH" if left <= 2 else "MEDIUM"),
                         f"{'Expired' if expired else 'Expiring'}: {item.name}",
                         f"{item.name} from invoice {invoice} {when} ({line.expiry_date.isoformat()}); {qty_text}. "
                         + ("Remove it from use and record the waste." if expired else "Use it first or plan its disposal."),
                         f"/dashboard/purchases?purchase={line.purchase_id}", item_id=item.id, item_name=item.name,
                         purchase_id=line.purchase_id, purchase_item_id=line.id, reference=invoice, supplier=supplier,
                         expiry_date=line.expiry_date.isoformat(), days_left=left,
                         quantity=q(remaining) if remaining is not None else None, stock_on_hand=q(balance), unit=unit,
                         location="not recorded", purchased_on=bought_on.isoformat()))
    return out


def _accepted_by_purchase_item(db, campus_id, purchase_item_ids) -> dict[int, Decimal]:
    rows = (db.query(GoodsReceiptItem.purchase_item_id, func.sum(GoodsReceiptItem.quantity_accepted))
            .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptItem.receipt_id)
            .filter(GoodsReceipt.campus_id == campus_id, GoodsReceipt.status == "ACCEPTED",
                    GoodsReceiptItem.purchase_item_id.in_(list(purchase_item_ids) or [0]))
            .group_by(GoodsReceiptItem.purchase_item_id))
    return {pid: Decimal(str(total or 0)) for pid, total in rows}


def not_received(db, campus_id, items_all, units, today) -> list[dict]:
    lines = (db.query(PurchaseItem, Purchase.invoice_number, Purchase.purchase_date, Supplier.name)
             .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
             .outerjoin(Supplier, Supplier.id == Purchase.supplier_id)
             .filter(Purchase.campus_id == campus_id, Purchase.purchase_date <= today - timedelta(days=1))
             .all())
    accepted = _accepted_by_purchase_item(db, campus_id, [ln.id for ln, *_ in lines])
    grouped = defaultdict(list)
    for line, invoice, bought_on, supplier in lines:
        pending = Decimal(str(line.quantity)) - accepted.get(line.id, ZERO)
        if pending > 0:
            grouped[line.purchase_id].append((line, invoice, bought_on, supplier, pending))
    out = []
    for purchase_id, rows in grouped.items():
        _l, invoice, bought_on, supplier, _p = rows[0]
        lines_out = [{"item_id": ln.item_id, "item_name": items_all.get(ln.item_id, f"Item #{ln.item_id}"),
                      "ordered": q(ln.quantity), "pending": q(p), "unit": units.get(ln.unit_id, "")}
                     for ln, _i, _b, _s, p in rows]
        days = (today - bought_on).days
        summary = ", ".join(f"{x['item_name']} {x['pending']} {x['unit']}".strip() for x in lines_out[:3])
        out.append(issue("NOT_RECEIVED", f"receipt:purchase:{purchase_id}", "HIGH" if days >= 3 else "MEDIUM",
                         f"Stock not received: invoice {invoice}",
                         f"{supplier or 'Supplier'} bill {invoice} of {bought_on.isoformat()} still has stock to receive"
                         f" ({summary}{'…' if len(lines_out) > 3 else ''}). Receive it or follow up with the supplier.",
                         f"/dashboard/purchases?purchase={purchase_id}", purchase_id=purchase_id, reference=invoice,
                         supplier=supplier, purchase_date=bought_on.isoformat(), days_waiting=days, lines=lines_out))
    return out


def deliveries(db, campus_id, items_all, units, today, tracking: bool = False) -> list[dict]:
    orders = (db.query(PurchaseOrder, Supplier.name).outerjoin(Supplier, Supplier.id == PurchaseOrder.supplier_id)
              .filter(PurchaseOrder.campus_id == campus_id, PurchaseOrder.status == "PLACED").all())
    if not orders:
        return []
    order_lines = db.query(PurchaseOrderItem).filter(
        PurchaseOrderItem.purchase_order_id.in_([o.id for o, _ in orders])).all()
    billed = (db.query(PurchaseItem.id, PurchaseItem.purchase_order_item_id)
              .filter(PurchaseItem.campus_id == campus_id,
                      PurchaseItem.purchase_order_item_id.in_([ln.id for ln in order_lines] or [0])).all())
    accepted = _accepted_by_purchase_item(db, campus_id, [b for b, _ in billed])
    received = defaultdict(lambda: ZERO)
    for bill_line, order_line in billed:
        received[order_line] += accepted.get(bill_line, ZERO)
    lines_of = defaultdict(list)
    for ln in order_lines:
        lines_of[ln.purchase_order_id].append(ln)
    out = []
    for order, supplier in orders:
        pending_lines = []
        for ln in lines_of[order.id]:
            pending = Decimal(str(ln.quantity)) - received[ln.id]
            if pending > 0:
                pending_lines.append({"item_id": ln.item_id, "item_name": items_all.get(ln.item_id, f"Item #{ln.item_id}"),
                                      "ordered": q(ln.quantity), "pending": q(pending), "unit": units.get(ln.unit_id, "")})
        if not pending_lines:
            continue
        number = getattr(order, "order_number", None) or f"PO #{order.id}"
        summary = ", ".join(f"{x['item_name']} {x['pending']} {x['unit']}".strip() for x in pending_lines[:3])
        common = dict(purchase_order_id=order.id, reference=number, supplier=supplier,
                      order_date=order.order_date.isoformat(), lines=pending_lines)
        link = f"/dashboard/purchase-orders/{order.id}"
        if order.expected_date and order.expected_date < today:
            days = (today - order.expected_date).days
            delayed = days >= DELAYED_AFTER_DAYS
            out.append(issue("DELAYED_DELIVERY" if delayed else "OVERDUE_DELIVERY", f"delivery:po:{order.id}",
                             "HIGH" if delayed else "MEDIUM",
                             f"{'Delayed' if delayed else 'Overdue'} delivery: {number}",
                             f"{supplier or 'The supplier'} was expected to deliver {number} on "
                             f"{order.expected_date.isoformat()} ({days} day{'s' if days != 1 else ''} overdue); still "
                             f"pending: {summary}{'…' if len(pending_lines) > 3 else ''}. "
                             + ("Follow up with the supplier." if delayed else "Check the delivery status."),
                             link, expected_date=order.expected_date.isoformat(), days_overdue=days, **common))
        elif not order.expected_date and (today - order.order_date).days >= NO_DATE_AFTER_DAYS:
            days = (today - order.order_date).days
            out.append(issue("NOT_RECEIVED", f"delivery:po:{order.id}", "MEDIUM", f"Stock not received: {number}",
                             f"{number} from {supplier or 'the supplier'} was placed {days} days ago without an expected "
                             f"date and is still pending: {summary}. Confirm the delivery date with the supplier.",
                             link, days_waiting=days, **common))
        elif tracking:
            due = order.expected_date or order.order_date + timedelta(days=NO_DATE_AFTER_DAYS)
            when = (f"expected {order.expected_date.isoformat()}" if order.expected_date
                    else "no delivery date given")
            out.append(issue("AWAITING_DELIVERY", f"delivery:po:{order.id}", "LOW", f"Awaiting delivery: {number}",
                             f"{number} was placed with {supplier or 'the supplier'} ({when}). When it arrives, record "
                             f"the supplier bill against the order and receive the goods: {summary}"
                             f"{'…' if len(pending_lines) > 3 else ''}.",
                             link, expected_date=order.expected_date.isoformat() if order.expected_date else None,
                             task_due=due.isoformat(), **common))
    return out


def payments_due(db, campus_id, today) -> list[dict]:
    """Recorded bills with money still owed: a payment task each."""
    from app.models.purchases import SupplierPayment

    paid = (db.query(SupplierPayment.purchase_id, func.coalesce(func.sum(SupplierPayment.amount), 0).label("paid"))
            .filter(SupplierPayment.campus_id == campus_id).group_by(SupplierPayment.purchase_id).subquery())
    rows = (db.query(Purchase, Supplier.name, func.coalesce(paid.c.paid, 0))
            .outerjoin(Supplier, Supplier.id == Purchase.supplier_id)
            .outerjoin(paid, paid.c.purchase_id == Purchase.id)
            .filter(Purchase.campus_id == campus_id, Purchase.grand_total > func.coalesce(paid.c.paid, 0),
                    # Credit purchases only: billed against an order, or given a due date.
                    (Purchase.purchase_order_id.isnot(None)) | (Purchase.due_date.isnot(None)))
            .all())
    out = []
    for bill, supplier, paid_amount in rows:
        owed = Decimal(str(bill.grand_total or 0)) - Decimal(str(paid_amount or 0))
        if owed <= 0:
            continue
        amount = format(owed.quantize(Decimal("0.01")), ",f")
        due = bill.due_date
        overdue = bool(due and due < today)
        if overdue:
            days = (today - due).days
            severity, when = "HIGH", f"was due {due.isoformat()} ({days} day{'s' if days != 1 else ''} overdue)"
        elif due:
            left = (due - today).days
            severity = "MEDIUM" if left <= PAY_SOON_DAYS else "LOW"
            when = "is due today" if left == 0 else f"is due {due.isoformat()} (in {left} day{'s' if left != 1 else ''})"
        else:
            severity, when = "LOW", "has no due date"
        out.append(issue("PAYMENT_OVERDUE" if overdue else "PAYMENT_DUE", f"payment:bill:{bill.id}", severity,
                         f"{'Overdue payment' if overdue else 'Pay bill'}: {bill.invoice_number}"
                         f" ({supplier or 'supplier'})",
                         f"{amount} is still owed to {supplier or 'the supplier'} on bill {bill.invoice_number}; payment "
                         f"{when}. Record the payment under Purchases when it is made.",
                         f"/dashboard/purchases?purchase={bill.id}", purchase_id=bill.id, reference=bill.invoice_number,
                         supplier=supplier, outstanding=format(owed.quantize(Decimal('0.01')), "f"),
                         due_date=due.isoformat() if due else None, purchase_order_id=bill.purchase_order_id,
                         task_due=due.isoformat() if due else None))
    return out


def overdue_tasks(db, campus_id, today) -> list[dict]:
    rows = (db.query(StaffTask, User.full_name).join(User, User.id == StaffTask.assigned_to)
            .filter(StaffTask.campus_id == campus_id, StaffTask.status.in_(["OPEN", "IN_PROGRESS"]),
                    StaffTask.due_date.isnot(None), StaffTask.due_date < today).all())
    return [issue("OVERDUE_TASK", f"task:{t.id}", "HIGH" if (today - t.due_date).days >= 3 else "MEDIUM",
                  f"Overdue task: {t.title}",
                  f"Assigned to {name}, due {t.due_date.isoformat()} ({(today - t.due_date).days} days overdue).",
                  f"/dashboard/tasks?task={t.id}", task_id=t.id, assigned_to=name, due_date=t.due_date.isoformat(),
                  days_overdue=(today - t.due_date).days)
            for t, name in rows]


def pending_approvals(db, campus_id) -> list[dict]:
    out = []
    adjustments = db.query(func.count(StockAdjustment.id)).filter(
        StockAdjustment.campus_id == campus_id, StockAdjustment.status == "PENDING").scalar() or 0
    if adjustments:
        out.append(issue("PENDING_APPROVAL", "approval:stock-adjustments", "MEDIUM",
                         f"{adjustments} stock adjustment{'s' if adjustments != 1 else ''} waiting for approval",
                         "Stock count differences need an Admin or Kitchen Manager decision.",
                         "/dashboard/stock-adjustments", count=adjustments))
    drafts = db.query(func.count(KitchenIssue.id)).filter(
        KitchenIssue.campus_id == campus_id, KitchenIssue.status == "DRAFT").scalar() or 0
    if drafts:
        out.append(issue("PENDING_APPROVAL", "approval:kitchen-issues", "LOW",
                         f"{drafts} draft kitchen issue{'s' if drafts != 1 else ''} to confirm",
                         "Stock leaves the store only when the issue is confirmed.", "/dashboard/kitchen-issues",
                         count=drafts))
    return out


def current_issues(db: Session, campus_id: int, today: date | None = None, kinds=None) -> list[dict]:
    today = today or campus_today()
    items = _items(db, campus_id)
    names = dict(db.query(Item.id, Item.name).filter(Item.campus_id == campus_id))
    units = dict(db.query(Unit.id, Unit.symbol).filter(Unit.campus_id == campus_id))
    stock = _balances(db, campus_id)
    found: list[dict] = []
    want = set(kinds) if kinds else None
    if not want or "LOW_STOCK" in want:
        found += low_stock(db, campus_id, items, stock, units)
    if not want or want & {"EXPIRING", "EXPIRED"}:
        found += expiry(db, campus_id, items, stock, units, today)
    if not want or want & {"NOT_RECEIVED", "OVERDUE_DELIVERY", "DELAYED_DELIVERY", "AWAITING_DELIVERY"}:
        found += not_received(db, campus_id, names, units, today)
        found += deliveries(db, campus_id, names, units, today, tracking=bool(want and "AWAITING_DELIVERY" in want))
    if not want or want & {"PAYMENT_DUE", "PAYMENT_OVERDUE"}:
        found += payments_due(db, campus_id, today)
    if not want or "OVERDUE_TASK" in want:
        found += overdue_tasks(db, campus_id, today)
    if not want or "PENDING_APPROVAL" in want:
        found += pending_approvals(db, campus_id)
    if want:
        found = [i for i in found if i["type"] in want]
    else:
        found = [i for i in found if i["type"] not in TRACKING_TYPES]
    found.sort(key=lambda i: (SEVERITY_RANK[i["severity"]], i["type"], i["title"]))
    return found


# ============================================================
# SYSTEM TASKS (writes; idempotent)
# ============================================================

PRIORITY = {"CRITICAL": "HIGH", "HIGH": "HIGH", "MEDIUM": "NORMAL", "LOW": "LOW"}


def task_assignee(db: Session, campus_id: int) -> User | None:
    for role in (UserRole.KITCHEN_MANAGER, UserRole.ADMIN):
        person = (db.query(User).filter(User.campus_id == campus_id, User.role == role, User.is_active.is_(True))
                  .order_by(User.id).first())
        if person:
            return person
    return None


def _audit(db: Session, campus_id: int, action: str, task: StaffTask, details: dict) -> None:
    db.add(AuditLog(campus_id=campus_id, user_id=None, action=action, entity_type="STAFF_TASK", entity_id=task.id,
                    details={"source": "SYSTEM", **details}))


def _details(found: dict) -> dict:
    return {"reason": found["message"], "link": found["link"], "severity": found["severity"], **found["details"]}


def _due(found: dict, today: date) -> date | None:
    """Tracking tasks carry their own due date (expected delivery, bill due
    date); other system tasks are due today when serious, else in 2 days."""
    if "task_due" in found["details"]:
        value = found["details"]["task_due"]
        return date.fromisoformat(value) if value else None
    return today if found["severity"] in ("CRITICAL", "HIGH") else today + timedelta(days=2)


def _closing(db: Session, task: StaffTask) -> tuple[str, str | None]:
    """Why a tracking task completed: (staff note, notification title or None)."""
    details = task.issue_details or {}
    reference = details.get("reference") or ""
    if task.issue_key and task.issue_key.startswith("delivery:po:"):
        order = db.get(PurchaseOrder, details.get("purchase_order_id")) if details.get("purchase_order_id") else None
        if order is not None and order.status == "CANCELLED":
            return "Closed automatically: the purchase order was cancelled.", None
        if order is not None and order.status == "CLOSED":
            return "Closed automatically: the purchase order was closed.", None
        return "Delivery reached: every ordered item has been received.", f"Delivery reached: {reference}"
    if task.issue_key and task.issue_key.startswith("payment:bill:"):
        bill = db.get(Purchase, details.get("purchase_id")) if details.get("purchase_id") else None
        if bill is None:
            return "Closed automatically: the bill no longer exists.", None
        return "Bill paid in full.", f"Bill paid: {reference}"
    return "Resolved automatically: the issue is no longer detected.", None


def sync_system_tasks(db: Session, campus_id: int, today: date | None = None) -> dict:
    """Creates, updates and resolves the campus's system tasks. Commits."""
    today = today or campus_today()
    found = {i["key"]: i for i in current_issues(db, campus_id, today, kinds=TASK_TYPES)}
    active = {t.issue_key: t for t in db.query(StaffTask).filter(
        StaffTask.campus_id == campus_id, StaffTask.source == "SYSTEM",
        StaffTask.status.in_(["OPEN", "IN_PROGRESS"])).with_for_update()}
    stamp = now()
    result = {"created": 0, "updated": 0, "resolved": 0}
    for key, task in active.items():
        if key in found:
            continue
        task.status, task.resolution, task.completed_at = "DONE", "SYSTEM_VERIFIED", stamp
        task.staff_note, notice = _closing(db, task)
        if notice:
            db.add(Notification(campus_id=campus_id, user_id=task.assigned_to, title=notice[:200],
                                body=task.staff_note, link="/dashboard/tasks", created_at=stamp))
        task.version += 1
        task.updated_at = task.last_checked_at = stamp
        _audit(db, campus_id, "RESOLVE", task, {"issue_key": key, "issue_type": task.issue_type,
                                                "resolution": "SYSTEM_VERIFIED"})
        result["resolved"] += 1
    assignee = None
    for key, item in found.items():
        task = active.get(key)
        priority = PRIORITY[item["severity"]]
        if task:
            task.last_checked_at = stamp
            if task.issue_type != item["type"] or task.priority != priority or task.title != item["title"]:
                _audit(db, campus_id, "ESCALATE" if task.issue_type != item["type"] else "UPDATE", task,
                       {"issue_key": key, "from": {"type": task.issue_type, "priority": task.priority},
                        "to": {"type": item["type"], "priority": priority}})
                task.issue_type, task.priority, task.title = item["type"], priority, item["title"][:200]
                task.category = CATEGORY[item["type"]]
                task.description = item["message"][:2000]
                task.version += 1
                task.updated_at = stamp
                result["updated"] += 1
            task.issue_details = _details(item)
            due = _due(item, today)
            if "task_due" in item["details"] and task.due_date != due:
                task.due_date = due
                task.version += 1
                task.updated_at = stamp
                result["updated"] += 1
            continue
        assignee = assignee or task_assignee(db, campus_id)
        if not assignee:
            continue
        task = StaffTask(campus_id=campus_id, title=item["title"][:200], description=item["message"][:2000],
                         category=CATEGORY[item["type"]], priority=priority, status="OPEN", assigned_to=assignee.id,
                         due_date=_due(item, today),
                         created_by=None, source="SYSTEM", issue_type=item["type"], issue_key=key,
                         issue_details=_details(item), last_checked_at=stamp, created_at=stamp, updated_at=stamp,
                         version=1)
        try:
            with db.begin_nested():
                db.add(task)
                db.flush()
        except IntegrityError:                         # another check created it at the same moment
            continue
        _audit(db, campus_id, "CREATE", task, {"issue_key": key, "issue_type": item["type"],
                                               "assigned_to": assignee.id, "priority": priority})
        db.add(Notification(campus_id=campus_id, user_id=assignee.id, title="New system task",
                            body=f"{item['title']}. {item['message']}"[:2000], link="/dashboard/tasks",
                            created_at=stamp))
        result["created"] += 1
    db.commit()
    return result


def issue_still_present(db: Session, task: StaffTask) -> bool:
    if task.source != "SYSTEM" or not task.issue_key:
        return False
    return any(i["key"] == task.issue_key
               for i in current_issues(db, task.campus_id, kinds=TASK_TYPES))


def sync_safely(db: Session, campus_id: int) -> dict | None:
    """For hooks after a committed write and for the background check: never
    lets a detection problem affect anything else."""
    try:
        if db.bind.dialect.name == "postgresql":
            locked = db.execute(text("SELECT pg_try_advisory_xact_lock(12002, :c)"), {"c": campus_id}).scalar()
            if not locked:
                db.rollback()
                return None
        return sync_system_tasks(db, campus_id)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("System task check failed for campus %s", campus_id)
        return None


def sync_after_change(db: Session, campus_id: int) -> None:
    """Hook for request handlers after their own write is committed."""
    from app.core.config import settings

    if settings.SYSTEM_TASKS_ENABLED:
        sync_safely(db, campus_id)


def sync_all_campuses(session_factory) -> None:
    from app.models.campus import Campus

    db = session_factory()
    try:
        ids = [c for (c,) in db.query(Campus.id).filter(Campus.is_active.is_(True))] if hasattr(Campus, "is_active") \
            else [c for (c,) in db.query(Campus.id)]
    finally:
        db.close()
    for campus_id in ids:
        db = session_factory()
        try:
            sync_safely(db, campus_id)
        finally:
            db.close()
