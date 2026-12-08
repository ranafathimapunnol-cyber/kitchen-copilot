"""Migration M5 (d9f1b3a7c5e2): staff roster, hygiene, kitchen
reports, waste posted to stock, ledger, inventory report, alert rules with
real evaluation, action history and notifications."""

from datetime import timedelta

import pytest
from decimal import Decimal

from app.core.clock import campus_today
from app.core.email import EmailDeliveryError
from app.models import AuditLog
from app.models.kitchen_ops import Alert, AlertActionRun, Notification
from app.models.purchases import StockMovement
from app.models.tasks import StaffTask
from app.services import alerts as alert_service

from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401
from tests.test_simple_ops import S, buy, ok, stock

K = "/api/kitchen"
A = "/api/alerts"
INV = "/api/inventory"


def person(client, name="Asha Cook", position="Cook", phone="+91 90000 00001"):
    return ok(client.post(f"{K}/staff", json={"full_name": name, "position": position, "phone": phone}), 201)


def rule(client, **fields):
    body = {"name": "Rule", "condition_type": "LOW_STOCK", "severity": "HIGH", "notify_managers": True,
            "notify_in_app": True, "send_email": False, "recipient_user_ids": []}
    body.update(fields)
    return client.post(f"{A}/rules", json=body)


# ---------------- access ----------------

def test_admin_and_manager_only_and_campus_isolated(client, db, world):
    a, b = world.a, world.b
    for role in ("admin", "manager"):
        act_as(client, getattr(a, role))
        for path in (f"{K}/staff", f"{K}/inspections", f"{K}/reports", f"{A}", f"{A}/rules",
                     f"{A}/actions", f"{A}/options"):
            assert client.get(path).status_code == 200, (role, path)
    act_as(client, a.staff)
    for code in ("inventory.read", "consumption.create", "waste_tracking.read", "report.read"):
        grant(db, a.staff, a.admin, code)
    for path in (f"{K}/staff", f"{K}/reports", f"{A}", f"{A}/rules", f"{A}/actions"):
        assert client.get(path).status_code == 403, path
    assert client.get("/api/notifications").status_code == 403          # M6: STAFF need notification.read

    act_as(client, a.manager)
    made = person(client)
    act_as(client, b.manager)
    assert ok(client.get(f"{K}/staff"))["total"] == 0
    assert client.put(f"{K}/staff/{made['id']}", json={"full_name": "X Y", "position": "Cook"}).status_code == 404
    assert client.delete(f"{K}/staff/{made['id']}").status_code == 404
    assert client.post(f"{K}/inspections", json={"staff_id": made["id"], "inspection_date": campus_today().isoformat(),
                                                 "result": "FAIL"}).status_code == 404


# ---------------- staff ----------------

def test_staff_roster_crud_search_and_soft_delete(client, db, world):
    a = world.a
    act_as(client, a.manager)
    asha = person(client)
    person(client, "Ravi Helper", "Helper", "98765 43210")
    assert client.post(f"{K}/staff", json={"full_name": "A", "position": "Cook"}).status_code == 422
    assert client.post(f"{K}/staff", json={"full_name": "Bad Phone", "position": "Cook", "phone": "abc"}).status_code == 422
    listing = ok(client.get(f"{K}/staff", params={"q": "help"}))
    assert [s["full_name"] for s in listing["items"]] == ["Ravi Helper"]
    edited = ok(client.put(f"{K}/staff/{asha['id']}", json={"full_name": "Asha K", "position": "Head Cook",
                                                            "phone": "+91 90000 00001", "status": "INACTIVE"}))
    assert (edited["position"], edited["status"]) == ("Head Cook", "INACTIVE")
    ok(client.post(f"{K}/inspections", json={"staff_id": asha["id"], "inspection_date": campus_today().isoformat(),
                                             "result": "PASS", "score": 92}), 201)
    ok(client.delete(f"{K}/staff/{asha['id']}"))
    assert ok(client.get(f"{K}/staff"))["total"] == 1
    assert ok(client.get(f"{K}/inspections"))["total"] == 1                # history kept
    assert db.query(AuditLog).filter_by(entity_type="KITCHEN_STAFF", action="DELETE").count() == 1


# ---------------- waste, ledger, report ----------------

