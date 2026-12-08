"""Inventory workspace (5 Dec 2026): supplier bill due date, tax and
verification; bill list filters and summary; purchase-order prices;
outsourced food items; dashboard KPIs, charts and insights.

Every rule that protects records is checked: verification never changes
stock or payments, nothing crosses campuses, each action follows its
permission, and dashboard figures come from the records."""

from datetime import timedelta
from decimal import Decimal

from app.core.clock import campus_today
from app.models.audit_log import AuditLog
from app.models.master_data import Item, Supplier
from app.models.purchases import Purchase, StockMovement

from tests.test_kitchen_issues import kitchen  # noqa: F401 (fixture)
from tests.test_operational_authority import act_as, client, db, grant, world  # noqa: F401

BILLS = "/api/purchases/"
BALANCES = "/api/supplier-balances/bills"
SUMMARY = "/api/supplier-balances/summary"


def bill_body(place, invoice, *, quantity="10", rate="50", tax=None, due=None, submit=True, day=None):
    body = {"supplier_id": place.supplier.id, "invoice_number": invoice,
            "purchase_date": (day or campus_today()).isoformat(),
            "items": [{"item_id": place.item.id, "quantity": quantity, "unit_id": place.kg.id, "unit_rate": rate}],
            "submit_for_verification": submit}
    if tax is not None:
        body["tax_amount"] = tax
    if due is not None:
        body["due_date"] = due.isoformat()
    return body


def new_bill(client, place, invoice, **kwargs):
    response = client.post(BILLS, json=bill_body(place, invoice, **kwargs))
    assert response.status_code == 201, response.text
    return response.json()


def movements(db, campus_id):
    return db.query(StockMovement).filter(StockMovement.campus_id == campus_id).count()


# ============================================================
# SUPPLIER BILLS
# ============================================================

def test_bill_with_tax_and_due_date_totals_correctly(client, db, world):
    a = world.a
    act_as(client, a.manager)
    today = campus_today()
    bill = new_bill(client, a, "T-1", quantity="10", rate="50", tax="45.50", due=today + timedelta(days=15))
    detail = client.get(f"{BILLS}{bill['id']}").json()
    assert detail["subtotal"] == "500.00" and detail["tax_amount"] == "45.50"
    assert detail["grand_total"] == "545.50" and detail["due_date"] == (today + timedelta(days=15)).isoformat()
    assert detail["verification_status"] == "PENDING"


def test_bill_without_new_fields_is_recorded_as_before(client, world):
    act_as(client, world.a.manager)
    body = bill_body(world.a, "OLD-1")
    body.pop("submit_for_verification")
    response = client.post(BILLS, json=body)
    assert response.status_code == 201
    detail = client.get(f"{BILLS}{response.json()['id']}").json()
    assert detail["grand_total"] == "500.00" and detail["tax_amount"] == "0.00" and detail["due_date"] is None


def test_due_date_cannot_be_before_the_bill_date(client, world):
    act_as(client, world.a.manager)
    body = bill_body(world.a, "BAD-1", due=campus_today() - timedelta(days=1))
    response = client.post(BILLS, json=body)
    assert response.status_code == 422 and "due date" in response.json()["detail"]


def test_duplicate_invoice_is_still_refused(client, world):
    act_as(client, world.a.manager)
    new_bill(client, world.a, "DUP-1")
    assert client.post(BILLS, json=bill_body(world.a, "DUP-1")).status_code == 409


