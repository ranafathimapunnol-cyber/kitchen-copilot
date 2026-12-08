"""Owner request 4 Dec 2026 (migration b2c6d8f0a4e1, M8): system-generated
operational tasks, Admin-to-Kitchen-Manager tasks with comments and
attachments, live operational alerts, the operational dashboard and
analysis, and the removal of meal plans."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.clock import campus_today
from app.core.config import settings
from app.models import AuditLog
from app.models.daily_menus import DailyMealRecord
from app.models.kitchen_ops import Notification
from app.models.master_data import Item
from app.models.purchases import GoodsReceipt, GoodsReceiptItem, Purchase, PurchaseItem
from app.models.tasks import StaffTask, TaskAttachment
from app.services import operations
from app.services.attachment_storage import get_attachment_storage

from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401
from tests.test_simple_ops import S, buy, ok

T = "/api/tasks"
O = "/api/operations"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture(autouse=True)
def system_tasks_on(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "SYSTEM_TASKS_ENABLED", True)
    from app.api.routes import tasks as task_routes
    task_routes._last_refresh.clear()
    from app.main import app
    from app.services.attachment_storage import LocalAttachmentStorage
    app.dependency_overrides[get_attachment_storage] = lambda: LocalAttachmentStorage(tmp_path)
    yield
    app.dependency_overrides.pop(get_attachment_storage, None)


def today(days=0):
    return campus_today() + timedelta(days=days)


def system_tasks(db, campus_id, **filters):
    db.expire_all()
    return db.query(StaffTask).filter_by(campus_id=campus_id, source="SYSTEM", **filters).order_by(StaffTask.id).all()


def set_minimum(db, item, value):
    item.minimum_stock = Decimal(value)
    db.commit()


def consume(client, item, qty):
    return client.post(f"{S}/consumption", json={"consumption_date": today().isoformat(), "consumption_type": "LUNCH",
                                                 "reference": "Lunch", "lines": [{"item_id": item.id, "quantity": qty}]})


# ---------------- low stock ----------------

def test_low_stock_creates_one_task_for_the_manager_and_resolves_when_replenished(client, db, world):
    a = world.a
    set_minimum(db, a.item, "20")
    act_as(client, a.manager)
    ok(buy(client, a, "LS-1", [{"item_id": a.item.id, "quantity": "5", "unit_rate": "50"}]), 201)   # hook runs

    tasks = system_tasks(db, a.campus.id)
    assert len(tasks) == 1
    task = tasks[0]
    assert (task.issue_type, task.issue_key, task.assigned_to, task.status, task.created_by) == (
        "LOW_STOCK", f"low:item:{a.item.id}", a.manager.id, "OPEN", None)
    assert task.issue_details["quantity"] == "5" and task.issue_details["minimum"] == "20"
    assert task.category == "INVENTORY" and task.priority == "NORMAL"
    assert db.query(Notification).filter_by(user_id=a.manager.id, title="New system task").count() == 1
    assert db.query(AuditLog).filter_by(entity_type="STAFF_TASK", entity_id=task.id, action="CREATE",
                                        user_id=None).count() == 1

    # Rechecking never duplicates.
    for _ in range(3):
        operations.sync_system_tasks(db, a.campus.id)
    assert len(system_tasks(db, a.campus.id)) == 1

    # The Kitchen Manager cannot close it while stock is still low.
    listed = ok(client.get(T, params={"source": "SYSTEM"}))["items"]
    assert [t["id"] for t in listed] == [task.id] and listed[0]["source"] == "SYSTEM" and listed[0]["can_edit"] is False
    started = ok(client.post(f"{T}/{task.id}/status", json={"status": "IN_PROGRESS", "version": 1}))
    refused = client.post(f"{T}/{task.id}/status", json={"status": "DONE", "version": started["version"]})
    assert refused.status_code == 409 and "still detected" in refused.json()["detail"]
    assert client.post(f"{T}/{task.id}/status", json={"status": "CANCELLED", "version": started["version"]}).status_code == 409
    assert client.put(f"{T}/{task.id}", params={"version": started["version"]},
                      json={"title": "x x x", "category": "GENERAL", "assigned_to": a.staff.id}).status_code == 409

    # Replenished: the next check completes it as verified.
    ok(buy(client, a, "LS-2", [{"item_id": a.item.id, "quantity": "30", "unit_rate": "50"}]), 201)
    db.expire_all()
    done = db.get(StaffTask, task.id)
    assert (done.status, done.resolution) == ("DONE", "SYSTEM_VERIFIED") and done.completed_at
    assert db.query(AuditLog).filter_by(entity_type="STAFF_TASK", entity_id=task.id, action="RESOLVE").count() == 1
    # Stock itself was never touched by the checks: only the two purchases moved it.
    assert ok(client.get(f"{S}/items", params={"q": "Rice"}))["items"][0]["stock"] == "35"


def test_duplicate_active_system_tasks_are_impossible(db, world):
    a = world.a
    fields = dict(campus_id=a.campus.id, title="Low stock: Rice", category="INVENTORY", priority="NORMAL",
                  status="OPEN", assigned_to=a.manager.id, source="SYSTEM", issue_type="LOW_STOCK",
                  issue_key="low:item:999", version=1)
    db.add(StaffTask(**fields))
    db.commit()
    db.add(StaffTask(**fields))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    # A finished one does not block a new one.
    first = db.query(StaffTask).filter_by(issue_key="low:item:999").one()
    first.status = "DONE"
    db.commit()
    db.add(StaffTask(**fields))
    db.commit()
    assert db.query(StaffTask).filter_by(issue_key="low:item:999").count() == 2


# ---------------- expiry ----------------

def test_expiring_stock_escalates_to_expired_in_the_same_task_and_resolves_when_used(client, db, world):
    a = world.a
    act_as(client, a.manager)
    expiry = today(3).isoformat()
    ok(buy(client, a, "EXP-1", [{"item_id": a.item.id, "quantity": "4", "unit_rate": "50", "expiry_date": expiry}]), 201)
    tasks = system_tasks(db, a.campus.id)
    assert [(t.issue_type, t.priority) for t in tasks] == [("EXPIRING", "NORMAL")]
    details = tasks[0].issue_details
    assert (details["item_name"], details["expiry_date"], details["quantity"], details["reference"]) == (
        "Rice", expiry, "4", "EXP-1")
    assert details["location"] == "not recorded"

    operations.sync_system_tasks(db, a.campus.id, today=today(5))      # five days later: expired
    tasks = system_tasks(db, a.campus.id)
    assert [(t.issue_type, t.priority, t.status) for t in tasks] == [("EXPIRED", "HIGH", "OPEN")]
    assert db.query(AuditLog).filter_by(entity_type="STAFF_TASK", entity_id=tasks[0].id, action="ESCALATE").count() == 1

    ok(consume(client, a.item, "4"), 201)                               # used up: nothing left to expire
    db.expire_all()
    assert (db.get(StaffTask, tasks[0].id).status, db.get(StaffTask, tasks[0].id).resolution) == ("DONE", "SYSTEM_VERIFIED")


def test_newer_stock_does_not_count_as_the_expiring_batch(client, db, world):
    a = world.a
    act_as(client, a.manager)
    ok(buy(client, a, "OLD-1", [{"item_id": a.item.id, "quantity": "2", "unit_rate": "50",
                                 "expiry_date": today(2).isoformat()}]), 201)
    ok(buy(client, a, "NEW-1", [{"item_id": a.item.id, "quantity": "10", "unit_rate": "50",
                                 "expiry_date": today(60).isoformat()}]), 201)
    ok(consume(client, a.item, "3"), 201)                              # FIFO: the 2 older units are gone
    assert [i for i in operations.current_issues(db, a.campus.id) if i["type"] in ("EXPIRING", "EXPIRED")] == []


# ---------------- receipts and deliveries ----------------

def unreceived_bill(db, a, qty="10", days_ago=2, received=None):
    bill = Purchase(campus_id=a.campus.id, supplier_id=a.supplier.id, invoice_number=f"NR-{qty}-{days_ago}",
                    purchase_date=today(-days_ago), subtotal=Decimal("500"), discount=0, extra_charges=0,
                    grand_total=Decimal("500"), status="DRAFT", created_by=a.admin.id)
    db.add(bill)
    db.flush()
    line = PurchaseItem(campus_id=a.campus.id, purchase_id=bill.id, item_id=a.item.id, quantity=Decimal(qty),
                        unit_id=a.kg.id, unit_rate=Decimal("50"), line_total=Decimal("500"))
    db.add(line)
    db.commit()
    return bill, line


def accept(db, a, bill, line, qty):
    receipt = GoodsReceipt(campus_id=a.campus.id, purchase_id=bill.id, receipt_date=today(), status="ACCEPTED",
                           accepted_by=a.manager.id, accepted_at=datetime.now(timezone.utc), created_by=a.manager.id)
    db.add(receipt)
    db.flush()
    db.add(GoodsReceiptItem(campus_id=a.campus.id, receipt_id=receipt.id, purchase_item_id=line.id,
                            quantity_received=Decimal(qty), quantity_accepted=Decimal(qty), quantity_rejected=0))
    db.commit()


def test_stock_not_received_is_followed_up_until_received(client, db, world):
    a = world.a
    bill, line = unreceived_bill(db, a)
    operations.sync_system_tasks(db, a.campus.id)
    [task] = system_tasks(db, a.campus.id)
    assert task.issue_type == "NOT_RECEIVED" and task.category == "GOODS_RECEIPT"
    d = task.issue_details
    assert (d["supplier"], d["reference"], d["lines"][0]["ordered"], d["lines"][0]["pending"]) == (
        a.supplier.name, bill.invoice_number, "10", "10")
    accept(db, a, bill, line, "4")                                     # partly received: still open, pending 6
    operations.sync_system_tasks(db, a.campus.id)
    [task] = system_tasks(db, a.campus.id)
    assert task.status == "OPEN" and task.issue_details["lines"][0]["pending"] == "6"
    accept(db, a, bill, line, "6")
    operations.sync_system_tasks(db, a.campus.id)
    assert system_tasks(db, a.campus.id)[0].resolution == "SYSTEM_VERIFIED"


def test_a_bill_of_today_is_not_yet_flagged(db, world):
    a = world.a
    unreceived_bill(db, a, days_ago=0)
    assert [i for i in operations.current_issues(db, a.campus.id) if i["type"] == "NOT_RECEIVED"] == []


def test_overdue_delivery_escalates_to_delayed_and_closes_with_the_order(client, db, world):
    a = world.a
    act_as(client, a.manager)
    order = ok(client.post("/api/purchase-orders", json={
        "supplier_id": a.supplier.id, "order_date": today(-5).isoformat(), "expected_date": today(-1).isoformat(),
        "items": [{"item_id": a.item.id, "quantity": "25", "unit_id": a.kg.id}]}), 201)
    ok(client.post(f"/api/purchase-orders/{order['id']}/place"))       # hook runs
    [task] = system_tasks(db, a.campus.id)
    assert (task.issue_type, task.issue_key, task.category) == ("OVERDUE_DELIVERY", f"delivery:po:{order['id']}", "PURCHASE")
    assert task.issue_details["days_overdue"] == 1 and task.issue_details["expected_date"] == today(-1).isoformat()
    assert task.issue_details["lines"][0]["pending"] == "25"

    operations.sync_system_tasks(db, a.campus.id, today=today(2))      # three days overdue: supplier follow-up
    [task] = system_tasks(db, a.campus.id)
    assert (task.issue_type, task.priority) == ("DELAYED_DELIVERY", "HIGH")

    ok(client.post(f"/api/purchase-orders/{order['id']}/cancel", json={"reason": "Supplier cannot deliver"}))
    [task] = system_tasks(db, a.campus.id)
    assert (task.status, task.resolution) == ("DONE", "SYSTEM_VERIFIED")


# ---------------- purchase tracking (5 Dec 2026) ----------------

def test_order_is_tracked_from_placed_to_delivered_to_paid(client, db, world):
    from app.models.purchases import PurchaseOrderItem
    a = world.a
    act_as(client, a.manager)
    order = ok(client.post("/api/purchase-orders", json={
        "supplier_id": a.supplier.id, "order_date": today().isoformat(), "expected_date": today(2).isoformat(),
        "items": [{"item_id": a.item.id, "quantity": "10", "unit_id": a.kg.id}]}), 201)
    ok(client.post(f"/api/purchase-orders/{order['id']}/place"))       # hook runs

    # 1. Placed: one "awaiting delivery" task, due on the expected date. Not an issue.
    [waiting] = system_tasks(db, a.campus.id)
    assert (waiting.issue_type, waiting.issue_key, waiting.due_date, waiting.priority, waiting.category) == (
        "AWAITING_DELIVERY", f"delivery:po:{order['id']}", today(2), "LOW", "GOODS_RECEIPT")
    assert [i for i in operations.current_issues(db, a.campus.id) if i["type"] == "AWAITING_DELIVERY"] == []
    track = ok(client.get(f"/api/purchase-orders/{order['id']}"))["tracking"]
    assert (track["placed"], track["receiving"], track["billed"], track["payment"]) == (True, "NOT_RECEIVED", False, "NOT_BILLED")
    assert track["task"]["id"] == waiting.id and track["task"]["due_date"] == today(2).isoformat()
    for _ in range(2):
        operations.sync_system_tasks(db, a.campus.id)
    assert len(system_tasks(db, a.campus.id)) == 1

    # 2. The delivery arrives with its bill (due in 10 days) and the goods are received.
    po_line = db.query(PurchaseOrderItem).filter_by(purchase_order_id=order["id"]).one()
    bill = Purchase(campus_id=a.campus.id, supplier_id=a.supplier.id, invoice_number="TRK-1",
                    purchase_date=today(), due_date=today(10), subtotal=Decimal("500"), discount=0,
                    extra_charges=0, grand_total=Decimal("500"), status="DRAFT", created_by=a.manager.id,
                    purchase_order_id=order["id"])
    db.add(bill)
    db.flush()
    line = PurchaseItem(campus_id=a.campus.id, purchase_id=bill.id, item_id=a.item.id, quantity=Decimal("10"),
                        unit_id=a.kg.id, unit_rate=Decimal("50"), line_total=Decimal("500"),
                        purchase_order_item_id=po_line.id)
    db.add(line)
    db.commit()
    accept(db, a, bill, line, "10")
    operations.sync_system_tasks(db, a.campus.id)

    waiting, paying = system_tasks(db, a.campus.id)
    assert (waiting.status, waiting.resolution) == ("DONE", "SYSTEM_VERIFIED")
    assert waiting.staff_note.startswith("Delivery reached")
    reached = db.query(Notification).filter_by(user_id=a.manager.id, title=f"Delivery reached: {order['order_number']}")
    assert reached.count() == 1
    assert (paying.issue_type, paying.issue_key, paying.due_date, paying.status, paying.category) == (
        "PAYMENT_DUE", f"payment:bill:{bill.id}", today(10), "OPEN", "PURCHASE")
    assert paying.issue_details["outstanding"] == "500.00" and paying.issue_details["reference"] == "TRK-1"
    track = ok(client.get(f"/api/purchase-orders/{order['id']}"))["tracking"]
    assert (track["receiving"], track["billed"], track["payment"], track["next_due_date"]) == (
        "RECEIVED", True, "UNPAID", today(10).isoformat())
    assert track["task"]["id"] == paying.id

    # 3. The due date passes: the same task becomes overdue.
    operations.sync_system_tasks(db, a.campus.id, today=today(11))
    [_, paying] = system_tasks(db, a.campus.id)
    assert (paying.issue_type, paying.priority, paying.status) == ("PAYMENT_OVERDUE", "HIGH", "OPEN")

    # 4. A part payment keeps it open; paying the rest completes it.
    pay = lambda amount: ok(client.post(f"/api/purchases/{bill.id}/payments", json={  # noqa: E731
        "payment_date": today().isoformat(), "amount": amount, "payment_method": "BANK_TRANSFER"}), 201)
    pay("200")
    [_, paying] = system_tasks(db, a.campus.id)
    assert paying.status == "OPEN" and paying.issue_details["outstanding"] == "300.00"
    pay("300")
    [_, paying] = system_tasks(db, a.campus.id)
    assert (paying.status, paying.staff_note) == ("DONE", "Bill paid in full.")
    assert db.query(Notification).filter_by(user_id=a.manager.id, title="Bill paid: TRK-1").count() == 1
    track = ok(client.get(f"/api/purchase-orders/{order['id']}"))["tracking"]
    assert (track["payment"], track["task"]) == ("PAID", None)


def test_cash_bills_get_no_payment_task_and_cancelled_orders_close_quietly(client, db, world):
    a = world.a
    act_as(client, a.manager)
    ok(buy(client, a, "CASH-1", [{"item_id": a.item.id, "quantity": "5", "unit_rate": "50"}]), 201)
    assert [t.issue_type for t in system_tasks(db, a.campus.id)] == []
    order = ok(client.post("/api/purchase-orders", json={
        "supplier_id": a.supplier.id, "order_date": today().isoformat(),
        "items": [{"item_id": a.item.id, "quantity": "3", "unit_id": a.kg.id}]}), 201)
    ok(client.post(f"/api/purchase-orders/{order['id']}/place"))
    [task] = system_tasks(db, a.campus.id)
    assert task.issue_type == "AWAITING_DELIVERY" and task.due_date == today(7)     # no date: a week
    ok(client.post(f"/api/purchase-orders/{order['id']}/cancel", json={"reason": "Not needed"}))
    [task] = system_tasks(db, a.campus.id)
    assert task.status == "DONE" and "cancelled" in task.staff_note
    assert db.query(Notification).filter(Notification.title.like("Delivery reached%")).count() == 0


# ---------------- Admin-assigned tasks ----------------

def test_admin_assigns_to_kitchen_manager_who_comments_attaches_and_completes(client, db, world):
    a, b = world.a, world.b
    act_as(client, a.admin)
    task = ok(client.post(T, json={"title": "Prepare the audit file", "description": "Bills of November",
                                   "category": "GENERAL", "priority": "HIGH", "assigned_to": a.manager.id,
                                   "due_date": today(3).isoformat()}), 201)
    assert task["source"] == "ADMIN" and task["created_by_name"] == a.admin.full_name
    ok(client.post(f"{T}/{task['id']}/attachments", files={"file": ("brief.png", PNG, "image/png")}), 201)

    act_as(client, a.manager)
    mine = ok(client.get(T, params={"mine": True, "source": "ADMIN"}))["items"]
    assert [t["id"] for t in mine] == [task["id"]] and mine[0]["attachments"] == 1
    started = ok(client.post(f"{T}/{task['id']}/status", json={"status": "IN_PROGRESS", "version": 1}))
    ok(client.post(f"{T}/{task['id']}/comments", json={"body": "Half the bills are scanned."}), 201)
    ok(client.post(f"{T}/{task['id']}/attachments", files={"file": ("scan.png", PNG + b"1", "image/png")}), 201)
    assert client.post(f"{T}/{task['id']}/attachments", files={"file": ("x.txt", b"hello", "text/plain")}).status_code == 415
    assert client.post(f"{T}/{task['id']}/status",
                       json={"status": "CANCELLED", "version": started["version"]}).status_code == 403
    done = ok(client.post(f"{T}/{task['id']}/status", json={"status": "DONE", "version": started["version"],
                                                            "note": "All scanned."}))
    assert done["resolution"] == "MANUAL" and done["completed_at"]

    act_as(client, a.admin)                                             # the Admin reviews it
    activity = ok(client.get(f"{T}/{task['id']}/activity"))
    assert [c["body"] for c in activity["comments"]] == ["Half the bills are scanned."]
    assert [f["file_name"] for f in activity["attachments"]] == ["brief.png", "scan.png"]
    file = client.get(f"{T}/{task['id']}/attachments/{activity['attachments'][0]['id']}/file")
    assert file.status_code == 200 and file.content == PNG
    actions = [r.action for r in db.query(AuditLog).filter_by(entity_type="STAFF_TASK", entity_id=task["id"]).order_by(AuditLog.id)]
    assert actions == ["CREATE", "ATTACH", "STATUS", "COMMENT", "ATTACH", "STATUS"]

    # STAFF and other campuses never reach it.
    act_as(client, a.staff)
    assert client.get(f"{T}/{task['id']}/activity").status_code == 404
    assert client.post(f"{T}/{task['id']}/comments", json={"body": "hi"}).status_code == 404
    act_as(client, b.admin)
    assert client.get(f"{T}/{task['id']}/activity").status_code == 404
    assert client.get(f"{T}/{task['id']}/attachments/{activity['attachments'][0]['id']}/file").status_code == 404
    assert db.query(TaskAttachment).count() == 2


def test_system_tasks_need_a_manager_or_admin(db, world, client):
    a = world.a
    db.query(type(a.manager)).filter_by(id=a.manager.id).update({"is_active": False})
    db.commit()
    set_minimum(db, a.item, "5")
    operations.sync_system_tasks(db, a.campus.id)
    assert [t.assigned_to for t in system_tasks(db, a.campus.id)] == [a.admin.id]       # no active manager: Admin


# ---------------- alerts, dashboard, analysis ----------------

def test_operational_alerts_are_live_permissioned_and_campus_isolated(client, db, world):
    a, b = world.a, world.b
    set_minimum(db, a.item, "20")
    act_as(client, a.manager)
    ok(buy(client, a, "AL-1", [{"item_id": a.item.id, "quantity": "5", "unit_rate": "50",
                                "expiry_date": today(-1).isoformat()}]), 201)
    alerts = ok(client.get(f"{O}/alerts"))
    assert alerts["counts"] == {"LOW_STOCK": 1, "EXPIRED": 1}
    assert {i["severity"] for i in alerts["items"]} == {"CRITICAL", "MEDIUM"}
    assert all(i["link"].startswith("/dashboard/") for i in alerts["items"])
    assert ok(client.get(f"{O}/alerts", params={"type": "EXPIRED"}))["items"][0]["details"]["reference"] == "AL-1"
    act_as(client, a.staff)
    assert client.get(f"{O}/alerts").status_code == 403
    grant(db, a.staff, a.admin, "alert.read")
    assert ok(client.get(f"{O}/alerts"))["counts"]["LOW_STOCK"] == 1
    act_as(client, b.admin)
    assert ok(client.get(f"{O}/alerts"))["items"] == []


def test_dashboard_figures_come_from_records(client, db, world):
    a, b = world.a, world.b
    set_minimum(db, a.item, "20")
    act_as(client, a.manager)
    ok(buy(client, a, "D-1", [{"item_id": a.item.id, "quantity": "10", "unit_rate": "50"}]), 201)
    ok(buy(client, a, "D-2", [{"item_id": a.item.id, "quantity": "4", "unit_rate": "60"}], day=today(-1)), 201)
    ok(consume(client, a.item, "3"), 201)
    for meal_type, headcount in (("BREAKFAST", 300), ("LUNCH", 410)):
        db.add(DailyMealRecord(campus_id=a.campus.id, meal_date=today(), meal_type=meal_type, menu_item="Rice",
                               headcount=headcount, created_by=a.manager.id, created_at=datetime.now(timezone.utc),
                               updated_at=datetime.now(timezone.utc)))
    db.commit()
    data = ok(client.get(f"{O}/dashboard", params={"date_from": today(-6).isoformat(), "date_to": today().isoformat()}))
    k = data["kpis"]
    assert (k["total_items"], k["low_stock_items"], k["today_headcount"], k["pending_tasks"]) == (1, 1, 710, 1)
    # 11 kg left at the weighted average cost (500 + 240) / 14.
    assert Decimal(k["stock_value"]) == (Decimal("11") * Decimal("740") / Decimal("14")).quantize(Decimal("0.01"))
    purchases = data["charts"]["purchases"]
    assert purchases["total"] == "740.00" and data["period"]["granularity"] == "day" and len(purchases["points"]) == 7
    assert {p["period"]: p["amount"] for p in purchases["points"]}[today(-1).isoformat()] == "240.00"
    assert {s["session"]: s["headcount"] for s in data["charts"]["headcount"]["by_session"]} == {
        "BREAKFAST": 300, "LUNCH": 410, "SNACK": 0, "DINNER": 0}
    assert Decimal(data["charts"]["consumption"]["total"]) > 0
    assert data["lists"]["pending_tasks"][0]["source"] == "SYSTEM"
    # Pie charts (5 Dec 2026): spend by category, paid vs owed, open tasks by state.
    assert [(c["category"], c["amount"]) for c in purchases["by_category"]] == [(a.category.name, "740.00")]
    assert purchases["payment"] == {"paid": "0.00", "outstanding": "740.00"}
    assert data["charts"]["tasks"] == {"open": 1, "in_progress": 0, "overdue": 0}
    assert "recent_activity" not in data["lists"]
    assert [p["reference"] for p in data["lists"]["recent_purchases"]][:2] == ["D-1", "D-2"]
    assert client.get(f"{O}/dashboard", params={"date_from": today().isoformat(),
                                                "date_to": today(-1).isoformat()}).status_code == 422
    # Another campus sees its own (empty) figures; STAFF see only what their grants allow.
    act_as(client, b.admin)
    other = ok(client.get(f"{O}/dashboard"))
    assert other["kpis"]["low_stock_items"] == 0 and other["charts"]["purchases"]["total"] == "0.00"
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "dashboard.read")
    staff_view = ok(client.get(f"{O}/dashboard"))
    assert "stock_value" not in staff_view["kpis"] and "purchases" not in staff_view["charts"]


def test_analysis_topics_follow_permissions(client, db, world):
    a = world.a
    act_as(client, a.manager)
    ok(buy(client, a, "AN-1", [{"item_id": a.item.id, "quantity": "10", "unit_rate": "50"}]), 201)
    for topic in ("headcount", "inventory", "purchases", "outsourced", "consumption"):
        body = ok(client.get(f"{O}/analysis/{topic}"))
        assert body["topic"] == topic and body["period"]["granularity"] == "day"
    assert ok(client.get(f"{O}/analysis/purchases"))["total"] == "500.00"
    act_as(client, a.staff)
    assert client.get(f"{O}/analysis/purchases").status_code == 403
    grant(db, a.staff, a.admin, "purchase_bill.read")
    assert client.get(f"{O}/analysis/purchases").status_code == 200


def test_admin_information_pages_are_admin_only(client, world):
    a = world.a
    act_as(client, a.admin)
    assert ok(client.get(f"{O}/admin/system"))["copilot_enabled"] is False
    assert ok(client.get(f"{O}/admin/erp"))["provider"] == "MOCK"
    assert ok(client.get(f"{O}/admin/campus"))["code"] == a.campus.code
    act_as(client, a.manager)
    for path in ("system", "erp", "campus"):
        assert client.get(f"{O}/admin/{path}").status_code == 403


# ---------------- meal plans removed ----------------

def test_meal_plans_are_removed(client, world):
    act_as(client, world.a.admin)
    assert client.get("/api/meal-plans").status_code == 404
    assert client.get("/api/meal-plans/options").status_code == 404
    keys = {r["key"] for r in client.get("/api/reports/catalog").json().get("reports", [])} \
        if isinstance(client.get("/api/reports/catalog").json(), dict) else set()
    assert "planned_vs_actual" not in keys
    act_as(client, world.a.manager)
    assert not any(c.startswith("meal_plan.") for c in client.get("/api/authorization/me").json()["permissions"])
    assert client.get("/api/portion-standards").status_code == 200      # portion standards stay


def test_system_tasks_do_not_count_as_waiting_for_acknowledgement(client, db, world):
    a = world.a
    set_minimum(db, a.item, "20")
    operations.sync_system_tasks(db, a.campus.id)
    act_as(client, a.admin)
    ok(client.post(T, json={"title": "Check the freezer", "category": "GENERAL", "assigned_to": a.manager.id}), 201)
    act_as(client, a.manager)
    summary = ok(client.get(f"{T}/summary"))
    assert (summary["unacknowledged"], summary["system_open"], summary["active"]) == (1, 1, 2)
    assert [t["title"] for t in summary["latest"]] == ["Check the freezer"]


# ---------------- bill PDF (5 Dec 2026) ----------------

def test_a_bill_downloads_as_a_pdf_invoice_for_its_campus_only(client, db, world):
    a, b = world.a, world.b
    act_as(client, a.manager)
    bill = ok(buy(client, a, "PDF-1", [{"item_id": a.item.id, "quantity": "10", "unit_rate": "50"}]), 201)
    response = client.get(f"/api/purchases/{bill['id']}/pdf")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF") and len(response.content) > 1500
    assert 'filename="bill-PDF-1.pdf"' in response.headers["content-disposition"]
    act_as(client, b.admin)                                             # another campus: not found
    assert client.get(f"/api/purchases/{bill['id']}/pdf").status_code == 404
    act_as(client, a.staff)                                             # no bill permission
    assert client.get(f"/api/purchases/{bill['id']}/pdf").status_code == 403