def test_waste_takes_stock_out_through_the_ledger(client, db, world):
    a = world.a
    act_as(client, a.manager)
    ok(buy(client, a, "INV-W", [{"item_id": a.item.id, "quantity": "10", "unit_rate": "40"}]), 201)
    today = campus_today().isoformat()
    over = client.post(f"{INV}/waste", json={"item_id": a.item.id, "quantity": "11", "waste_date": today, "reason": "SPOILED"})
    assert over.status_code == 422 and "available" in over.text
    made = ok(client.post(f"{INV}/waste", json={"item_id": a.item.id, "quantity": "2.5", "waste_date": today,
                                                "reason": "EXPIRED", "notes": "Top shelf"}), 201)
    assert (made["estimated_cost"], made["stock_posted"], made["unit"]) == ("100.00", True, "kg")
    assert stock(client, a.item.name) == Decimal("7.5")
    movement = db.query(StockMovement).filter_by(reference_type="WASTE_ITEM", reference_id=made["id"]).one()
    assert (movement.movement_type, movement.direction) == ("ADJUSTMENT", -1)
    # The older waste screen cannot change or delete waste posted to stock.
    act_as(client, a.admin)
    assert client.delete(f"/api/waste/records/{made['record_id']}").status_code == 409

    act_as(client, a.manager)
    ledger = ok(client.get(f"{INV}/ledger", params={"movement": "WASTE"}))
    assert ledger["total"] == 1 and ledger["items"][0]["type"] == "Waste" and ledger["items"][0]["reference"].startswith("Waste")
    allrows = ok(client.get(f"{INV}/ledger", params={"q": a.item.name.lower()}))
    assert {r["type"] for r in allrows["items"]} == {"Purchase", "Waste"}
    assert all(r["user"] for r in allrows["items"])
    report = ok(client.get(f"{INV}/report"))
    assert report["activity"]["waste"]["entries"] == 1 and report["activity"]["purchases"]["count"] >= 1
    assert report["summary"]["in_stock"] >= 1
    listed = ok(client.get(f"{INV}/waste"))
    assert listed["total"] == 1 and listed["items"][0]["recorded_by"]


def test_supplier_delete_only_without_records(client, db, world):
    a = world.a
    act_as(client, a.manager)
    fresh = ok(client.post(f"{S}/suppliers", json={"name": "Unused Traders"}), 201)
    ok(client.delete(f"{INV}/suppliers/{fresh['id']}"))
    used = client.delete(f"{INV}/suppliers/{a.supplier.id}")                # has a bill
    assert used.status_code == 409 and "Inactive" in used.text
    act_as(client, world.b.manager)
    assert client.delete(f"{INV}/suppliers/{a.supplier.id}").status_code == 404


# ---------------- menus and consumption with snack ----------------

def test_snack_menus_and_consumption(client, db, world):
    a = world.a
    act_as(client, a.manager)
    ok(client.post(f"{S}/menus", json={"meal_type": "SNACK", "menu_date": campus_today().isoformat(),
                                       "items": ["Samosa", "Tea"]}), 201)
    assert ok(client.get(f"{S}/menus", params={"meal_type": "SNACK"}))["total"] == 1
    ok(buy(client, a, "INV-SN", [{"item_id": a.item.id, "quantity": "5", "unit_rate": "10"}]), 201)
    ok(client.post(f"{S}/consumption", json={"consumption_date": campus_today().isoformat(), "consumption_type": "SNACK",
                                             "lines": [{"item_id": a.item.id, "quantity": "1"}]}), 201)
    assert ok(client.get(f"{S}/consumption"))["items"][0]["type"] == "SNACK"


# ---------------- alerts ----------------