def test_verification_flow_and_audit(client, db, world):
    a = world.a
    act_as(client, a.manager)
    bill = new_bill(client, a, "V-1", submit=False)
    url = f"{BILLS}{bill['id']}/verification"
    assert client.get(f"{BILLS}{bill['id']}").json()["verification_status"] == "DRAFT"
    assert client.post(url, json={"action": "verify"}).status_code == 409           # a draft is not verified
    assert client.post(url, json={"action": "submit"}).json()["verification_status"] == "PENDING"
    assert client.post(url, json={"action": "reject"}).status_code == 422           # a reason is required
    rejected = client.post(url, json={"action": "reject", "note": "Rate differs from the invoice"}).json()
    assert rejected["verification_status"] == "REJECTED" and rejected["verification_note"].startswith("Rate")
    assert client.post(url, json={"action": "submit"}).json()["verification_status"] == "PENDING"
    verified = client.post(url, json={"action": "verify"}).json()
    assert verified["verification_status"] == "VERIFIED" and verified["verified_by_name"] == a.manager.full_name
    assert client.post(url, json={"action": "verify"}).status_code == 409           # never twice
    actions = [log.action for log in db.query(AuditLog).filter(AuditLog.entity_type == "PURCHASE_VERIFICATION",
                                                                AuditLog.entity_id == bill["id"])]
    assert actions == ["SUBMIT", "REJECT", "SUBMIT", "VERIFY"]
    history = client.get(url).json()["events"]
    assert [(e["action"], e["to"]) for e in history] == [
        ("RECORD", "DRAFT"), ("SUBMIT", "PENDING"), ("REJECT", "REJECTED"), ("SUBMIT", "PENDING"), ("VERIFY", "VERIFIED")]
    assert history[2]["note"].startswith("Rate") and history[4]["by"] == a.manager.full_name


def test_verification_never_changes_stock_or_payment(client, db, world):
    a = world.a
    act_as(client, a.manager)
    before = movements(db, a.campus.id)
    bill = new_bill(client, a, "NS-1")
    client.post(f"{BILLS}{bill['id']}/verification", json={"action": "verify"})
    assert movements(db, a.campus.id) == before                                  # a bill never adds stock
    row = next(r for r in client.get(BALANCES).json()["items"] if r["purchase_id"] == bill["id"])
    assert row["payment_status"] == "UNPAID" and row["verification_status"] == "VERIFIED"


def test_verification_permissions_and_campus(client, db, world):
    a, b = world.a, world.b
    act_as(client, a.manager)
    bill = new_bill(client, a, "P-1")
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "purchase_bill.read")
    assert client.post(f"{BILLS}{bill['id']}/verification", json={"action": "verify"}).status_code == 403
    act_as(client, b.manager)
    assert client.post(f"{BILLS}{bill['id']}/verification", json={"action": "verify"}).status_code == 404
    assert client.get(f"{BILLS}{bill['id']}/verification").status_code == 404        # history stays on its campus


def test_bill_list_overdue_filters_and_summary(client, db, world):
    a = world.a
    act_as(client, a.manager)
    today = campus_today()
    late = new_bill(client, a, "L-1", day=today - timedelta(days=20), due=today - timedelta(days=5))
    paid = new_bill(client, a, "PD-1", due=today - timedelta(days=1), day=today - timedelta(days=2))
    part = new_bill(client, a, "PT-1", rate="100")
    for bill, amount in ((paid, "500.00"), (part, "200.00")):
        assert client.post(f"/api/purchases/{bill['id']}/payments", json={
            "payment_date": today.isoformat(), "amount": amount, "payment_method": "UPI"}).status_code == 201
    rows = {r["invoice_number"]: r for r in client.get(BALANCES, params={"page_size": 100}).json()["items"]}
    assert rows["L-1"]["overdue"] is True and rows["PD-1"]["overdue"] is False      # paid bills are never overdue
    assert rows["PT-1"]["payment_status"] == "PARTIALLY_PAID" and rows["L-1"]["item_count"] == 1
    assert rows["L-1"]["created_by_name"] == a.manager.full_name
    overdue = client.get(BALANCES, params={"payment": "OVERDUE"}).json()["items"]
    assert [r["invoice_number"] for r in overdue] == ["L-1"]
    pending = client.get(BALANCES, params={"verification": "PENDING", "page_size": 100}).json()["items"]
    assert {r["invoice_number"] for r in pending} == {"L-1", "PD-1", "PT-1"}
    by_total = client.get(BALANCES, params={"sort": "total", "direction": "desc", "page_size": 100}).json()["items"]
    totals = [Decimal(r["grand_total"]) for r in by_total]
    assert totals == sorted(totals, reverse=True)
    summary = client.get(SUMMARY).json()
    # world.a already has one bill of 1000.00 (A-INV-1, not reviewed).
    assert summary["total_bills"] == 4 and summary["total_billed"] == "3000.00"
    assert summary["amount_paid"] == "700.00" and summary["outstanding"] == "2300.00"
    assert summary["overdue_bills"] == 1 and summary["overdue_amount"] == "500.00"
    assert summary["partially_paid_bills"] == 1 and summary["awaiting_verification"] == 3


