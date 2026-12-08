"""Navigation redesign: simplified Items, Suppliers, Record Purchase,
Consumption, Menus, Cost Tracking and Price Analysis (migration c3e8a5f1b7d9).
All figures come from records created in the test; none are invented."""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.api.routes import simple_ops
from app.core.clock import campus_today
from app.models import AuditLog
from app.models.master_data import Item, Unit
from app.models.purchases import GoodsReceipt, Purchase, StockMovement
from app.models.stock import KitchenIssue
from app.models.waste import WasteItem, WasteRecord

from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401

S = "/api/simple"
I = "/api/insights"


def ok(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


def stock(client, name):
    return next(Decimal(i["stock"]) for i in ok(client.get(f"{S}/items", params={"q": name}))["items"] if i["name"] == name)


def buy(client, a, invoice, lines, supplier=None, day=None):
    return client.post(f"{S}/purchases", json={
        "supplier_id": (supplier or a.supplier).id, "purchase_date": (day or campus_today()).isoformat(),
        "invoice_number": invoice, "notes": "test", "lines": lines})


# ---------------- items and units ----------------

def test_item_with_a_directly_chosen_unit_and_emoji(client, db, world):
    a = world.a
    act_as(client, a.manager)
    made = ok(client.post(f"{S}/items", json={"name": "Milk", "category_id": a.category.id, "unit": "l", "emoji": "🥛"}), 201)
    assert (made["unit_symbol"], made["emoji"], made["stock"]) == ("L", "🥛", "0")
    assert db.query(Unit).filter_by(campus_id=a.campus.id, symbol="L").count() == 1     # created once
    ok(client.post(f"{S}/items", json={"name": "Curd", "category_id": a.category.id, "unit": "l"}), 201)
    assert db.query(Unit).filter_by(campus_id=a.campus.id, symbol="L").count() == 1     # reused
    assert client.post(f"{S}/items", json={"name": "milk", "category_id": a.category.id, "unit": "l"}).status_code == 409
    assert client.post(f"{S}/items", json={"name": "Bad", "category_id": a.category.id, "unit": "l",
                                           "emoji": "abc"}).status_code == 422
    assert client.post(f"{S}/items", json={"name": "Bad", "category_id": a.category.id, "unit": "furlong"}).status_code == 422
    choices = {u["key"]: u for u in ok(client.get(f"{S}/units"))["items"]}
    assert choices["kg"]["unit_id"] == a.kg.id and choices["l"]["unit_id"] is not None and choices["box"]["unit_id"] is None


def test_item_unit_is_fixed_once_used(client, db, world):
    a = world.a
    act_as(client, a.admin)
    ok(buy(client, a, "INV-U1", [{"item_id": a.item.id, "quantity": "5", "unit_rate": "40"}]), 201)
    response = client.put(f"{S}/items/{a.item.id}", json={"name": "Rice", "category_id": a.category.id, "unit": "g"})
    assert response.status_code == 409
    renamed = ok(client.put(f"{S}/items/{a.item.id}", json={"name": "Sona Rice", "category_id": a.category.id,
                                                            "unit": "kg", "emoji": "🍚"}))
    assert renamed["name"] == "Sona Rice" and renamed["emoji"] == "🍚"


# ---------------- suppliers ----------------

def test_supplier_fields_and_permissions(client, db, world):
    a = world.a
    act_as(client, a.manager)
    made = ok(client.post(f"{S}/suppliers", json={"name": "Fresh Farms", "contact_person": "Ravi", "phone": "+91 98765 43210",
                                                  "address": "Market Road", "city": "Payyanur", "state": "Kerala"}), 201)
    assert (made["contact_person"], made["city"], made["state"], made["is_active"]) == ("Ravi", "Payyanur", "Kerala", True)
    off = ok(client.put(f"{S}/suppliers/{made['id']}", json={**{k: made[k] for k in ("name", "contact_person", "phone",
                                                             "address", "city", "state")}, "is_active": False}))
    assert off["is_active"] is False
    assert [s["name"] for s in ok(client.get(f"{S}/suppliers", params={"status": "inactive"}))["items"]] == ["Fresh Farms"]
    assert client.post(f"{S}/suppliers", json={"name": "fresh farms"}).status_code == 409
    act_as(client, a.staff)
    assert client.get(f"{S}/suppliers").status_code == 403
    grant(db, a.staff, a.admin, "inventory.read")
    rows = ok(client.get(f"{S}/suppliers"))["items"]
    assert rows and "purchase_total" not in rows[0]                      # no bill access: no money
    assert client.post(f"{S}/suppliers", json={"name": "Nope"}).status_code == 403


def test_pick_lists_open_to_whoever_records(client, db, world):
    """Recording consumption or a purchase needs its pick-lists, not inventory.read."""
    a = world.a
    act_as(client, a.staff)
    for path in ("/items", "/units", "/suppliers"):
        assert client.get(f"{S}{path}").status_code == 403, path
    grant(db, a.staff, a.admin, "consumption.create")
    rows = ok(client.get(f"{S}/items"))["items"]
    assert rows and "item_kind" in rows[0]
    assert client.get(f"{S}/suppliers").status_code == 403               # consumption needs no suppliers
    grant(db, a.staff, a.admin, "purchase_bill.create")
    ok(client.get(f"{S}/units"))
    assert "purchase_total" not in ok(client.get(f"{S}/suppliers"))["items"][0]


# ---------------- record purchase ----------------

def test_record_purchase_updates_stock_through_the_ledger(client, db, world):
    a = world.a
    act_as(client, a.manager)
    expiry = (campus_today() + timedelta(days=90)).isoformat()
    made = ok(buy(client, a, "INV-100", [
        {"item_id": a.item.id, "quantity": "10", "unit_rate": "50", "expiry_date": expiry},
        {"new_item": {"name": "Sugar", "category_id": a.category.id, "unit": "kg"}, "quantity": "4", "unit_rate": "45"},
    ]), 201)
    assert made["total"] == "680.00" and made["lines"][0]["expiry_date"] == expiry
    purchase = db.get(Purchase, made["id"])
    receipt = db.query(GoodsReceipt).filter_by(purchase_id=purchase.id).one()
    assert receipt.status == "ACCEPTED"
    assert {m.movement_type for m in db.query(StockMovement).filter_by(reference_id=receipt.id)} == {"RECEIPT"}
    assert stock(client, "Rice") == Decimal("10") and stock(client, "Sugar") == Decimal("4")
    assert db.query(AuditLog).filter_by(entity_type="PURCHASE", entity_id=purchase.id).count() == 1
    # Duplicate invoice, future date, repeated item: refused, nothing saved.
    assert buy(client, a, "inv-100", [{"item_id": a.item.id, "quantity": "1", "unit_rate": "1"}]).status_code == 409
    assert buy(client, a, "INV-F", [{"item_id": a.item.id, "quantity": "1", "unit_rate": "1"}],
               day=campus_today() + timedelta(days=1)).status_code == 422
    assert buy(client, a, "INV-D", [{"item_id": a.item.id, "quantity": "1", "unit_rate": "1"},
                                    {"item_id": a.item.id, "quantity": "1", "unit_rate": "1"}]).status_code == 422
    assert stock(client, "Rice") == Decimal("10")
    listed = ok(client.get(f"{S}/purchases"))
    assert listed["total"] == 2                                         # the fixture's bill + INV-100
    assert {r["invoice_number"] for r in listed["items"]} == {"A-INV-1", "INV-100"}


def test_record_purchase_needs_bill_and_receiving_permissions(client, db, world):
    a = world.a
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "purchase_bill.create")
    assert buy(client, a, "INV-S", [{"item_id": a.item.id, "quantity": "1", "unit_rate": "1"}]).status_code == 403
    grant(db, a.staff, a.admin, "goods_receipt.create")
    ok(buy(client, a, "INV-S", [{"item_id": a.item.id, "quantity": "1", "unit_rate": "1"}]), 201)
    response = buy(client, a, "INV-S2", [{"new_item": {"name": "Ghee", "category_id": a.category.id, "unit": "kg"},
                                          "quantity": "1", "unit_rate": "1"}])
    assert response.status_code == 403                                   # adding items needs inventory.create