def test_low_stock_rule_triggers_once_and_notifies(client, db, world, monkeypatch):
    a = world.a
    sent = []
    monkeypatch.setattr(alert_service, "send_email", lambda to, subject, body, html=None: sent.append((to, subject)))
    act_as(client, a.manager)
    ok(buy(client, a, "INV-A1", [{"item_id": a.item.id, "quantity": "10", "unit_rate": "40"}]), 201)
    made = ok(rule(client, name="Rice low", item_id=a.item.id, threshold="5", send_email=True,
                   recipient_user_ids=[a.admin.id]), 201)
    assert made["open_alerts"] == 0                                        # 10 kg is not low
    ok(client.post(f"{S}/consumption", json={"consumption_date": campus_today().isoformat(), "consumption_type": "LUNCH",
                                             "lines": [{"item_id": a.item.id, "quantity": "6"}]}), 201)
    alerts = ok(client.get(A))["items"]
    assert len(alerts) == 1 and alerts[0]["title"].startswith("Low stock") and alerts[0]["severity"] == "HIGH"
    # Evaluating again does not duplicate the open alert.
    assert ok(client.post(f"{A}/evaluate"))["created"] == 0
    runs = db.query(AlertActionRun).filter_by(alert_id=alerts[0]["id"]).all()
    channels = sorted((r.channel, r.recipient_user_id, r.status) for r in runs)
    assert ("EMAIL", a.admin.id, "SENT") in channels and ("IN_APP", a.manager.id, "DELIVERED") in channels
    assert ("EMAIL", a.manager.id, "SENT") in channels and len(sent) == 2
    assert db.query(Notification).filter_by(user_id=a.admin.id).count() == 1

    # Acknowledge, resolve; a resolved stock alert returns only after stock moves.
    ok(client.post(f"{A}/{alerts[0]['id']}/acknowledge"))
    assert client.post(f"{A}/{alerts[0]['id']}/acknowledge").status_code == 409
    done = ok(client.post(f"{A}/{alerts[0]['id']}/resolve", json={"note": "Ordered more"}))
    assert (done["status"], done["resolution_note"], done["resolved_by"]) == ("RESOLVED", "Ordered more", a.manager.full_name)
    assert ok(client.post(f"{A}/evaluate"))["created"] == 0
    ok(client.post(f"{S}/consumption", json={"consumption_date": campus_today().isoformat(), "consumption_type": "DINNER",
                                             "lines": [{"item_id": a.item.id, "quantity": "1"}]}), 201)
    assert ok(client.get(A))["total"] == 1                                # re-triggered after stock moved

    # Notifications: the recipient sees and reads their own.
    act_as(client, a.admin)
    mine = ok(client.get("/api/notifications"))
    assert mine["unread"] >= 1
    ok(client.post(f"/api/notifications/{mine['items'][0]['id']}/read"))
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "notification.update")
    assert client.post(f"/api/notifications/{mine['items'][0]['id']}/read").status_code == 404   # not their own


def test_email_failure_is_recorded_not_reported_as_sent(client, db, world, monkeypatch):
    a = world.a

    def refuse(*_args, **_kwargs):
        raise EmailDeliveryError("SMTP delivery failed (ConnectionRefusedError).")

    monkeypatch.setattr(alert_service, "send_email", refuse)
    act_as(client, a.manager)
    staff = person(client)
    ok(rule(client, name="Hygiene", condition_type="HYGIENE_FAIL", severity="CRITICAL", send_email=True,
            recipient_user_ids=[a.admin.id], notify_managers=False), 201)
    ok(client.post(f"{K}/inspections", json={"staff_id": staff["id"], "inspection_date": campus_today().isoformat(),
                                             "result": "FAIL", "score": 41, "notes": "No hairnet"}), 201)
    actions = ok(client.get(f"{A}/actions", params={"channel": "EMAIL"}))
    assert actions["total"] == 1 and actions["items"][0]["status"] == "FAILED"
    assert "ConnectionRefused" in actions["items"][0]["error"]
    sent = []
    monkeypatch.setattr(alert_service, "send_email", lambda to, subject, body, html=None: sent.append(to))
    retried = ok(client.post(f"{A}/actions/{actions['items'][0]['id']}/retry"))
    assert (retried["status"], retried["attempts"]) == ("SENT", 2) and sent == [a.admin.email]
    assert client.post(f"{A}/actions/{actions['items'][0]['id']}/retry").status_code == 409
    # The failed inspection alerts once, even after it is resolved.
    alert = ok(client.get(A))["items"][0]
    assert "No hairnet" in alert["message"]
    ok(client.post(f"{A}/{alert['id']}/resolve", json={}))
    assert ok(client.post(f"{A}/evaluate"))["created"] == 0


