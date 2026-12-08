"""Owner request 3 Dec 2026 (migration a1f5c7e3b9d2, M7): the weekly menu
(one menu per day and session), the simple daily meal log, and the global
Tasks folder (Kitchen Managers assign, everyone sees and acknowledges their
own tasks, new assignments notify)."""

from datetime import timedelta

from app.core.clock import campus_today
from app.models import AuditLog, User
from app.models.daily_menus import DailyMealRecord
from app.models.kitchen_ops import Notification
from app.models.tasks import StaffTask
from app.models.user import UserRole

from tests.test_operational_authority import PASSWORD_HASH, act_as, client, db, grant, world  # noqa: F401
from tests.test_simple_ops import S, ok

D = "/api/daily-meals"
T = "/api/tasks"


def today(days=0):
    return (campus_today() + timedelta(days=days)).isoformat()


def menu(client, meal_type="LUNCH", day=None, items=("Rice", "Sambar")):
    return client.post(f"{S}/menus", json={"meal_type": meal_type, "menu_date": day or today(), "items": list(items)})


def meal(client, meal_type="LUNCH", item="Rice", headcount=120, day=None):
    return client.post(D, json={"meal_date": day or today(), "meal_type": meal_type, "menu_item": item,
                                "headcount": headcount})


# ---------------- weekly menu ----------------

def test_one_menu_per_day_and_session(client, world):
    act_as(client, world.a.manager)
    lunch = ok(menu(client), 201)
    again = menu(client, items=("Biryani",))
    assert again.status_code == 409 and "already exists" in again.json()["detail"]
    dinner = ok(menu(client, "DINNER", items=("Chapati",)), 201)
    ok(menu(client, "SNACK", items=("Tea",)), 201)
    # Moving the dinner menu onto the lunch slot is refused; editing it in place is fine.
    moved = client.put(f"{S}/menus/{dinner['id']}", json={"meal_type": "LUNCH", "menu_date": today(), "items": ["X"]})
    assert moved.status_code == 409
    ok(client.put(f"{S}/menus/{lunch['id']}", json={"meal_type": "LUNCH", "menu_date": today(), "items": ["Rice", "Dal"]}))
    week = ok(client.get(f"{S}/menus", params={"date_from": today(-3), "date_to": today(3), "page_size": 100}))
    assert {(m["meal_type"], tuple(m["items"])) for m in week["items"]} == {
        ("LUNCH", ("Rice", "Dal")), ("DINNER", ("Chapati",)), ("SNACK", ("Tea",))}
    # Another campus may use the same date and session.
    act_as(client, world.b.admin)
    ok(menu(client), 201)


# ---------------- daily meals ----------------

def test_daily_meal_recording_history_and_audit(client, db, world):
    a = world.a
    act_as(client, a.manager)
    ok(menu(client, "LUNCH", items=("Veg Biryani", "Raita")), 201)
    items = ok(client.get(f"{D}/menu-items", params={"meal_date": today(), "meal_type": "LUNCH"}))
    assert items == {"items": ["Veg Biryani", "Raita"], "has_menu": True}
    assert ok(client.get(f"{D}/menu-items", params={"meal_date": today(), "meal_type": "DINNER"}))["has_menu"] is False

    first = ok(meal(client, "LUNCH", "Veg Biryani", 310), 201)
    assert (first["meal_date"], first["meal_type"], first["menu_item"], first["headcount"]) == (today(), "LUNCH", "Veg Biryani", 310)
    assert set(first) == {"id", "meal_date", "meal_type", "menu_item", "headcount", "created_at", "updated_at"}
    ok(meal(client, "LUNCH", "Raita", 300), 201)
    ok(meal(client, "BREAKFAST", "Idli", 280, day=today(-1)), 201)
    dup = meal(client, "LUNCH", "veg  biryani", 5)                        # same item, any case or spacing
    assert dup.status_code == 409 and "already recorded" in dup.json()["detail"]
    assert meal(client, day=today(1)).status_code == 422                 # not in the future
    assert meal(client, headcount=-1).status_code == 422
    assert meal(client, meal_type="SUPPER").status_code == 422

    history = ok(client.get(D))
    assert [(r["meal_date"], r["meal_type"], r["menu_item"]) for r in history["items"]] == [
        (today(), "LUNCH", "Raita"), (today(), "LUNCH", "Veg Biryani"), (today(-1), "BREAKFAST", "Idli")]
    assert history["total"] == 3 and history["headcount_total"] == 890
    assert ok(client.get(D, params={"date_from": today(), "date_to": today()}))["total"] == 2

    edited = ok(client.put(f"{D}/{first['id']}", json={"meal_date": today(), "meal_type": "LUNCH",
                                                       "menu_item": "Veg Biryani", "headcount": 315}))
    assert edited["headcount"] == 315
    assert client.put(f"{D}/{first['id']}", json={"meal_date": today(), "meal_type": "LUNCH", "menu_item": "Raita",
                                                  "headcount": 1}).status_code == 409
    ok(client.delete(f"{D}/{first['id']}"))
    actions = [r.action for r in db.query(AuditLog).filter_by(entity_type="DAILY_MEAL_RECORD").order_by(AuditLog.id)]
    assert actions == ["CREATE", "CREATE", "CREATE", "UPDATE", "DELETE"]