# ---------------- consumption ----------------

def test_single_and_bulk_consumption_respect_available_stock(client, db, world):
    a = world.a
    act_as(client, a.manager)
    ok(buy(client, a, "INV-C", [{"item_id": a.item.id, "quantity": "10", "unit_rate": "50"},
                                {"new_item": {"name": "Dal", "category_id": a.category.id, "unit": "kg"},
                                 "quantity": "3", "unit_rate": "120"}]), 201)
    ok(client.post(f"{S}/items", json={"name": "Salt", "category_id": a.category.id, "unit": "kg"}), 201)
    available = {i["name"] for i in ok(client.get(f"{S}/items", params={"in_stock": True}))["items"]}
    assert available == {"Rice", "Dal"}                                  # Salt has no stock
    dal = next(i["id"] for i in ok(client.get(f"{S}/items", params={"q": "Dal"}))["items"])
    today = campus_today().isoformat()
    single = ok(client.post(f"{S}/consumption", json={"consumption_date": today, "consumption_type": "LUNCH",
                                                      "reference": "Lunch prep", "lines": [{"item_id": a.item.id, "quantity": "2.5"}]}), 201)
    issue = db.get(KitchenIssue, single["id"])
    assert issue.status == "CONFIRMED" and issue.meal_session_id is None and issue.consumption_type == "LUNCH"
    ok(client.post(f"{S}/consumption", json={"consumption_date": today, "consumption_type": "DINNER", "notes": "bulk",
                                             "lines": [{"item_id": a.item.id, "quantity": "1"}, {"item_id": dal, "quantity": "2"}]}), 201)
    assert stock(client, "Rice") == Decimal("6.5") and stock(client, "Dal") == Decimal("1")
    over = client.post(f"{S}/consumption", json={"consumption_date": today, "consumption_type": "BREAKFAST",
                                                 "lines": [{"item_id": dal, "quantity": "1.5"}]})
    assert over.status_code == 422 and "available 1" in over.json()["detail"]
    assert stock(client, "Dal") == Decimal("1")
    assert [r["type"] for r in ok(client.get(f"{S}/consumption"))["items"]] == ["DINNER", "LUNCH"]
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "consumption.create")
    response = client.post(f"{S}/consumption", json={"consumption_date": today, "consumption_type": "LUNCH",
                                                      "lines": [{"item_id": a.item.id, "quantity": "1"}]})
    assert response.status_code == 403                                   # posting needs consumption.update too