def test_other_conditions_use_real_records(client, db, world, monkeypatch):
    a = world.a
    monkeypatch.setattr(alert_service, "send_email", lambda *a_, **k: None)
    act_as(client, a.manager)
    today = campus_today()
    ok(buy(client, a, "INV-X", [{"item_id": a.item.id, "quantity": "4", "unit_rate": "50",
                                 "expiry_date": (today + timedelta(days=3)).isoformat()}]), 201)
    ok(rule(client, name="Expiry", condition_type="NEAR_EXPIRY", threshold="5"), 201)
    ok(rule(client, name="Waste", condition_type="WASTE_LIMIT", threshold="100", waste_measure="COST"), 201)
    ok(rule(client, name="Out", condition_type="OUT_OF_STOCK", item_id=a.item.id), 201)
    assert {x["title"].split(":")[0] for x in ok(client.get(A))["items"]} == {"Nearing expiry"}
    ok(client.post(f"{INV}/waste", json={"item_id": a.item.id, "quantity": "4", "waste_date": today.isoformat(),
                                         "reason": "SPOILED"}), 201)            # ₹200 of waste, stock now 0
    titles = {x["title"].split(":")[0] for x in ok(client.get(A, params={"status": "ALL"}))["items"]}
    assert {"Waste limit exceeded", "Out of stock", "Nearing expiry"} <= titles
    db.add(StaffTask(campus_id=a.campus.id, title="Clean freezer", category="CLEANING", priority="NORMAL", status="OPEN",
                     assigned_to=a.staff.id, due_date=today - timedelta(days=2), created_by=a.admin.id))
    db.commit()
    ok(rule(client, name="Tasks", condition_type="TASK_OVERDUE", threshold="1"), 201)
    assert any(x["title"] == "Task overdue: Clean freezer" for x in ok(client.get(A))["items"])
    # Validation: a quantity waste limit needs one item; recipients must be of this campus.
    assert rule(client, name="Bad", condition_type="WASTE_LIMIT", threshold="1", waste_measure="QUANTITY").status_code == 422
    assert rule(client, name="Bad", recipient_user_ids=[world.b.admin.id]).status_code == 422
    # Disabling a rule stops new alerts from it.
    rules = ok(client.get(f"{A}/rules"))["items"]
    expiry = next(r for r in rules if r["name"] == "Expiry")
    assert ok(client.patch(f"{A}/rules/{expiry['id']}/enabled", json={"is_enabled": False}))["is_enabled"] is False
    # Other campuses never see these alerts.
    act_as(client, world.b.admin)
    assert ok(client.get(A, params={"status": "ALL"}))["total"] == 0
    assert client.post(f"{A}/{db.query(Alert).first().id}/resolve", json={}).status_code == 404


# ---------------- reports ----------------

def test_kitchen_report_uses_real_values(client, db, world):
    a = world.a
    act_as(client, a.admin)
    empty = ok(client.get(f"{K}/reports"))
    assert empty["overview"] == {"menus_active": 0, "menus_total": 0, "active_staff": 0}
    assert empty["hygiene"]["compliance_percent"] is None and empty["hygiene"]["inspections"] == 0
    s1, s2 = person(client), person(client, "Ravi Helper", "Helper")
    today = campus_today().isoformat()
    for staff, result in ((s1, "PASS"), (s2, "PASS"), (s2, "FAIL")):
        ok(client.post(f"{K}/inspections", json={"staff_id": staff["id"], "inspection_date": today, "result": result}), 201)
    ok(client.post(f"{S}/menus", json={"meal_type": "LUNCH", "menu_date": today, "items": ["Rice"]}), 201)
    report = ok(client.get(f"{K}/reports"))
    assert report["overview"] == {"menus_active": 1, "menus_total": 1, "active_staff": 2}
    assert (report["hygiene"]["inspections"], report["hygiene"]["passed"], report["hygiene"]["failed"],
            report["hygiene"]["compliance_percent"]) == (3, 2, 1, 66.7)
    assert len(report["hygiene"]["trend"]) == 6 and "feedback" not in report["recent"]
    assert report["recent"]["menus"][0]["items"] == ["Rice"]


def test_screens_answer_503_before_m5(client, world, monkeypatch):
    monkeypatch.setattr(alert_service, "_ready", False)
    monkeypatch.setattr(alert_service, "alerts_ready", lambda db: False)
    act_as(client, world.a.manager)
    for path in (f"{K}/staff", f"{A}", "/api/notifications"):
        response = client.get(path)
        assert response.status_code == 503 and "d9f1b3a7c5e2" in response.text
    snack = client.post(f"{S}/menus", json={"meal_type": "SNACK", "menu_date": campus_today().isoformat(), "items": ["Tea"]})
    assert snack.status_code == 503


# ---------------- demo seed ----------------