def test_daily_meal_permissions_and_isolation(client, db, world):
    a, b = world.a, world.b
    act_as(client, a.admin)
    entry = ok(meal(client), 201)
    act_as(client, a.staff)
    assert client.get(D).status_code == 403
    assert meal(client, item="Dal").status_code == 403
    grant(db, a.staff, a.admin, "meal.read")
    grant(db, a.staff, a.admin, "meal.create")
    assert ok(client.get(D))["total"] == 1
    ok(meal(client, item="Dal"), 201)
    assert client.put(f"{D}/{entry['id']}", json={"meal_date": today(), "meal_type": "LUNCH", "menu_item": "Rice",
                                                  "headcount": 1}).status_code == 403          # no meal.update
    assert client.delete(f"{D}/{entry['id']}").status_code == 403                             # managers only
    act_as(client, b.admin)
    assert ok(client.get(D))["total"] == 0
    assert client.put(f"{D}/{entry['id']}", json={"meal_date": today(), "meal_type": "LUNCH", "menu_item": "Rice",
                                                  "headcount": 1}).status_code == 404
    assert client.delete(f"{D}/{entry['id']}").status_code == 404
    ok(meal(client), 201)                                                # same slot on another campus
    assert db.query(DailyMealRecord).count() == 3


# ---------------- tasks ----------------

def task_body(assignee_id, **extra):
    return {"title": "Count the rice store", "category": "STOCK_COUNT", "assigned_to": assignee_id,
            "due_date": today(2), **extra}


def test_kitchen_manager_assigns_and_staff_acknowledges(client, db, world):
    a = world.a
    act_as(client, a.manager)
    task = ok(client.post(T, json=task_body(a.staff.id)), 201)
    assert task["created_by_name"] == a.manager.full_name and task["acknowledged_at"] is None
    note = db.query(Notification).filter_by(user_id=a.staff.id).one()
    assert note.title == "New task assigned" and "Count the rice store" in note.body and note.link == "/dashboard/tasks"
    # A Kitchen Manager assigns to Staff only.
    assert client.post(T, json=task_body(a.manager.id)).status_code == 422
    assert client.post(T, json=task_body(a.admin.id)).status_code == 422
    listing = ok(client.get(T))
    assert listing["can_manage"] is True and [s["id"] for s in listing["staff"]] == [a.staff.id]

    act_as(client, a.staff)                                               # no task grants at all
    summary = ok(client.get(f"{T}/summary"))
    assert (summary["active"], summary["unacknowledged"]) == (1, 1) and summary["latest"][0]["title"] == "Count the rice store"
    mine = ok(client.get(T))
    assert mine["can_manage"] is False and mine["can_update_own"] is False and mine["items"][0]["assigned_to_me"]
    acked = ok(client.post(f"{T}/{task['id']}/acknowledge"))
    assert acked["acknowledged_at"]
    assert client.post(f"{T}/{task['id']}/acknowledge").status_code == 409
    assert ok(client.get(f"{T}/summary"))["unacknowledged"] == 0
    # STAFF never create, edit, cancel or (without task.update) move tasks.
    assert client.post(T, json=task_body(a.staff.id)).status_code == 403
    assert client.put(f"{T}/{task['id']}", params={"version": 1}, json=task_body(a.staff.id)).status_code == 403
    assert client.post(f"{T}/{task['id']}/status", json={"status": "CANCELLED", "version": 1}).status_code == 403
    assert client.post(f"{T}/{task['id']}/status", json={"status": "IN_PROGRESS", "version": 1}).status_code == 403
    grant(db, a.staff, a.admin, "task.update")
    ok(client.post(f"{T}/{task['id']}/status", json={"status": "IN_PROGRESS", "version": 1}))

    actions = [r.action for r in db.query(AuditLog).filter_by(entity_type="STAFF_TASK").order_by(AuditLog.id)]
    assert actions == ["CREATE", "ACKNOWLEDGE", "STATUS"]


