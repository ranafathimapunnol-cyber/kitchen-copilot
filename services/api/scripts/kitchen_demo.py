"""Kitchen operations demo data (python scripts/seed.py --demo-kitchen).

Adds one realistic week of kitchen activity to the synthetic demo campus
KC-DEMO-NORTH only (created by `seed.py --demo`); it refuses any campus
whose code does not start with KC-DEMO-, so real campus data is never
touched. Needs migration d9f1b3a7c5e2 (M5).

Everything goes through the same application functions the screens use
(record purchase, record consumption, record waste, alert evaluation), so
stock, the ledger and the alerts are real, not invented figures.

Safe to run more than once: every record has a fixed demo key (invoice
numbers DEMO-OPS-*, consumption references DEMO-OPS-C*, waste notes
"[demo] ...", menus by date and meal, roster names, inspections by person
and date, rules by name) and existing ones are skipped. Dates are relative
to an anchor: the day of the first run (taken from the first demo purchase
on later runs), so a rerun on another day adds nothing.

Alert emails are not sent while seeding; their action runs stay PENDING and
can be sent from Alerts > Actions.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from app.core.clock import campus_today
from app.models import Campus, Category, Item, Supplier, Unit, User, UserRole
from app.models.daily_menus import DailyMenu
from app.models.kitchen_ops import AlertRule, HygieneInspection, KitchenStaff
from app.models.purchases import Purchase
from app.models.stock import KitchenIssue
from app.models.waste import WasteRecord

DEMO_CAMPUS = "KC-DEMO-NORTH"
MARK = "[demo]"

SUPPLIERS = [
    ("Demo Fresh Farms", "Ravi Menon", "+91 98470 11001", "12 Market Road", "Kochi", "Kerala"),
    ("Demo Spice House", "Fathima Rasheed", "+91 98470 11002", "4 Spice Lane", "Kozhikode", "Kerala"),
    ("Demo Dairy Co-op", "Joseph Thomas", "+91 98470 11003", "Milk Society Building", "Thrissur", "Kerala"),
    ("Demo Grain Mart", "Anand Pillai", "+91 98470 11004", "Wholesale Yard 7", "Kannur", "Kerala"),
    ("Demo Veg Traders", "Suresh Kumar", "+91 98470 11005", "Stall 21, Veg Market", "Payyanur", "Kerala"),
]

# name, category, unit symbol (created if missing), emoji, minimum stock
ITEMS = [
    ("Basmati Rice", "Grains", "kg", "🍚", "25"),
    ("Atta", "Grains", "kg", "🌾", "20"),
    ("Toor Dal", "Pulses", "kg", "🫘", "10"),
    ("Onion", "Vegetables", "kg", "🧅", "15"),
    ("Tomato", "Vegetables", "kg", "🍅", "10"),
    ("Potato", "Vegetables", "kg", "🥔", "15"),
    ("Milk", "Dairy Products", "L", "🥛", "20"),
    ("Paneer", "Dairy Products", "kg", "🧀", "3"),
    ("Sunflower Oil", "Oils", "L", "🛢️", "10"),
    ("Turmeric Powder", "Spices", "kg", "🧂", "1"),
]
UNIT_NAMES = {"kg": ("Kilogram", "weight"), "L": ("Litre", "volume")}

# invoice, supplier, days before anchor, [(item, quantity, rate, expiry offset days from anchor or None)]
PURCHASES = [
    ("DEMO-OPS-001", "Demo Grain Mart", 7, [("Basmati Rice", "60", "92", None), ("Atta", "40", "38", None),
                                            ("Toor Dal", "20", "128", None), ("Turmeric Powder", "2", "210", 120)]),
    ("DEMO-OPS-002", "Demo Veg Traders", 7, [("Onion", "30", "34", 10), ("Tomato", "20", "28", 4),
                                             ("Potato", "30", "26", 14)]),
    ("DEMO-OPS-003", "Demo Dairy Co-op", 6, [("Milk", "40", "52", 2), ("Paneer", "6", "340", 3)]),
    ("DEMO-OPS-004", "Demo Spice House", 7, [("Sunflower Oil", "15", "148", 180)]),
    ("DEMO-OPS-005", "Demo Fresh Farms", 3, [("Onion", "15", "36", 12), ("Tomato", "12", "30", 5),
                                             ("Milk", "30", "54", 3)]),
]

# reference, days before anchor, meal, [(item, quantity)]
CONSUMPTION = [
    ("DEMO-OPS-C01", 6, "BREAKFAST", [("Atta", "6"), ("Milk", "8"), ("Sunflower Oil", "1")]),
    ("DEMO-OPS-C02", 6, "LUNCH", [("Basmati Rice", "9"), ("Toor Dal", "3"), ("Onion", "4"), ("Tomato", "3")]),
    ("DEMO-OPS-C03", 5, "DINNER", [("Atta", "7"), ("Potato", "6"), ("Onion", "3"), ("Sunflower Oil", "1.5")]),
    ("DEMO-OPS-C04", 4, "LUNCH", [("Basmati Rice", "10"), ("Toor Dal", "3.5"), ("Tomato", "4"), ("Turmeric Powder", "0.2")]),
    ("DEMO-OPS-C05", 3, "SNACK", [("Potato", "5"), ("Sunflower Oil", "2"), ("Milk", "6")]),
    ("DEMO-OPS-C06", 2, "DINNER", [("Paneer", "3"), ("Onion", "5"), ("Atta", "8"), ("Milk", "5")]),
    ("DEMO-OPS-C07", 1, "LUNCH", [("Basmati Rice", "11"), ("Toor Dal", "4"), ("Potato", "7"), ("Tomato", "5")]),
    ("DEMO-OPS-C08", 1, "BREAKFAST", [("Atta", "6"), ("Milk", "9")]),
]

# days before anchor, item, quantity, reason, note
WASTE = [
    (2, "Tomato", "3", "SPOILED", "Soft tomatoes found during storage check"),
    (2, "Milk", "4", "EXPIRED", "Packets past use-by date"),
    (1, "Potato", "2.5", "DAMAGED", "Sprouted and bruised"),
    (1, "Onion", "1.5", "SPOILED", "Rotten at the bottom of the sack"),
]

MENUS = {
    "BREAKFAST": [["Idli", "Sambar", "Coconut chutney"], ["Puttu", "Kadala curry"], ["Appam", "Vegetable stew"],
                  ["Upma", "Banana", "Tea"], ["Dosa", "Tomato chutney"], ["Poori", "Potato masala"],
                  ["Idiyappam", "Egg curry"]],
    "LUNCH": [["Rice", "Toor dal", "Cabbage thoran", "Pickle"], ["Ghee rice", "Chicken curry", "Salad"],
              ["Rice", "Sambar", "Avial", "Papad"], ["Veg biryani", "Raita"], ["Rice", "Fish curry", "Beans thoran"],
              ["Chapati", "Paneer butter masala", "Jeera rice"], ["Rice", "Rasam", "Potato fry"]],
    "SNACK": [["Banana fritters", "Tea"], ["Samosa", "Tea"], ["Biscuits", "Milk"], ["Vada", "Coffee"],
              ["Cake", "Tea"], ["Cutlet", "Tea"], ["Unniyappam", "Coffee"]],
    "DINNER": [["Chapati", "Dal tadka"], ["Kanji", "Payar"], ["Parotta", "Veg kurma"], ["Chapati", "Egg roast"],
               ["Fried rice", "Gobi manchurian"], ["Dosa", "Sambar"], ["Chapati", "Chana masala"]],
}

STAFF = [
    ("Lakshmi Nair", "Head Cook", "+91 94470 22001"),
    ("Abdul Rahman", "Cook", "+91 94470 22002"),
    ("Mini Joseph", "Kitchen Helper", "+91 94470 22003"),
    ("Sreejith P", "Dishwasher", "+91 94470 22004"),
    ("Anitha K", "Store Keeper", "+91 94470 22005"),
    ("Biju Varghese", "Cleaner", "+91 94470 22006"),
]

# staff name, days before anchor, result, score, notes
INSPECTIONS = [
    ("Lakshmi Nair", 6, "PASS", 94, "Uniform, hairnet and nails in order."),
    ("Abdul Rahman", 6, "PASS", 88, None),
    ("Mini Joseph", 5, "FAIL", 52, "No hairnet during preparation; retrained."),
    ("Sreejith P", 4, "PASS", 81, None),
    ("Anitha K", 3, "PASS", 90, "Store labels up to date."),
    ("Biju Varghese", 2, "PASS", 79, None),
    ("Mini Joseph", 1, "PASS", 85, "Re-inspection after retraining."),
    ("Abdul Rahman", 0, "FAIL", 58, "Handled cooked food without gloves."),
]

RULES = [
    {"name": "Low stock (any item)", "description": "Stock fell below the item's minimum stock.",
     "condition_type": "LOW_STOCK", "severity": "MEDIUM"},
    {"name": "Out of stock", "description": "An item that was stocked has run out.",
     "condition_type": "OUT_OF_STOCK", "severity": "HIGH"},
    {"name": "Expiring within 3 days", "description": "Purchased stock expiring soon.",
     "condition_type": "NEAR_EXPIRY", "threshold": Decimal("3"), "severity": "HIGH"},
    {"name": "Hygiene inspection failed", "description": "A kitchen staff member failed an inspection.",
     "condition_type": "HYGIENE_FAIL", "period_days": 30, "severity": "CRITICAL"},
    {"name": "Daily waste above ₹400", "description": "Estimated cost of waste in one day.",
     "condition_type": "WASTE_LIMIT", "threshold": Decimal("400"), "period_days": 1, "waste_measure": "COST",
     "severity": "MEDIUM"},
    {"name": "Overdue kitchen tasks", "description": "Tasks still open after their due date.",
     "condition_type": "TASK_OVERDUE", "threshold": Decimal("0"), "severity": "LOW"},
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def seed_kitchen_demo(db, campus_code: str = DEMO_CAMPUS) -> dict:
    from app.api.routes.inventory_ops import WasteIn, record_waste
    from app.api.routes.simple_ops import (
        ConsumptionLine, PurchaseLineIn, RecordConsumption, RecordPurchase, record_consumption, record_purchase,
    )
    from app.services import alerts as alert_service

    if not campus_code.startswith("KC-DEMO-"):
        raise ValueError("Kitchen demo data is only added to a KC-DEMO- campus.")
    campus = db.query(Campus).filter(Campus.code == campus_code).first()
    if campus is None:
        raise ValueError(f"Demo campus {campus_code} not found. Run `python scripts/seed.py --demo` first.")
    if not alert_service.alerts_ready(db):
        raise ValueError("Migration d9f1b3a7c5e2 (M5) is not applied.")
    admin = db.query(User).filter(User.campus_id == campus.id, User.role == UserRole.ADMIN).order_by(User.id).first()
    manager = (db.query(User).filter(User.campus_id == campus.id, User.role == UserRole.KITCHEN_MANAGER)
               .order_by(User.id).first())
    if not admin or not manager:
        raise ValueError("The demo campus needs its demo Admin and Kitchen Manager (seed.py --demo).")

    first = db.query(Purchase).filter(Purchase.campus_id == campus.id, Purchase.invoice_number == "DEMO-OPS-001").first()
    anchor = (first.purchase_date + timedelta(days=7)) if first else campus_today()
    day = lambda back: anchor - timedelta(days=back)  # noqa: E731
    counts = {k: 0 for k in ("suppliers", "items", "purchases", "consumption", "waste", "menus", "staff",
                             "inspections", "rules", "alerts")}

    # Suppliers
    suppliers = {}
    for name, contact, phone, address, city, state in SUPPLIERS:
        s = db.query(Supplier).filter(Supplier.campus_id == campus.id, Supplier.name == name).first()
        if not s:
            s = Supplier(campus_id=campus.id, name=name, contact_person=contact, phone=phone, address=address,
                         city=city, state=state, is_active=True)
            db.add(s)
            counts["suppliers"] += 1
        suppliers[name] = s
    db.flush()

    # Items
    items = {}
    for name, category_name, symbol, emoji, minimum in ITEMS:
        category = db.query(Category).filter(Category.campus_id == campus.id, Category.name == category_name).first()
        if not category:
            category = Category(campus_id=campus.id, name=category_name)
            db.add(category)
            db.flush()
        item = db.query(Item).filter(Item.campus_id == campus.id, Item.name == name).first()
        if not item:
            unit = db.query(Unit).filter(Unit.campus_id == campus.id, Unit.symbol == symbol).first()
            if not unit:
                unit_name, dimension = UNIT_NAMES[symbol]
                unit = Unit(campus_id=campus.id, name=unit_name, symbol=symbol, dimension=dimension)
                db.add(unit)
                db.flush()
            item = Item(campus_id=campus.id, name=name, category_id=category.id, standard_unit_id=unit.id,
                        minimum_stock=Decimal(minimum), is_active=True)
            db.add(item)
            counts["items"] += 1
        if not item.emoji:
            item.emoji = emoji
        item.minimum_stock = Decimal(minimum)
        items[name] = item
    db.commit()

    # Seeding never emails: alert runs stay PENDING (Alerts > Actions can send them).
    alert_service.DELIVER_EMAIL = False
    try:
        for invoice, supplier, back, lines in PURCHASES:
            if db.query(Purchase.id).filter(Purchase.campus_id == campus.id, Purchase.invoice_number == invoice).first():
                continue
            record_purchase(RecordPurchase(
                supplier_id=suppliers[supplier].id, purchase_date=day(back), invoice_number=invoice,
                notes=f"{MARK} weekly stock",
                lines=[PurchaseLineIn(item_id=items[i].id, quantity=Decimal(q), unit_rate=Decimal(r),
                                      expiry_date=day(-e) if e is not None else None) for i, q, r, e in lines]),
                db=db, user=manager)
            counts["purchases"] += 1

        existing_refs = {r for (r,) in db.query(KitchenIssue.reference).filter(
            KitchenIssue.campus_id == campus.id, KitchenIssue.reference.like("DEMO-OPS-C%"))}
        for reference, back, meal, lines in CONSUMPTION:
            if reference in existing_refs:
                continue
            record_consumption(RecordConsumption(
                consumption_date=day(back), consumption_type=meal, reference=reference, notes=f"{MARK} daily use",
                lines=[ConsumptionLine(item_id=items[i].id, quantity=Decimal(q)) for i, q in lines]),
                db=db, user=manager)
            counts["consumption"] += 1

        for back, item_name, quantity, reason, note in WASTE:
            notes = f"{MARK} {note}"
            if db.query(WasteRecord.id).filter(WasteRecord.campus_id == campus.id, WasteRecord.notes == notes).first():
                continue
            record_waste(WasteIn(item_id=items[item_name].id, quantity=Decimal(quantity), waste_date=day(back),
                                 reason=reason, notes=notes), db=db, user=manager)
            counts["waste"] += 1

        # Menus: one week, four meals a day.
        for back in range(6, -1, -1):
            for meal, week in MENUS.items():
                menu_day = day(back)
                exists = db.query(DailyMenu.id).filter(DailyMenu.campus_id == campus.id, DailyMenu.menu_date == menu_day,
                                                       DailyMenu.meal_type == meal).first()
                if not exists:
                    db.add(DailyMenu(campus_id=campus.id, meal_type=meal, menu_date=menu_day, items=week[6 - back],
                                     description=f"{MARK} weekly menu", created_by=manager.id,
                                     created_at=_now(), updated_at=_now()))
                    counts["menus"] += 1

        # Staff roster and inspections.
        roster = {}
        for name, position, phone in STAFF:
            person = db.query(KitchenStaff).filter(KitchenStaff.campus_id == campus.id, KitchenStaff.full_name == name,
                                                   KitchenStaff.is_deleted.is_(False)).first()
            if not person:
                person = KitchenStaff(campus_id=campus.id, full_name=name, position=position, phone=phone,
                                      status="ACTIVE", is_deleted=False, created_by=admin.id,
                                      created_at=_now(), updated_at=_now())
                db.add(person)
                counts["staff"] += 1
            roster[name] = person
        db.flush()
        for name, back, result, score, notes in INSPECTIONS:
            when = day(back)
            if db.query(HygieneInspection.id).filter(HygieneInspection.staff_id == roster[name].id,
                                                     HygieneInspection.inspection_date == when).first():
                continue
            db.add(HygieneInspection(campus_id=campus.id, staff_id=roster[name].id, inspection_date=when, result=result,
                                     score=score, notes=notes, inspected_by=manager.id, created_at=_now()))
            counts["inspections"] += 1

        for spec in RULES:
            if db.query(AlertRule.id).filter(AlertRule.campus_id == campus.id, AlertRule.name == spec["name"]).first():
                continue
            db.add(AlertRule(campus_id=campus.id, is_enabled=True, send_email=False, notify_managers=True,
                             notify_in_app=True, recipient_user_ids=[admin.id], created_by=admin.id,
                             created_at=_now(), updated_at=_now(), **spec))
            counts["rules"] += 1
        db.commit()

        counts["alerts"] = len(alert_service.evaluate_campus(db, campus.id, deliver=False))
    finally:
        alert_service.DELIVER_EMAIL = True
    return {"campus": campus.code, "anchor": anchor.isoformat(), "created": counts}