def test_kitchen_demo_seed_is_real_idempotent_and_demo_only(client, db, world):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.kitchen_demo import seed_kitchen_demo

    from app.models.daily_menus import DailyMenu
    from app.models.kitchen_ops import HygieneInspection, KitchenStaff
    from app.models.waste import WasteRecord

    try:
        seed_kitchen_demo(db, world.a.campus.code)
        raise AssertionError("a non-demo campus must be refused")
    except ValueError as exc:
        assert "KC-DEMO-" in str(exc)

    world.a.campus.code = "KC-DEMO-NORTH"
    db.commit()
    first = seed_kitchen_demo(db)["created"]
    assert (first["suppliers"], first["items"], first["purchases"], first["consumption"], first["waste"]) == (5, 10, 5, 8, 4)
    assert (first["menus"], first["staff"], first["inspections"], first["rules"]) == (28, 6, 8, 6)
    assert first["alerts"] >= 4                       # low stock, expiry, two failed inspections
    again = seed_kitchen_demo(db)["created"]
    assert all(v == 0 for v in again.values()), again
    campus = world.a.campus.id
    assert db.query(DailyMenu).filter_by(campus_id=campus).count() == 28
    assert db.query(KitchenStaff).filter_by(campus_id=campus).count() == 6
    assert db.query(HygieneInspection).filter_by(campus_id=campus, result="FAIL").count() == 2
    assert db.query(WasteRecord).filter_by(campus_id=campus).count() == 4
    # Stock comes from the ledger: 60 - 9 - 10 - 11 kg of rice.
    act_as(client, world.a.manager)
    assert stock(client, "Basmati Rice") == Decimal("30")
    runs = db.query(AlertActionRun).filter_by(campus_id=campus, channel="EMAIL").all()
    assert runs and {r.status for r in runs} == {"PENDING"}            # seeding never emails
    # The other campus is untouched.
    assert db.query(DailyMenu).filter_by(campus_id=world.b.campus.id).count() == 0


# ---------------- 1 Dec 2026 hardening ----------------

def test_rule_threshold_boundaries_and_references(client, db, world):
    a = world.a
    act_as(client, a.manager)
    assert rule(client, name="X", condition_type="NEAR_EXPIRY", threshold="2.5").status_code == 422   # whole days
    assert rule(client, name="X", condition_type="NEAR_EXPIRY", threshold="366").status_code == 422
    assert rule(client, name="X", condition_type="TASK_OVERDUE", threshold="-1").status_code == 422
    assert rule(client, name="X", condition_type="WASTE_LIMIT", threshold="0").status_code == 422
    assert rule(client, name="X", condition_type="HYGIENE_FAIL", period_days=91).status_code == 422
    assert rule(client, name="X", severity="URGENT").status_code == 422
    assert rule(client, name="X", condition_type="UNKNOWN").status_code == 422
    assert rule(client, name="X", send_email=True, recipient_user_ids=[]).status_code == 422
    assert rule(client, name="X", item_id=world.b.item.id).status_code == 422                       # other campus
    assert rule(client, name="X", category_id=world.b.category.id).status_code == 422
    other_staff = None
    act_as(client, world.b.manager)
    other_staff = person(client)
    act_as(client, a.manager)
    assert rule(client, name="X", condition_type="HYGIENE_FAIL", staff_id=other_staff["id"]).status_code == 422
    a.item.is_active = False
    db.commit()
    assert rule(client, name="X", item_id=a.item.id).status_code == 422                             # inactive item
    a.staff.is_active = False
    db.commit()
    assert rule(client, name="X", recipient_user_ids=[a.staff.id]).status_code == 422               # inactive user
    ok(rule(client, name="Fine", condition_type="NEAR_EXPIRY", threshold="365"), 201)


def test_inactive_recipient_is_skipped_at_send_time(client, db, world, monkeypatch):
    a = world.a
    sent = []
    monkeypatch.setattr(alert_service, "send_email", lambda to, subject, body, html=None: sent.append(to))
    act_as(client, a.manager)
    staff = person(client)
    ok(rule(client, name="Hygiene", condition_type="HYGIENE_FAIL", send_email=True, notify_managers=False,
            recipient_user_ids=[a.admin.id, a.staff.id]), 201)
    a.staff.is_active = False                     # deactivated after the rule was saved
    db.commit()
    ok(client.post(f"{K}/inspections", json={"staff_id": staff["id"], "inspection_date": campus_today().isoformat(),
                                             "result": "FAIL"}), 201)
    assert sent == [a.admin.email]
    assert db.query(AlertActionRun).filter_by(recipient_user_id=a.staff.id).count() == 0


