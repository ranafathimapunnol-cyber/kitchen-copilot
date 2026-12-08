"""Dashboard analytics endpoint (1 Dec 2026): values come from real campus
records, each section follows its existing permission, campuses never mix,
and the date range is validated."""

from decimal import Decimal

from app.core.clock import campus_today
from app.models.tasks import StaffTask

from tests.test_kitchen_issues import days_ago, kitchen  # noqa: F401 (fixtures)
from tests.test_meals import created, set_counts
from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401

URL = "/api/dashboard/analytics"


def get(client, **params):
    response = client.get(URL, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_headcount_uses_the_largest_meal_of_each_day(client, kitchen):
    a = kitchen.a
    act_as(client, a.manager)
    lunch = created(client, a, counts=(300, 20, 5))
    set_counts(client, lunch, expected=(300, 20, 5), actual=(280, 18, 2))
    created(client, a, session=a.dinner, counts=(250, 10, 0))
    data = get(client)
    today = campus_today().isoformat()
    day = next(d for d in data["headcount"]["days"] if d["date"] == today)
    assert (day["actual"], day["expected"], day["count"], day["meals"]) == (300, 325, 300, 2)
    assert data["range"]["days"] == 30


def test_inventory_consumption_and_spend_come_from_records(client, db, kitchen):
    a = kitchen.a
    act_as(client, a.manager)
    data = get(client)
    health = data["inventory_health"]
    assert health["in_stock"] + health["low_stock"] + health["out_of_stock"] == health["items"]
    assert health["out_of_stock"] >= 1                          # Toor Dal has no stock
    assert "monthly_spend" in data and all("month" in m for m in data["monthly_spend"])
    assert data["consumption"]["entries"] == 0 and data["consumption"]["top_items"] == []


def test_sections_follow_permissions_and_campus(client, db, kitchen):
    a, b = kitchen.a, kitchen.b
    act_as(client, a.manager)
    manager = get(client)
    for key in ("headcount", "inventory_health", "monthly_spend", "consumption", "purchase_orders"):
        assert key in manager, key
    # Meal plans were removed (4 Dec 2026): no planned figures any more.
    assert "meals_planned" not in manager and "planned_vs_actual" not in manager
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "dashboard.read")
    staff = get(client)
    for key in ("monthly_spend", "spend_in_range", "purchase_orders", "alerts",
                "inventory_health", "consumption"):
        assert key not in staff, key                            # nothing the STAFF account may not read
    grant(db, a.staff, a.admin, "inventory.read")
    assert "inventory_health" in get(client) and "monthly_spend" not in get(client)
    # Campus B sees none of campus A's meals.
    act_as(client, a.manager)
    created(client, a, counts=(100, 0, 0))
    act_as(client, b.manager)
    assert get(client)["headcount"]["meal_records"] == 0


def test_overdue_tasks_staff_see_only_their_own(client, db, kitchen):
    a = kitchen.a
    for who in (a.staff, a.manager):
        db.add(StaffTask(campus_id=a.campus.id, title=f"Clean for {who.id}", category="CLEANING", priority="NORMAL",
                         status="OPEN", assigned_to=who.id, due_date=campus_today().replace(day=1) if campus_today().day > 1
                         else campus_today(), created_by=a.admin.id))
    db.commit()
    act_as(client, a.admin)
    admin_view = get(client).get("overdue_tasks")
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "dashboard.read")
    grant(db, a.staff, a.admin, "task.read")
    staff_view = get(client)["overdue_tasks"]
    if campus_today().day > 1:
        assert admin_view["count"] == 2 and staff_view["count"] == 1
        assert staff_view["items"][0]["title"] == f"Clean for {a.staff.id}"


def test_range_is_validated(client, kitchen):
    act_as(client, kitchen.a.manager)
    assert client.get(URL, params={"date_from": "2026-05-02", "date_to": "2026-05-01"}).status_code == 422
    assert client.get(URL, params={"date_from": "2024-01-01", "date_to": "2026-01-01"}).status_code == 422
    custom = get(client, date_from=days_ago(6), date_to=campus_today().isoformat())
    assert custom["range"]["days"] == 7