def test_bill_lists_never_cross_campuses(client, world):
    act_as(client, world.b.manager)
    assert {r["invoice_number"] for r in client.get(BALANCES).json()["items"]} == {"B-INV-1"}
    assert client.get(SUMMARY).json()["total_bills"] == 1


# ============================================================
# PURCHASE ORDERS
# ============================================================

def test_order_prices_give_an_estimated_total_and_no_stock(client, db, world):
    a = world.a
    act_as(client, a.manager)
    before = movements(db, a.campus.id)
    body = {"supplier_id": a.supplier.id, "order_date": campus_today().isoformat(),
            "items": [{"item_id": a.item.id, "quantity": "12.5", "unit_id": a.kg.id, "unit_rate": "42"}]}
    order = client.post("/api/purchase-orders", json=body)
    assert order.status_code == 201, order.text
    detail = client.get(f"/api/purchase-orders/{order.json()['id']}").json()
    assert detail["estimated_total"] == "525.00" and detail["items"][0]["line_total"] == "525.00"
    assert detail["items"][0]["unit_rate"] == "42.0000"
    assert client.post(f"/api/purchase-orders/{order.json()['id']}/place").status_code == 200
    assert movements(db, a.campus.id) == before                                  # ordering never adds stock
    listing = client.get("/api/purchase-orders").json()
    assert listing["receiving_counts"]["NOT_RECEIVED"] == 1


def test_order_without_prices_has_no_estimate(client, world):
    a = world.a
    act_as(client, a.manager)
    body = {"supplier_id": a.supplier.id, "order_date": campus_today().isoformat(),
            "items": [{"item_id": a.item.id, "quantity": "5", "unit_id": a.kg.id}]}
    order = client.post("/api/purchase-orders", json=body).json()
    assert client.get(f"/api/purchase-orders/{order['id']}").json()["estimated_total"] is None


# ============================================================
# OUTSOURCED FOOD ITEMS
# ============================================================

ITEMS = "/api/outsourced-orders/items"
OPTIONS = "/api/outsourced-orders/options"


def item_body(place, name="Veg Biryani", **extra):
    return {"name": name, "category_id": place.category.id, "unit_id": place.kg.id, **extra}


def test_manager_adds_an_outsourced_item_that_appears_at_once(client, db, world):
    a = world.a
    act_as(client, a.manager)
    assert client.get(OPTIONS).json()["items"] == []                              # the reported empty dropdown
    before = movements(db, a.campus.id)
    created = client.post(ITEMS, json=item_body(a, default_supplier_id=a.supplier.id, default_unit_price="120",
                                                description="Packed per kg"))
    assert created.status_code == 201, created.text
    options = client.get(OPTIONS).json()
    row = next(i for i in options["items"] if i["id"] == created.json()["id"])
    assert row["name"] == "Veg Biryani" and row["default_supplier_id"] == a.supplier.id
    assert row["default_unit_price"] == "120.0000" and row["is_active"] is True and options["can_manage_items"]
    item = db.get(Item, row["id"])
    assert item.item_kind == "OUTSOURCED" and movements(db, a.campus.id) == before    # no stock is created
    assert db.query(AuditLog).filter(AuditLog.entity_type == "ITEM", AuditLog.entity_id == item.id,
                                     AuditLog.action == "CREATE").count() == 1


def test_outsourced_item_names_are_unique_per_campus(client, world):
    a, b = world.a, world.b
    act_as(client, a.manager)
    assert client.post(ITEMS, json=item_body(a, "Chapati")).status_code == 201
    assert client.post(ITEMS, json=item_body(a, "  chapati ")).status_code == 409
    assert client.post(ITEMS, json=item_body(a, "rice")).status_code == 409        # an existing stock item
    act_as(client, b.manager)
    assert client.post(ITEMS, json=item_body(b, "Chapati")).status_code == 201     # another campus may