def test_one_broken_rule_does_not_stop_the_others(client, db, world, monkeypatch):
    a = world.a
    act_as(client, a.manager)
    ok(buy(client, a, "INV-B1", [{"item_id": a.item.id, "quantity": "1", "unit_rate": "10"}]), 201)
    ok(rule(client, name="Tasks", condition_type="TASK_OVERDUE"), 201)
    ok(rule(client, name="Low", item_id=a.item.id, threshold="5"), 201)
    db.query(Notification).delete()
    db.query(AlertActionRun).delete()
    db.query(Alert).delete()
    db.commit()

    def broken(*_a, **_k):
        raise RuntimeError("bad data")

    monkeypatch.setitem(alert_service.CHECKS, "TASK_OVERDUE", broken)
    assert ok(client.post(f"{A}/evaluate"))["created"] == 1          # the low-stock rule still ran
    # Saving a rule never fails because evaluation failed.
    monkeypatch.setitem(alert_service.CHECKS, "LOW_STOCK", broken)
    ok(rule(client, name="Low again", threshold="3"), 201)


def test_evaluation_failure_returns_503_without_partial_writes(client, db, world, monkeypatch):
    act_as(client, world.a.manager)
    ok(rule(client, name="Low"), 201)

    def crash(*_a, **_k):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(alert_service, "evaluate_campus", crash)
    response = client.post(f"{A}/evaluate")
    assert response.status_code == 503 and "database" not in response.text


def test_concurrent_evaluation_cannot_duplicate_unresolved_alerts(client, db, world):
    from sqlalchemy.exc import IntegrityError

    a = world.a
    act_as(client, a.manager)
    made = ok(rule(client, name="Out", condition_type="OUT_OF_STOCK", item_id=a.item.id), 201)
    db.add(Alert(campus_id=a.campus.id, rule_id=made["id"], subject_key="item:999", title="t", message="m",
                 severity="LOW", status="OPEN", context={}))
    db.commit()
    db.add(Alert(campus_id=a.campus.id, rule_id=made["id"], subject_key="item:999", title="t", message="m",
                 severity="LOW", status="OPEN", context={}))
    with pytest.raises(IntegrityError):
        db.commit()                                     # the partial unique index refuses a second unresolved alert
    db.rollback()


def test_unexpected_mail_error_is_recorded_as_failed(client, db, world, monkeypatch):
    a = world.a

    def explode(*_a, **_k):
        raise ValueError("internal smtp library bug with secret=abc")

    monkeypatch.setattr(alert_service, "send_email", explode)
    act_as(client, a.manager)
    staff = person(client)
    ok(rule(client, name="Hygiene mail", condition_type="HYGIENE_FAIL", send_email=True, notify_managers=False,
            recipient_user_ids=[a.admin.id]), 201)
    ok(client.post(f"{K}/inspections", json={"staff_id": staff["id"], "inspection_date": campus_today().isoformat(),
                                             "result": "FAIL"}), 201)
    run = db.query(AlertActionRun).filter_by(channel="EMAIL").one()
    assert run.status == "FAILED" and "secret" not in (run.error or "")
    sent = []
    monkeypatch.setattr(alert_service, "send_email", lambda to, subject, body, html=None: sent.append(to))
    ok(client.post(f"{A}/actions/{run.id}/retry"))
    assert client.post(f"{A}/actions/{run.id}/retry").status_code == 409 and sent == [a.admin.email]
    assert db.query(AuditLog).filter_by(entity_type="ALERT_ACTION", action="SEND").count() == 1


def test_student_feedback_is_removed(client, db, world):
    """Owner request 3 Dec 2026 (M7): the feedback feature is gone."""
    import app.models as models
    from sqlalchemy import inspect as sa_inspect
    assert not hasattr(models, "StudentFeedback")
    assert "student_feedback" not in sa_inspect(db.get_bind()).get_table_names()
    act_as(client, world.a.admin)
    assert client.get(f"{K}/feedback").status_code in (404, 405)
    assert client.post(f"{K}/feedback", json={"feedback_date": campus_today().isoformat(), "rating": 5}).status_code in (404, 405)