# ---------------- menus ----------------

def test_dated_menus(client, db, world):
    a = world.a
    act_as(client, a.manager)
    today = campus_today()
    made = ok(client.post(f"{S}/menus", json={"meal_type": "LUNCH", "menu_date": today.isoformat(),
                                              "items": [" Veg Biryani ", "Raita", "raita", ""], "description": "Friday special"}), 201)
    assert made["items"] == ["Veg Biryani", "Raita"]
    ok(client.post(f"{S}/menus", json={"meal_type": "BREAKFAST", "menu_date": (today - timedelta(days=1)).isoformat(),
                                       "items": ["Idli", "Sambar"]}), 201)
    assert [m["meal_type"] for m in ok(client.get(f"{S}/menus"))["items"]] == ["LUNCH", "BREAKFAST"]
    assert [m["items"][0] for m in ok(client.get(f"{S}/menus", params={"q": "sambar"}))["items"]] == ["Idli"]
    assert ok(client.get(f"{S}/menus", params={"meal_type": "LUNCH"}))["total"] == 1
    edited = ok(client.put(f"{S}/menus/{made['id']}", json={"meal_type": "DINNER", "menu_date": today.isoformat(),
                                                            "items": ["Chapati"]}))
    assert edited["meal_type"] == "DINNER"
    ok(client.delete(f"{S}/menus/{made['id']}"))
    assert ok(client.get(f"{S}/menus"))["total"] == 1
    assert client.post(f"{S}/menus", json={"meal_type": "BRUNCH", "menu_date": today.isoformat(), "items": ["Tea"]}).status_code == 422
    act_as(client, world.b.manager)
    assert ok(client.get(f"{S}/menus"))["total"] == 0                    # campus isolation


# ---------------- cost tracking and price analysis ----------------

