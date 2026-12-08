"""Alert, alert-rule and notification permissions (migration f6b2d8e4a1c9,
M6, 1 Dec 2026): each code independently, what STAFF can never get, how
grants are saved and restored, campus isolation, and unchanged ADMIN and
KITCHEN_MANAGER access."""

import pytest

from app.api.dependencies import KITCHEN_MANAGER_PERMISSIONS, STAFF_ASSIGNABLE_PERMISSIONS, STAFF_EXCLUDED_PERMISSIONS
from app.models.authorization import Permission, StaffAccessAssignment
from app.models.kitchen_ops import Alert, AlertRule, Notification

from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401

NEW = ["alert.read", "alert.acknowledge", "alert.resolve", "alert_rule.read", "alert_rule.create", "alert_rule.update",
       "alert_rule.delete", "notification.read", "notification.update"]
STAFF_OK = {"alert.read", "alert.acknowledge", "alert.resolve", "alert_rule.read", "notification.read", "notification.update"}
RULE = {"name": "Low stock", "condition_type": "LOW_STOCK", "severity": "LOW", "notify_managers": True}


def make_alert(db, place, title="Rice low"):
    rule = AlertRule(campus_id=place.campus.id, name=f"Rule {title}", condition_type="LOW_STOCK", severity="LOW",
                     is_enabled=True, send_email=False, notify_managers=False, notify_in_app=False,
                     recipient_user_ids=[], created_by=place.admin.id)
    db.add(rule)
    db.flush()
    alert = Alert(campus_id=place.campus.id, rule_id=rule.id, subject_key=f"item:{title}", title=title, message="m",
                  severity="LOW", status="OPEN", context={})
    db.add(alert)
    db.commit()
    return rule, alert


def notify(db, user, title="Hello"):
    n = Notification(campus_id=user.campus_id, user_id=user.id, title=title, body="b")
    db.add(n)
    db.commit()
    return n


def test_registry_keys_and_staff_limits():
    assert set(NEW) <= KITCHEN_MANAGER_PERMISSIONS                       # KM keeps full access
    assert {c for c in NEW if c in STAFF_ASSIGNABLE_PERMISSIONS} == STAFF_OK
    assert {"alert_rule.create", "alert_rule.update", "alert_rule.delete"} <= STAFF_EXCLUDED_PERMISSIONS
    assert not (STAFF_OK & STAFF_EXCLUDED_PERMISSIONS)


def test_staff_has_nothing_by_default(client, db, world):
    a = world.a
    make_alert(db, a)
    notify(db, a.staff)
    act_as(client, a.staff)
    for path in ("/api/alerts", "/api/alerts/rules", "/api/alerts/options", "/api/notifications"):
        assert client.get(path).status_code == 403, path
    assert db.query(StaffAccessAssignment).filter_by(staff_user_id=a.staff.id).count() == 0


@pytest.mark.parametrize("code", sorted(STAFF_OK))
def test_each_staff_permission_unlocks_only_its_own_action(client, db, world, code):
    a = world.a
    rule, alert = make_alert(db, a)
    mine = notify(db, a.staff)
    grant(db, a.staff, a.admin, code)
    act_as(client, a.staff)
    results = {
        "alert.read": client.get("/api/alerts").status_code,
        "alert_rule.read": client.get("/api/alerts/rules").status_code,
        "notification.read": client.get("/api/notifications").status_code,
    }
    # Writes last, so reads above see the original state.
    results["alert.acknowledge"] = client.post(f"/api/alerts/{alert.id}/acknowledge").status_code
    results["alert.resolve"] = client.post(f"/api/alerts/{alert.id}/resolve", json={"note": "done"}).status_code
    results["notification.update"] = client.post(f"/api/notifications/{mine.id}/read").status_code
    for other, status in results.items():
        assert status == (200 if other == code else 403), (code, other, status)
    # Rule administration and the rule form's options never open for STAFF.
    assert client.get("/api/alerts/options").status_code == 403
    assert client.post("/api/alerts/rules", json=RULE).status_code == 403
    assert client.patch(f"/api/alerts/rules/{rule.id}/enabled", json={"is_enabled": False}).status_code == 403
    assert client.delete(f"/api/alerts/rules/{rule.id}").status_code == 403


def test_excluded_rule_codes_grant_nothing_even_if_a_row_exists(client, db, world):
    a = world.a
    rule, _alert = make_alert(db, a)
    for code in ("alert_rule.create", "alert_rule.update", "alert_rule.delete"):
        grant(db, a.staff, a.admin, code)                                   # an older or forged row
    act_as(client, a.staff)
    assert client.post("/api/alerts/rules", json=RULE).status_code == 403
    assert client.put(f"/api/alerts/rules/{rule.id}", json=RULE).status_code == 403
    assert client.delete(f"/api/alerts/rules/{rule.id}").status_code == 403