def test_reassignment_notifies_and_resets_acknowledgement(client, db, world):
    a = world.a
    other = User(campus_id=a.campus.id, full_name="Second Staff", email="second.staff@example.com",
                 password_hash=PASSWORD_HASH, role=UserRole.STAFF, is_active=True)
    db.add(other)
    db.commit()
    act_as(client, a.admin)
    task = ok(client.post(T, json=task_body(a.staff.id)), 201)
    act_as(client, a.staff)
    ok(client.post(f"{T}/{task['id']}/acknowledge"))
    act_as(client, a.admin)
    moved = ok(client.put(f"{T}/{task['id']}", params={"version": 1}, json=task_body(other.id)))
    assert moved["assigned_to"] == other.id and moved["acknowledged_at"] is None
    assert db.query(Notification).filter_by(user_id=other.id, title="Task reassigned to you").count() == 1
    act_as(client, a.staff)
    assert ok(client.get(f"{T}/summary"))["active"] == 0 and ok(client.get(T))["items"] == []
    act_as(client, other)
    assert ok(client.get(f"{T}/summary"))["unacknowledged"] == 1


def test_admin_assigns_to_a_kitchen_manager_who_sees_it_as_their_own(client, db, world):
    a = world.a
    act_as(client, a.admin)
    task = ok(client.post(T, json=task_body(a.manager.id, title="Approve the weekly menu")), 201)
    ok(client.post(T, json=task_body(a.staff.id)), 201)
    act_as(client, a.manager)
    assert [t["id"] for t in ok(client.get(T, params={"mine": True}))["items"]] == [task["id"]]
    assert ok(client.get(f"{T}/summary"))["unacknowledged"] == 1
    ok(client.post(f"{T}/{task['id']}/acknowledge"))
    # A Kitchen Manager cannot hand a task given to a Kitchen Manager to someone else.
    assert client.put(f"{T}/{task['id']}", params={"version": 1}, json=task_body(a.staff.id)).status_code == 403