@pytest.fixture
def history(client, db, world):
    """Rice bought at 40 then 50 per kg from two suppliers; 4 kg used at
    lunch today; one waste entry of 30 rupees."""
    from app.models.master_data import Supplier

    a = world.a
    other = Supplier(campus_id=a.campus.id, name="Cheap Grains", is_active=True)
    db.add(other)
    db.commit()
    act_as(client, a.manager)
    today = campus_today()
    ok(buy(client, a, "P-1", [{"item_id": a.item.id, "quantity": "10", "unit_rate": "40"}], supplier=other,
           day=today - timedelta(days=2)), 201)
    ok(buy(client, a, "P-2", [{"item_id": a.item.id, "quantity": "10", "unit_rate": "50"}], day=today - timedelta(days=1)), 201)
    ok(client.post(f"{S}/consumption", json={"consumption_date": today.isoformat(), "consumption_type": "LUNCH",
                                             "lines": [{"item_id": a.item.id, "quantity": "4"}]}), 201)
    record = WasteRecord(campus_id=a.campus.id, waste_date=today, recorded_by=a.manager.id)
    db.add(record)
    db.flush()
    db.add(WasteItem(campus_id=a.campus.id, waste_record_id=record.id, item_id=a.item.id, unit_id=a.kg.id,
                     food_name="Rice", waste_type="RAW_INGREDIENT", quantity=Decimal("0.5"), waste_stage="STORAGE",
                     waste_reason="SPOILED", estimated_cost=Decimal("30")))
    db.commit()
    return other


def test_cost_tracking_uses_real_records(client, world, history):
    data = ok(client.get(f"{I}/cost", params={"period": "last_7_days"}))
    k = data["kpis"]
    assert k["food_used"] == "180.00"                                    # 4 kg x weighted average 45
    assert k["food_wasted"] == "30.00" and k["total_purchases"] == "900.00" and k["bill_count"] == 2
    assert k["stock_value"] == "720.00"                                  # 16 kg x 45
    assert k["busiest_day"]["date"] == campus_today().isoformat()
    assert data["by_meal"] == [{"name": "Lunch", "cost": "180.00"}]
    assert data["top_items"][0]["item_name"] == "Rice" and data["top_items"][0]["unit_cost"] == "45.00"
    assert data["waste_by_reason"] == [{"name": "Spoiled", "cost": "30.00"}]
    assert len(data["daily"]) == 7
    day = ok(client.get(f"{I}/cost/day", params={"date": campus_today().isoformat()}))
    assert day["used_total"] == "180.00" and day["wasted"][0]["reason"] == "Spoiled"
    xlsx = client.get(f"{I}/cost.xlsx", params={"period": "last_7_days"})
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
    assert client.get(f"{I}/cost", params={"period": "custom"}).status_code == 422


def test_price_analysis_finds_changes_and_savings(client, world, history):
    data = ok(client.get(f"{I}/prices", params={"period": "last_7_days"}))
    [rice] = data["items"]
    assert (rice["average_price"], rice["last_price"], rice["change_percent"]) == ("45.00", "50.00", "25.0")
    assert (rice["supplier_count"], rice["cheapest_supplier"], rice["cheapest_price"]) == (2, "Cheap Grains", "40.00")
    assert rice["possible_savings"] == "100.00"                          # 900 spent - 20 kg x 40
    assert data["kpis"] == {"total_spent": "900.00", "items_bought": 1, "going_up": 1, "going_down": 0,
                            "possible_savings": "100.00"}
    detail = ok(client.get(f"{I}/prices/items/{world.a.item.id}", params={"period": "last_7_days"}))
    assert [s["supplier_name"] for s in detail["suppliers"]] == ["Cheap Grains", world.a.supplier.name]
    assert [h["price"] for h in detail["history"]] == ["40.00", "50.00"]
    assert client.get(f"{I}/prices.xlsx", params={"period": "last_7_days"}).content[:2] == b"PK"


def test_analysis_needs_bill_access_and_is_campus_scoped(client, db, world, history):
    act_as(client, world.a.staff)
    assert client.get(f"{I}/cost").status_code == 403
    assert client.get(f"{I}/prices").status_code == 403
    act_as(client, world.b.manager)
    assert ok(client.get(f"{I}/prices", params={"period": "last_7_days"}))["items"] == []
    assert ok(client.get(f"{I}/cost", params={"period": "last_7_days"}))["kpis"]["food_used"] == "0.00"


