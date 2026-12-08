"""Owner request 7 Dec 2026: edit and delete consumption and food waste, the
food and meal/time on consumption, the Other alert data source, the new
report categories and the redesigned dashboard panels. Every posted change
goes through the append-only stock ledger; nothing crosses campuses."""

from datetime import date, timedelta
from decimal import Decimal

from app.core.clock import campus_today
from app.models import AuditLog
from app.models.master_data import MealSession, Menu
from app.models.purchases import StockMovement
from app.models.stock import KitchenIssue
from app.models.waste import WasteItem, WasteRecord

from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401

S = "/api/simple"
INV = "/api/inventory"


def ok(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


def stock(client, name="Rice"):
    return next(Decimal(i["stock"]) for i in ok(client.get(f"{S}/items", params={"q": name}))["items"] if i["name"] == name)


def stocked(client, a, quantity="10"):
    ok(client.post(f"{S}/purchases", json={"supplier_id": a.supplier.id, "purchase_date": campus_today().isoformat(),
                                           "invoice_number": f"INV-{quantity}-{a.campus.id}", "lines": [
                                               {"item_id": a.item.id, "quantity": quantity, "unit_rate": "40"}]}), 201)


def food(db, a, name="Veg Biryani"):
    session = MealSession(campus_id=a.campus.id, name="Lunch")
    db.add(session)
    db.flush()
    menu = Menu(campus_id=a.campus.id, name=name, meal_session_id=session.id, is_active=True)
    db.add(menu)
    db.commit()
    return menu


def consume(client, quantity="2", meal="LUNCH", menu_id=None, day=None):
    return client.post(f"{S}/consumption", json={
        "consumption_date": (day or campus_today()).isoformat(), "consumption_type": meal, "menu_id": menu_id,
        "lines": [{"item_id": client.world_item, "quantity": quantity}]})


# ---------------- consumption: food, meal and time ----------------

def test_consumption_records_food_and_other_meal(client, db, world):
    a = world.a
    act_as(client, a.manager)
    stocked(client, a)
    biryani = food(db, a)
    client.world_item = a.item.id
    made = ok(consume(client, meal="OTHER", menu_id=biryani.id), 201)
    row = ok(client.get(f"{S}/consumption"))["items"][0]
    assert (row["id"], row["type"], row["food"], row["menu_id"]) == (made["id"], "OTHER", "Veg Biryani", biryani.id)
    assert row["lines"][0]["item_id"] == a.item.id
    # A food of another campus, or an inactive one, is refused.
    other = food(db, world.b, "Ghee Rice")
    assert consume(client, menu_id=other.id).status_code == 422
    biryani.is_active = False
    db.commit()
    assert consume(client, menu_id=biryani.id).status_code == 422
    assert consume(client, meal="SUPPER").status_code == 422


def test_food_list_puts_the_days_menu_first(client, db, world):
    a = world.a
    act_as(client, a.manager)
    food(db, a, "Appam")
    db.add(Menu(campus_id=a.campus.id, name="Veg Stew", meal_session_id=db.query(MealSession).filter_by(
        campus_id=a.campus.id).first().id, is_active=True))
    db.commit()
    ok(client.post(f"{S}/menus", json={"meal_type": "BREAKFAST", "menu_date": campus_today().isoformat(),
                                       "items": ["veg  stew"]}), 201)
    rows = ok(client.get(f"{S}/consumption/foods", params={"on": campus_today().isoformat(), "meal": "BREAKFAST"}))["items"]
    assert [(r["name"], r["on_menu"]) for r in rows] == [("Veg Stew", True), ("Appam", False)]
    act_as(client, world.b.manager)
    assert ok(client.get(f"{S}/consumption/foods"))["items"] == []      # never another campus's foods


# ---------------- consumption: edit and delete ----------------

def test_edit_consumption_reverses_and_reposts(client, db, world):
    a = world.a
    act_as(client, a.manager)
    stocked(client, a)
    client.world_item = a.item.id
    first = ok(consume(client, "4"), 201)
    assert stock(client) == Decimal("6")
    biryani = food(db, a)
    # 9 is more than the 6 left, but fine once the old 4 come back (10 in all).
    edited = ok(client.put(f"{S}/consumption/{first['id']}", json={
        "consumption_date": campus_today().isoformat(), "consumption_type": "DINNER", "menu_id": biryani.id,
        "lines": [{"item_id": a.item.id, "quantity": "9"}]}))
    assert edited["replaces"] == first["number"] and stock(client) == Decimal("1")
    old, new = db.get(KitchenIssue, first["id"]), db.get(KitchenIssue, edited["id"])
    assert old.status == "REVERSED" and "replaced by" in old.reversal_reason and new.status == "CONFIRMED"
    assert [r["id"] for r in ok(client.get(f"{S}/consumption"))["items"]] == [new.id]
    assert {m.movement_type for m in db.query(StockMovement).filter_by(reference_type="KITCHEN_ISSUE",
                                                                       reference_id=old.id)} == {"ISSUE", "REVERSAL"}
    assert db.query(AuditLog).filter_by(entity_type="KITCHEN_ISSUE", entity_id=old.id, action="UPDATE").count() == 1
    # Too much is refused and nothing changes.
    too_much = client.put(f"{S}/consumption/{new.id}", json={
        "consumption_date": campus_today().isoformat(), "consumption_type": "DINNER",
        "lines": [{"item_id": a.item.id, "quantity": "11"}]})
    assert too_much.status_code == 422 and stock(client) == Decimal("1")
    db.expire_all()
    assert db.get(KitchenIssue, new.id).status == "CONFIRMED"
    # An already replaced record cannot be edited again.
    assert client.put(f"{S}/consumption/{old.id}", json={
        "consumption_date": campus_today().isoformat(), "consumption_type": "LUNCH",
        "lines": [{"item_id": a.item.id, "quantity": "1"}]}).status_code == 409


def test_delete_consumption_returns_stock_and_keeps_history(client, db, world):
    a = world.a
    act_as(client, a.manager)
    stocked(client, a)
    client.world_item = a.item.id
    made = ok(consume(client, "3"), 201)
    assert client.post(f"{S}/consumption/{made['id']}/remove", json={"reason": " "}).status_code == 422
    ok(client.post(f"{S}/consumption/{made['id']}/remove", json={"reason": "Entered twice"}))
    assert stock(client) == Decimal("10")
    issue = db.get(KitchenIssue, made["id"])
    assert issue.status == "REVERSED" and issue.reversal_reason == "Entered twice"       # kept, not deleted
    assert ok(client.get(f"{S}/consumption"))["items"] == []
    audit = db.query(AuditLog).filter_by(entity_type="KITCHEN_ISSUE", entity_id=issue.id, action="DELETE").one()
    assert audit.details["reason"] == "Entered twice"
    assert client.post(f"{S}/consumption/{made['id']}/remove", json={"reason": "again"}).status_code == 409


def test_consumption_edit_and_delete_permissions_and_campus(client, db, world):
    a, b = world.a, world.b
    act_as(client, a.manager)
    stocked(client, a)
    client.world_item = a.item.id
    made = ok(consume(client, "1"), 201)
    body = {"consumption_date": campus_today().isoformat(), "consumption_type": "LUNCH",
            "lines": [{"item_id": a.item.id, "quantity": "1"}]}
    # STAFF: editing needs consumption.create + update; deleting is never theirs.
    act_as(client, a.staff)
    assert client.put(f"{S}/consumption/{made['id']}", json=body).status_code == 403
    for code in ("consumption.read", "consumption.create", "consumption.update"):
        grant(db, a.staff, a.admin, code)
    listing = ok(client.get(f"{S}/consumption"))
    assert (listing["can_edit"], listing["can_delete"]) == (True, False)
    assert client.post(f"{S}/consumption/{made['id']}/remove", json={"reason": "nope"}).status_code == 403
    edited = ok(client.put(f"{S}/consumption/{made['id']}", json=body))
    # Another campus sees nothing of it.
    act_as(client, b.admin)
    assert client.put(f"{S}/consumption/{edited['id']}", json={**body, "lines": [
        {"item_id": b.item.id, "quantity": "1"}]}).status_code == 404
    assert client.post(f"{S}/consumption/{edited['id']}/remove", json={"reason": "cross"}).status_code == 404
    db.expire_all()
    assert db.get(KitchenIssue, edited["id"]).status == "CONFIRMED"


# ---------------- waste: edit and delete ----------------

def waste(client, a, quantity="2", reason="SPOILED"):
    return ok(client.post(f"{INV}/waste", json={"item_id": a.item.id, "quantity": quantity,
                                                "waste_date": campus_today().isoformat(), "reason": reason}), 201)


def test_edit_waste_reposts_stock_and_lists_once(client, db, world):
    a = world.a
    act_as(client, a.manager)
    stocked(client, a)
    row = waste(client, a, "2")
    assert stock(client) == Decimal("8")
    edited = ok(client.put(f"{INV}/waste/{row['id']}", json={"item_id": a.item.id, "quantity": "5",
                                                            "waste_date": campus_today().isoformat(),
                                                            "reason": "EXPIRED", "notes": "recount"}))
    assert (edited["quantity"], edited["reason"], edited["notes"]) == ("5", "EXPIRED", "recount")
    assert stock(client) == Decimal("5")
    listed = ok(client.get(f"{INV}/waste"))
    assert listed["total"] == 1 and [r["id"] for r in listed["items"]] == [row["id"]]      # one row despite 3 movements
    assert db.query(StockMovement).filter_by(reference_type="WASTE_ITEM", reference_id=row["id"]).count() == 3
    audit = db.query(AuditLog).filter_by(entity_type="WASTE_RECORD", action="UPDATE").one()
    assert audit.details["before"]["quantity"] == "2.000" or audit.details["before"]["quantity"].startswith("2")
    over = client.put(f"{INV}/waste/{row['id']}", json={"item_id": a.item.id, "quantity": "11",
                                                       "waste_date": campus_today().isoformat(), "reason": "EXPIRED"})
    assert over.status_code == 422 and stock(client) == Decimal("5")


def test_delete_waste_returns_stock_with_audit_copy(client, db, world):
    a = world.a
    act_as(client, a.manager)
    stocked(client, a)
    row = waste(client, a, "4")
    record_id = db.get(WasteItem, row["id"]).waste_record_id
    ok(client.post(f"{INV}/waste/{row['id']}/remove", json={"reason": "Wrong item"}))
    assert stock(client) == Decimal("10")
    assert db.get(WasteItem, row["id"]) is None and db.get(WasteRecord, record_id) is None
    moves = {m.movement_type for m in db.query(StockMovement).filter_by(reference_type="WASTE_ITEM",
                                                                        reference_id=row["id"])}
    assert moves == {"ADJUSTMENT", "REVERSAL"}                                   # the ledger keeps both
    audit = db.query(AuditLog).filter_by(entity_type="WASTE_RECORD", entity_id=record_id, action="DELETE").one()
    assert audit.details["removed"]["reason"] == "SPOILED" and audit.details["stock_reversed"] is True


def test_waste_edit_and_delete_permissions_and_campus(client, db, world):
    a, b = world.a, world.b
    act_as(client, a.manager)
    stocked(client, a)
    row = waste(client, a, "1")
    body = {"item_id": a.item.id, "quantity": "2", "waste_date": campus_today().isoformat(), "reason": "SPOILED"}
    act_as(client, a.staff)
    assert client.put(f"{INV}/waste/{row['id']}", json=body).status_code == 403
    for code in ("waste_tracking.read", "waste_tracking.update"):
        grant(db, a.staff, a.admin, code)
    ok(client.put(f"{INV}/waste/{row['id']}", json=body))
    assert client.post(f"{INV}/waste/{row['id']}/remove", json={"reason": "nope"}).status_code == 403
    act_as(client, b.admin)
    assert client.put(f"{INV}/waste/{row['id']}", json={**body, "item_id": b.item.id}).status_code == 404
    assert client.post(f"{INV}/waste/{row['id']}/remove", json={"reason": "cross"}).status_code == 404
    assert db.get(WasteItem, row["id"]) is not None


# ---------------- alert rules: Other data source ----------------

def test_other_data_source_is_saved_and_never_checked(client, db, world):
    a = world.a
    act_as(client, a.admin)
    catalogue = ok(client.get("/api/automation/catalogue"))
    assert catalogue["other_source"]["key"] == "OTHER" and catalogue["other_source"]["ready"] is True
    base = {"name": "Gas cylinder check", "data_source": "OTHER", "conditions": {}, "severity": "LOW",
            "actions": [{"type": "IN_APP", "recipients": {"users": [a.manager.id], "roles": []}}]}
    assert client.post("/api/automation/rules", json=base).status_code == 422             # needs a name
    rule = ok(client.post("/api/automation/rules", json={**base, "other_source": "  Gas   supplier log "}), 201)
    assert (rule["data_source"], rule["other_source"], rule["source_label"]) == ("OTHER", "Gas supplier log",
                                                                                 "Other: Gas supplier log")
    again = ok(client.get(f"/api/automation/rules/{rule['id']}"))
    assert again["other_source"] == "Gas supplier log" and again["condition_text"] == "Not checked automatically"
    preview = ok(client.post(f"/api/automation/rules/{rule['id']}/preview"))
    assert preview["manual_only"] is True and preview["matches"] == 0 and preview["actions"]
    # Existing sources keep working.
    ok(client.post("/api/automation/rules", json={
        "name": "Low rice", "data_source": "INVENTORY", "severity": "LOW",
        "actions": [{"type": "IN_APP", "recipients": {"users": [a.manager.id], "roles": []}}],
        "conditions": {"logic": "AND", "groups": [{"logic": "AND", "conditions": [
            {"metric": "stock_quantity", "operator": "lt", "value": "5"}]}]}}), 201)


# ---------------- reports and dashboard ----------------

def test_new_report_categories_use_real_records(client, db, world):
    a = world.a
    act_as(client, a.manager)
    stocked(client, a)
    client.world_item = a.item.id
    biryani = food(db, a)
    ok(consume(client, "2", meal="SNACK", menu_id=biryani.id), 201)
    waste(client, a, "1")
    groups = {r["group"] for r in ok(client.get("/api/reports/catalog"))["items"]}
    assert {"Inventory", "Purchases", "Consumption", "Food waste", "Headcount", "Bills & payments", "Tasks",
            "Alerts & hygiene"} <= groups
    period = {"date_from": (campus_today() - timedelta(days=7)).isoformat(), "date_to": campus_today().isoformat()}
    rows = ok(client.get("/api/reports/consumption_records", params=period))["rows"]
    assert [(r["meal"], r["food"], Decimal(r["quantity"])) for r in rows] == [("Evening snack", "Veg Biryani", 2)]
    waste_rows = ok(client.get("/api/reports/waste_entries", params=period))["rows"]
    assert len(waste_rows) == 1 and waste_rows[0]["reason"] == "Spoiled" and waste_rows[0]["_link"]
    # Another campus's records never appear.
    act_as(client, world.b.admin)
    assert ok(client.get("/api/reports/consumption_records", params=period))["rows"] == []
    assert ok(client.get("/api/reports/waste_entries", params=period))["rows"] == []


def test_dashboard_overview_panels_follow_permissions(client, db, world):
    a = world.a
    act_as(client, a.manager)
    before = Decimal(ok(client.get("/api/operations/dashboard"))["overview"]["bills"]["outstanding"])
    stocked(client, a)
    client.world_item = a.item.id
    ok(consume(client, "1"), 201)
    waste(client, a, "1", "EXPIRED")
    data = ok(client.get("/api/operations/dashboard"))["overview"]
    assert data["consumption"]["records_period"] == 1 and data["waste"]["entries"] == 1
    assert data["waste"]["by_reason"][0]["reason"] == "EXPIRED"
    assert Decimal(data["bills"]["outstanding"]) - before == Decimal("400") and "hygiene" in data and "purchase_orders" in data
    act_as(client, a.staff)
    for code in ("dashboard.read", "consumption.read"):
        grant(db, a.staff, a.admin, code)
    staff_view = ok(client.get("/api/operations/dashboard"))["overview"]
    assert set(staff_view) == {"consumption"}                               # nothing they may not read