def test_outsourced_item_permissions_and_campus_checks(client, db, world):
    a, b = world.a, world.b
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "outsourced_food.read")
    grant(db, a.staff, a.admin, "outsourced_food.create")
    assert client.post(ITEMS, json=item_body(a)).status_code == 403               # STAFF never set item kinds
    act_as(client, a.manager)
    assert client.post(ITEMS, json=item_body(a, default_supplier_id=b.supplier.id)).status_code == 422
    assert client.post(ITEMS, json={**item_body(a), "category_id": b.category.id}).status_code == 422


def test_outsourced_item_can_be_edited_and_deactivated(client, world):
    a = world.a
    act_as(client, a.manager)
    item = client.post(ITEMS, json=item_body(a, "Samosa")).json()
    updated = client.put(f"{ITEMS}/{item['id']}", json=item_body(a, "Samosa (large)", is_active=False))
    assert updated.status_code == 200 and updated.json()["is_active"] is False
    assert client.put(f"{ITEMS}/{a.item.id}", json=item_body(a, "Not outsourced")).status_code == 404


# ============================================================
# DASHBOARD
# ============================================================

URL = "/api/dashboard/analytics"


def test_dashboard_kpis_and_charts_come_from_records(client, db, world):
    a = world.a
    act_as(client, a.manager)
    today = campus_today()
    new_bill(client, a, "D-1", quantity="4", rate="25", due=today - timedelta(days=1), day=today - timedelta(days=3))
    data = client.get(URL).json()
    kpis, charts = data["kpis"], data["charts"]
    assert kpis["inventory"]["items"] >= 1 and set(kpis["purchases"]) >= {"spend", "bills", "outstanding", "orders"}
    assert kpis["purchases"]["spend"] == "100.00" and kpis["purchases"]["bills"] == 1
    assert sum(Decimal(p["amount"]) for p in charts["spend_series"]["points"]) == Decimal("100.00")
    assert charts["spend_by_supplier"][0]["name"] == a.supplier.name
    assert kpis["purchases"]["outstanding"]["overdue_bills"] == 1
    assert any(i["kind"] == "OVERDUE_BILLS" and i["link"].endswith("tab=bills") for i in data["insights"])
    assert data["summary"] and "₹100.00" in data["summary"]
    # The fixture's 1000.00 bill of 1 Nov falls in the previous 30 days.
    assert kpis["purchases"]["spend_change"] == {"previous": "1000.00", "percent": "-90.0"}
    assert "tasks" in kpis and "filter_choices" in data


def test_no_comparison_without_previous_data(client, db, world):
    act_as(client, world.b.manager)
    data = client.get(URL, params={"date_from": "2026-11-01", "date_to": campus_today().isoformat()}).json()
    assert data["kpis"]["purchases"]["spend_change"] is None


def test_dashboard_filters_are_checked_against_the_campus(client, world):
    a, b = world.a, world.b
    act_as(client, a.manager)
    assert client.get(URL, params={"supplier_id": b.supplier.id}).status_code == 404
    assert client.get(URL, params={"category_id": a.category.id}).status_code == 200
    one = client.get(URL, params={"item_id": a.item.id}).json()
    assert one["charts"]["movement_trend"]["measure"] == "quantity" and one["charts"]["movement_trend"]["unit"] == "kg"
    assert client.get(URL).json()["charts"]["movement_trend"]["measure"] == "entries"


def test_staff_dashboard_shows_only_what_they_may_read(client, db, world):
    a = world.a
    act_as(client, a.staff)
    grant(db, a.staff, a.admin, "dashboard.read")
    grant(db, a.staff, a.admin, "task.read")
    data = client.get(URL).json()
    assert set(data["kpis"]) == {"tasks"} and data["charts"] == {}
    assert data["insights"] == [] and "suppliers" not in data["filter_choices"]


def test_stock_value_only_when_every_item_has_a_cost(client, db, kitchen):
    act_as(client, kitchen.a.manager)
    inventory = client.get(URL).json()["kpis"]["inventory"]
    if inventory["items_without_cost"]:
        assert inventory["stock_value"] is None
    else:
        assert inventory["stock_value"] is not None