def test_screens_answer_503_before_the_migration(client, world, monkeypatch):
    monkeypatch.setattr(simple_ops, "_ready", False)
    monkeypatch.setattr(simple_ops, "ops_ready", lambda db: False)
    act_as(client, world.a.manager)
    response = client.get(f"{S}/items")
    assert response.status_code == 503 and "c3e8a5f1b7d9" in response.json()["detail"]
    assert client.get(f"{I}/cost").status_code == 503


# ---------------- 1 Dec 2026: categories, optional invoice, KM analysis ----------------

def test_manage_categories(client, db, world):
    a = world.a
    act_as(client, a.manager)
    listed = ok(client.get(f"{S}/categories"))["items"]
    assert any(c["id"] == a.category.id and c["item_count"] >= 1 for c in listed)
    made = ok(client.post(f"{S}/categories", json={"name": "Bakery", "description": "Bread and buns"}), 201)
    assert (made["name"], made["is_active"], made["item_count"]) == ("Bakery", True, 0)
    assert client.post(f"{S}/categories", json={"name": "  bakery "}).status_code == 409          # no duplicates
    assert client.post(f"{S}/categories", json={"name": "B"}).status_code == 422
    renamed = ok(client.put(f"{S}/categories/{made['id']}", json={"name": "Bakery Goods", "is_active": True}))
    assert renamed["name"] == "Bakery Goods"
    assert client.put(f"{S}/categories/{made['id']}", json={"name": a.category.name}).status_code == 409
    # A category used by items can be deactivated (never deleted); its items keep it.
    used = ok(client.put(f"{S}/categories/{a.category.id}", json={"name": a.category.name, "is_active": False}))
    assert used["is_active"] is False and used["item_count"] >= 1
    assert client.post(f"{S}/items", json={"name": "New Thing", "category_id": a.category.id, "unit": "kg"}).status_code == 422
    item = next(i for i in ok(client.get(f"{S}/items"))["items"] if i["id"] == a.item.id)
    ok(client.put(f"{S}/items/{a.item.id}", json={"name": item["name"], "category_id": a.category.id, "unit": "kg",
                                                  "minimum_stock": "2"}))                      # unchanged category is fine
    ok(client.put(f"{S}/categories/{a.category.id}", json={"name": a.category.name, "is_active": True}))
    assert client.delete(f"{S}/categories/{made['id']}").status_code == 405       # no delete endpoint
    act_as(client, world.b.manager)
    assert client.put(f"{S}/categories/{made['id']}", json={"name": "Hijack"}).status_code == 404
    assert all(c["id"] != made["id"] for c in ok(client.get(f"{S}/categories"))["items"])


def test_purchase_invoice_number_is_optional(client, db, world):
    a = world.a
    act_as(client, a.manager)
    line = [{"item_id": a.item.id, "quantity": "1", "unit_rate": "10"}]
    body = {"supplier_id": a.supplier.id, "purchase_date": campus_today().isoformat(), "lines": line}
    first = ok(client.post(f"{S}/purchases", json=body), 201)
    second = ok(client.post(f"{S}/purchases", json={**body, "invoice_number": "   "}), 201)
    assert first["invoice_number"] is None and second["invoice_number"] is None
    assert first["reference"] == f"NO-INVOICE-{first['id']}" and second["reference"] != first["reference"]
    assert client.post(f"{S}/purchases", json={**body, "invoice_number": "no-invoice-99"}).status_code == 422
    assert ok(client.post(f"{S}/purchases", json={**body, "invoice_number": "INV-9"}), 201)["invoice_number"] == "INV-9"
    assert client.post(f"{S}/purchases", json={**body, "invoice_number": "inv-9"}).status_code == 409
    assert client.post(f"{S}/purchases", json={k: v for k, v in body.items() if k != "supplier_id"}).status_code == 422
    assert stock(client, a.item.name) == Decimal("3")
    listed = ok(client.get(f"{S}/purchases"))["items"]
    assert sum(1 for p in listed if p["invoice_number"] is None) == 2


def test_kitchen_manager_and_admin_open_cost_and_price_analysis(client, db, world):
    for role in ("admin", "manager"):
        act_as(client, getattr(world.a, role))
        for path in (f"{I}/cost", f"{I}/prices", f"{I}/cost.xlsx", f"{I}/prices.xlsx"):
            assert client.get(path).status_code == 200, (role, path)
    act_as(client, world.a.staff)
    assert client.get(f"{I}/cost").status_code == 403