def test_tasks_stay_campus_isolated(client, db, world):
    a, b = world.a, world.b
    act_as(client, a.manager)
    task = ok(client.post(T, json=task_body(a.staff.id)), 201)
    assert client.post(T, json=task_body(b.staff.id)).status_code == 422
    act_as(client, b.staff)
    assert ok(client.get(f"{T}/summary"))["active"] == 0 and ok(client.get(T))["items"] == []
    assert client.post(f"{T}/{task['id']}/acknowledge").status_code == 404
    act_as(client, b.manager)
    assert ok(client.get(T))["items"] == []
    assert client.put(f"{T}/{task['id']}", params={"version": 1}, json=task_body(b.staff.id)).status_code == 404
    assert client.post(f"{T}/{task['id']}/status", json={"status": "CANCELLED", "version": 1}).status_code == 404
    # 4 Dec 2026: an Admin sees only the tasks of their own campus, never all
    # campuses (list, summary, activity, edits and the system-task check).
    act_as(client, b.admin)
    assert ok(client.get(T))["items"] == [] and ok(client.get(T, params={"status": "ACTIVE"}))["items"] == []
    assert ok(client.get(T, params={"source": "ADMIN"}))["items"] == []
    assert client.get(f"{T}/{task['id']}/activity").status_code == 404
    assert client.put(f"{T}/{task['id']}", params={"version": 1}, json=task_body(b.staff.id)).status_code == 404
    assert not {s["id"] for s in ok(client.get(T))["staff"]} & {a.staff.id, a.manager.id}
    own = ok(client.post(T, json=task_body(b.staff.id)), 201)
    act_as(client, a.admin)
    listed = {t["id"] for t in ok(client.get(T))["items"]}
    assert task["id"] in listed and own["id"] not in listed
    act_as(client, a.manager)
    assert own["id"] not in {t["id"] for t in ok(client.get(T))["items"]}
    assert db.query(StaffTask).count() == 2


def test_managers_filter_tasks_by_person_within_their_campus(client, world):
    """5 Dec 2026: the Task page's "Assigned to" filter (All assignees, Me or
    one person) replaced "Everyone on this campus"; it never crosses campuses."""
    a, b = world.a, world.b
    act_as(client, a.admin)
    for_manager = ok(client.post(T, json=task_body(a.manager.id)), 201)
    act_as(client, a.manager)
    for_staff = ok(client.post(T, json=task_body(a.staff.id)), 201)
    assert {t["id"] for t in ok(client.get(T, params={"assigned_to": a.staff.id}))["items"]} == {for_staff["id"]}
    assert {t["id"] for t in ok(client.get(T, params={"mine": "true"}))["items"]} == {for_manager["id"]}
    assert {t["id"] for t in ok(client.get(T))["items"]} == {for_staff["id"], for_manager["id"]}
    act_as(client, b.admin)
    assert ok(client.get(T, params={"assigned_to": a.staff.id}))["items"] == []
    act_as(client, a.staff)                                           # staff only ever see their own
    assert {t["id"] for t in ok(client.get(T, params={"assigned_to": a.manager.id}))["items"]} == {for_staff["id"]}


# ---------------- follow-up fixes (3 Dec 2026) ----------------

def test_staff_never_write_menus_whatever_older_grants_exist(client, db, world):
    a = world.a
    act_as(client, a.manager)
    lunch = ok(menu(client), 201)
    for code in ("menu.read", "menu.create", "menu.update"):          # like the older grants Staff 1 holds
        grant(db, a.staff, a.admin, code)
    act_as(client, a.staff)
    me = ok(client.get("/api/authorization/me"))["permissions"]
    assert "menu.read" in me and "menu.create" not in me and "menu.update" not in me
    assert ok(client.get(f"{S}/menus"))["total"] == 1                # viewing is kept
    assert menu(client, "DINNER").status_code == 403
    assert client.put(f"{S}/menus/{lunch['id']}", json={"meal_type": "LUNCH", "menu_date": today(),
                                                       "items": ["X"]}).status_code == 403
    assert client.delete(f"{S}/menus/{lunch['id']}").status_code == 403
    assert client.get("/api/master/menus").status_code == 200        # named menus: read only
    assert client.post("/api/master/menus", json={"name": "Staff menu", "meal_session_id": 1}).status_code == 403
    # The grant rows stay as history.
    from app.models.authorization import Permission, StaffAccessAssignment
    kept = (db.query(Permission.permission_code).join(StaffAccessAssignment, StaffAccessAssignment.permission_id == Permission.id)
            .filter(StaffAccessAssignment.staff_user_id == a.staff.id, StaffAccessAssignment.is_active.is_(True)).all())
    assert {"menu.create", "menu.update"} <= {k for (k,) in kept}
    act_as(client, a.manager)                                         # managers unchanged
    ok(menu(client, "DINNER"), 201)
    act_as(client, a.admin)
    ok(client.delete(f"{S}/menus/{lunch['id']}"))