def test_admin_assigns_saves_and_restores_new_permissions_preserving_old_grants(client, db, world):
    a = world.a
    grant(db, a.staff, a.admin, "inventory.read")                          # existing grant, assignable
    grant(db, a.staff, a.admin, "purchase_order.read")                     # existing grant, not assignable
    before = {(x.permission_id, x.is_active) for x in db.query(StaffAccessAssignment).filter_by(staff_user_id=a.staff.id)}
    ids = {p.permission_code: p.id for p in db.query(Permission)}
    act_as(client, a.admin)
    modules = {m["code"]: m for m in client.get("/api/authorization/modules").json()}
    for code in ("alert", "alert_rule", "notification"):
        assert code in modules, code
    assignable = {p["permission_code"] for m in modules.values() for p in m["permissions"] if p["assignable"]}
    assert STAFF_OK <= assignable and not ({"alert_rule.create", "alert_rule.update", "alert_rule.delete"} & assignable)

    chosen = [ids["inventory.read"], ids["alert.read"], ids["alert.acknowledge"], ids["notification.read"]]
    saved = client.put(f"/api/authorization/staff/{a.staff.id}/permissions", json={"permission_ids": chosen})
    assert saved.status_code == 200, saved.text
    detail = client.get(f"/api/authorization/staff/{a.staff.id}").json()
    active = {p["permission_code"] for p in detail["permissions"] if p.get("effective", True) is not False}
    assert {"inventory.read", "alert.read", "alert.acknowledge", "notification.read"} <= active
    # The older non-assignable grant is kept exactly; nothing else was added.
    after = {(x.permission_id, x.is_active) for x in db.query(StaffAccessAssignment).filter_by(staff_user_id=a.staff.id)}
    assert before <= after
    assert len(after) == len(before) + 3
    # Non-assignable rule administration is refused by the assignment API.
    refused = client.put(f"/api/authorization/staff/{a.staff.id}/permissions",
                         json={"permission_ids": chosen + [ids["alert_rule.create"]]})
    assert refused.status_code == 422 and "alert_rule.create" in refused.text
    # Removing one revokes only that one.
    client.put(f"/api/authorization/staff/{a.staff.id}/permissions",
               json={"permission_ids": [ids["inventory.read"], ids["alert.read"]]})
    act_as(client, a.staff)
    assert client.get("/api/alerts").status_code == 200
    assert client.get("/api/notifications").status_code == 403


def test_campus_isolation(client, db, world):
    a, b = world.a, world.b
    _rule, alert = make_alert(db, a)
    other = notify(db, a.admin)
    for code in ("alert.read", "alert.acknowledge", "alert.resolve", "alert_rule.read", "notification.update"):
        grant(db, b.staff, b.admin, code)
    act_as(client, b.staff)
    assert client.get("/api/alerts", params={"status": "ALL"}).json()["total"] == 0
    assert client.get("/api/alerts/rules").json()["items"] == []
    assert client.post(f"/api/alerts/{alert.id}/acknowledge").status_code == 404
    assert client.post(f"/api/alerts/{alert.id}/resolve", json={}).status_code == 404
    assert client.post(f"/api/notifications/{other.id}/read").status_code == 404


def test_admin_and_kitchen_manager_access_unchanged(client, db, world):
    a = world.a
    for role in ("admin", "manager"):
        rule, alert = make_alert(db, a, title=f"For {role}")
        notify(db, getattr(a, role))
        act_as(client, getattr(a, role))
        for path in ("/api/alerts", "/api/alerts/rules", "/api/alerts/options", "/api/notifications", "/api/alerts/actions"):
            assert client.get(path).status_code == 200, (role, path)
        assert client.post(f"/api/alerts/{alert.id}/acknowledge").status_code == 200
        assert client.post(f"/api/alerts/{alert.id}/resolve", json={}).status_code == 200
        made = client.post("/api/alerts/rules", json={**RULE, "name": f"New {role}"})
        assert made.status_code == 201, made.text
        assert client.delete(f"/api/alerts/rules/{made.json()['id']}").status_code == 200   # no alerts yet
        assert client.delete(f"/api/alerts/rules/{rule.id}").status_code == 409             # has alert history
        assert client.post("/api/notifications/read-all").status_code == 200
