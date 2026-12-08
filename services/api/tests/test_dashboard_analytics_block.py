"""The home dashboard's chart series (7 Dec 2026): the "analytics" block of
/api/operations/dashboard. Real records only, a comparison only when the
previous period has data, each block behind the permission that already
guards its data, and one campus's records never in another's figures."""

from datetime import timedelta
from decimal import Decimal

from app.core.clock import campus_today
from app.models.daily_menus import DailyMealRecord, DailyMenu

from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401
from tests.test_records_edit_delete import consume, ok, stocked, waste

D = "/api/operations/dashboard"
BLOCKS = {"waste", "consumption", "headcount", "menu", "bill_status", "purchase_change", "stock_by_category", "tasks"}


def analytics(client, **params):
    return ok(client.get(D, params=params))["analytics"]


def test_manager_gets_every_block_from_real_records(client, db, world):
    a = world.a
    act_as(client, a.manager)
    stocked(client, a)                                   # one unpaid bill of 400
    client.world_item = a.item.id
    ok(consume(client, "1", "DINNER"), 201)
    waste(client, a, "1", "SPOILED")
    today = campus_today()
    db.add(DailyMenu(campus_id=a.campus.id, menu_date=today, meal_type="LUNCH", items=["Dal", "Rice", " "],
                     created_by=a.manager.id))
    db.commit()

    data = analytics(client, date_from=(today - timedelta(days=6)).isoformat(), date_to=today.isoformat())
    assert BLOCKS <= set(data)
    prev = data["previous_period"]
    assert (prev["date_from"], prev["date_to"]) == ((today - timedelta(days=13)).isoformat(), (today - timedelta(days=7)).isoformat())

    assert data["consumption"]["records"] == 1
    assert {m["meal"]: m["records"] for m in data["consumption"]["by_meal"]}["DINNER"] == 1
    assert sum(p["records"] for p in data["consumption"]["points"]) == 1
    assert data["waste"]["entries"] == 1 and sum(p["entries"] for p in data["waste"]["points"]) == 1
    assert data["bill_status"] == {"paid": 0, "partly_paid": 0, "unpaid": 1}
    lunch = next(c for c in data["menu"]["coverage"] if c["meal"] == "LUNCH")
    assert lunch["days"] == 1 and data["menu"]["days"] == 7
    assert [d["dish"] for d in data["menu"]["top_dishes"]] == ["Dal", "Rice"]      # blank names skipped
    # Nothing in the previous period: no comparison is made up.
    for change in (data["consumption"]["records_change"], data["waste"]["entries_change"],
                   data["waste"]["cost_change"], data["purchase_change"], data["headcount"]["total_change"]):
        assert change is None
    assert data["headcount"]["people"]["actual"] is None                          # no actuals recorded


def test_a_real_previous_period_gives_a_real_comparison(client, db, world):
    a = world.a
    act_as(client, a.manager)
    today = campus_today()
    for day, count in ((today - timedelta(days=1), 40), (today, 50)):              # previous day, then today
        db.add(DailyMealRecord(campus_id=a.campus.id, meal_date=day, meal_type="LUNCH", menu_item="Dal",
                               headcount=count, created_by=a.manager.id))
    db.commit()
    data = analytics(client, date_from=today.isoformat(), date_to=today.isoformat())
    assert data["headcount"]["total"] == 50
    change = data["headcount"]["total_change"]
    assert Decimal(change["previous"]) == 40 and Decimal(change["percent"]) == 25


def test_blocks_follow_permissions(client, db, world):
    a = world.a
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "dashboard.read")
    assert set(analytics(client)) == {"previous_period"}                         # nothing they may not read
    grant(db, a.staff, a.admin, "waste_tracking.read")
    assert set(analytics(client)) == {"previous_period", "waste"}
    act_as(client, world.b.staff)
    assert client.get(D).status_code == 403                                         # no dashboard.read


def test_one_campus_never_sees_another_campus_records(client, db, world):
    a, b = world.a, world.b
    act_as(client, a.manager)
    stocked(client, a)
    client.world_item = a.item.id
    ok(consume(client, "1"), 201)
    waste(client, a, "1")
    act_as(client, b.manager)
    data = analytics(client)
    assert data["consumption"]["records"] == 0 and data["waste"]["entries"] == 0
    assert data["bill_status"] == {"paid": 0, "partly_paid": 0, "unpaid": 0}