def test_kitchen_manager_can_edit_only_tasks_assigned_to_staff(client, world):
    a = world.a
    act_as(client, a.admin)
    km_task = ok(client.post(T, json=task_body(a.manager.id, title="Approve the weekly menu")), 201)
    staff_task = ok(client.post(T, json=task_body(a.staff.id)), 201)
    assert km_task["can_edit"] and staff_task["can_edit"]              # ADMIN edits both
    act_as(client, a.manager)
    flags = {t["id"]: t["can_edit"] for t in ok(client.get(T))["items"]}
    assert flags == {km_task["id"]: False, staff_task["id"]: True}
    same_assignee = task_body(a.manager.id, title="Renamed")
    assert client.put(f"{T}/{km_task['id']}", params={"version": 1}, json=same_assignee).status_code == 403
    ok(client.put(f"{T}/{staff_task['id']}", params={"version": 1}, json=task_body(a.staff.id, title="Count dal")))
    act_as(client, a.staff)
    assert all(t["can_edit"] is False for t in ok(client.get(T))["items"])


def test_task_notifications_reach_staff_without_notification_read(client, db, world):
    a, b = world.a, world.b
    other = User(campus_id=a.campus.id, full_name="Second Staff", email="second.staff2@example.com",
                 password_hash=PASSWORD_HASH, role=UserRole.STAFF, is_active=True)
    db.add(other)
    db.add(Notification(campus_id=a.campus.id, user_id=a.staff.id, title="Low stock", body="Rice is low",
                        link="/dashboard/alerts"))                    # an alert-type notification
    db.commit()
    act_as(client, a.manager)
    ok(client.post(T, json=task_body(a.staff.id)), 201)
    ok(client.post(T, json=task_body(other.id, title="Clean the store room")), 201)

    act_as(client, a.staff)                                            # no notification.read
    assert client.get("/api/notifications").status_code == 403
    notes = ok(client.get(f"{T}/notifications"))
    assert notes["unread"] == 1 and [n["title"] for n in notes["items"]] == ["New task assigned"]
    assert "Count the rice store" in notes["items"][0]["body"]          # only their own task, not the alert
    theirs = db.query(Notification).filter_by(user_id=other.id).one()
    assert client.post(f"{T}/notifications/{theirs.id}/read").status_code == 404
    alert_note = db.query(Notification).filter_by(user_id=a.staff.id, link="/dashboard/alerts").one()
    assert client.post(f"{T}/notifications/{alert_note.id}/read").status_code == 404
    ok(client.post(f"{T}/notifications/{notes['items'][0]['id']}/read"))
    assert ok(client.get(f"{T}/notifications"))["unread"] == 0
    db.expire_all()
    assert db.get(Notification, theirs.id).read_at is None and db.get(Notification, alert_note.id).read_at is None
    act_as(client, b.staff)
    assert ok(client.get(f"{T}/notifications"))["items"] == []


def test_older_unacknowledged_tasks_stay_unacknowledged(client, db, world):
    """Tasks from before acknowledgements existed are not marked acknowledged
    by anything but their assignee; they count as awaiting acknowledgement."""
    a = world.a
    old = StaffTask(campus_id=a.campus.id, title="Older task", category="GENERAL", priority="NORMAL", status="OPEN",
                    assigned_to=a.staff.id, created_by=a.admin.id, version=1)
    db.add(old)
    db.commit()
    act_as(client, a.staff)
    assert ok(client.get(f"{T}/summary"))["unacknowledged"] == 1
    assert ok(client.get(T))["items"][0]["acknowledged_at"] is None
    act_as(client, a.admin)
    ok(client.get(T))
    db.expire_all()
    assert db.get(StaffTask, old.id).acknowledged_at is None            # viewing never acknowledges
    act_as(client, a.staff)
    ok(client.post(f"{T}/{old.id}/acknowledge"))
    assert ok(client.get(f"{T}/summary"))["unacknowledged"] == 0
