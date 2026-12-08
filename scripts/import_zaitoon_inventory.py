import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.db.session import SessionLocal
from app.api.routes.master_data import record_audit
from app.api.routes.simple_ops import (
    ItemFields,
    check_item_fields,
    resolve_unit,
)
from app.api.routes.stock import (
    OpeningCreate,
    OpeningLineInput,
    record_opening_stock,
)
from app.core.clock import campus_today
from app.models.master_data import Category, Item, Unit
from app.models.purchases import StockMovement
from app.models.stock import StockOpening
from app.models.user import User


CAMPUS_ID = 3
ADMIN_ID = 14
JSON_PATH = Path("/tmp/zaitoon_inventory_import.json")

UNIT_MAP = {
    "kg": "kg",
    "litre": "l",
    "nos": "nos",
    "pack": "pack",
    "box": "box",
    "piece": "piece",
}


def load_data():
    if not JSON_PATH.exists():
        raise FileNotFoundError(f"Missing import file: {JSON_PATH}")

    data = json.loads(JSON_PATH.read_text())

    if not isinstance(data, list):
        raise ValueError("Expected the inventory JSON to contain a list.")

    if len(data) != 201:
        raise ValueError(f"Expected 201 unique records, found {len(data)}.")

    required = {
        "name", "inventory_code", "category", "quantity",
        "unit", "minimum_stock", "minimum_unit", "price",
    }

    for index, row in enumerate(data, 1):
        missing = required - row.keys()
        if missing:
            raise ValueError(f"Record {index} is missing: {sorted(missing)}")

        if row["unit"].strip().casefold() != row["minimum_unit"].strip().casefold():
            raise ValueError(
                f"{row['name']}: quantity and minimum-stock units differ."
            )

        if row["unit"].strip().casefold() not in UNIT_MAP:
            raise ValueError(f"{row['name']}: unsupported unit {row['unit']}.")

    return data


def normalized_category(value):
    value = value.strip()
    if value in {"—", "-", ""}:
        return "Others"
    return value


def get_category(db, name):
    return db.query(Category).filter(
        Category.campus_id == CAMPUS_ID,
        func.lower(Category.name) == name.casefold(),
    ).first()


def get_existing_item(db, name):
    return db.query(Item).filter(
        Item.campus_id == CAMPUS_ID,
        func.lower(Item.name) == name.casefold(),
    ).first()


def get_imported_item_by_code(db, code):
    return db.query(Item).filter(
        Item.campus_id == CAMPUS_ID,
        Item.description.ilike(f"%Inventory code: {code}%"),
    ).first()


def get_piece_unit(db, user):
    unit = db.query(Unit).filter(
        Unit.campus_id == CAMPUS_ID,
        func.lower(Unit.name) == "piece",
    ).first()

    if unit:
        if not unit.is_active:
            raise ValueError("The existing Piece unit is inactive.")
        return unit

    unit = db.query(Unit).filter(
        Unit.campus_id == CAMPUS_ID,
        func.lower(Unit.symbol) == "piece",
    ).first()

    if unit:
        if not unit.is_active:
            raise ValueError("The existing Piece unit is inactive.")
        return unit

    unit = Unit(
        campus_id=CAMPUS_ID,
        name="Piece",
        symbol="Piece",
        dimension="count",
        is_active=True,
    )
    db.add(unit)
    db.flush()

    record_audit(
        db, user, "CREATE", "UNIT", unit.id,
        {"name": "Piece", "symbol": "Piece", "dimension": "count",
         "source": "Zaitoon inventory import"},
    )
    return unit


def preview(db, data):
    categories = {
        name.casefold()
        for (name,) in db.query(Category.name).filter(
            Category.campus_id == CAMPUS_ID
        ).all()
    }

    units = {
        name.casefold()
        for name, in db.query(Unit.name).filter(
            Unit.campus_id == CAMPUS_ID
        ).all()
    }

    existing_names = {
        name.casefold()
        for (name,) in db.query(Item.name).filter(
            Item.campus_id == CAMPUS_ID
        ).all()
    }

    category_names = {
        normalized_category(row["category"])
        for row in data
    }

    unit_names = {
        row["unit"].strip()
        for row in data
    }

    new_categories = sorted(
        name for name in category_names
        if name.casefold() not in categories
    )

    from app.api.routes.simple_ops import UNIT_PRESETS

    new_units = []
    reused_units = []

    for source_name in sorted(unit_names):
        key = source_name.casefold()

        if key == "piece":
            canonical_name, canonical_symbol = "Piece", "Piece"
        else:
            preset = UNIT_PRESETS[UNIT_MAP[key]]
            canonical_name, canonical_symbol = preset[0], preset[1]

        exists = db.query(Unit.id).filter(
            Unit.campus_id == CAMPUS_ID,
            (func.lower(Unit.name) == canonical_name.casefold())
            | (func.lower(Unit.symbol) == canonical_symbol.casefold()),
        ).first()

        target = f"{source_name} -> {canonical_name}"
        if exists:
            reused_units.append(target)
        else:
            new_units.append(target)

    new_items = []
    existing_items = []

    for row in data:
        if row["name"].casefold() in existing_names:
            existing_items.append(row["name"])
        else:
            new_items.append(row)

    positive = [
        row for row in new_items
        if Decimal(row["quantity"]) > 0
    ]

    print("\n========== ZAITOON INVENTORY DRY RUN ==========")
    print(f"Campus ID: {CAMPUS_ID}")
    print(f"Source records: {len(data)}")
    print(f"New categories: {len(new_categories)}")
    print(f"New units: {len(new_units)}")
    print(f"Reused units: {len(reused_units)}")
    print(f"New items: {len(new_items)}")
    print(f"Existing items to skip: {len(existing_items)}")
    print(f"Positive opening-stock entries: {len(positive)}")
    print(f"Zero-stock items: {len(new_items) - len(positive)}")

    print("\nCategories to create:")
    for name in new_categories:
        print("  +", name)

    print("\nUnits to create:")
    for name in new_units:
        print("  +", name)
    print("\nUnits to reuse:")
    for name in reused_units:
        print("  =", name)

    print("\nExisting items to skip:")
    for name in existing_items:
        print("  -", name)

    print("\nPositive stock quantity totals by unit:")
    totals = Counter()
    for row in positive:
        totals[row["unit"]] += Decimal(row["quantity"])

    for unit, total in sorted(totals.items()):
        print(f"  {unit}: {total}")

    print("\nPrices remain in the original JSON reference file.")
    print("No database changes were made during this preview.")


def execute_import(db, user, data):
    category_cache = {}
    unit_cache = {}
    imported_items = {}
    opening_lines = []

    try:
        # Create or reuse categories.
        for row in data:
            name = normalized_category(row["category"])
            key = name.casefold()

            if key not in category_cache:
                category = get_category(db, name)

                if category is None:
                    category = Category(
                        campus_id=CAMPUS_ID,
                        name=name,
                        description="Imported from Zaitoon inventory",
                        is_active=True,
                    )
                    db.add(category)
                    db.flush()

                    record_audit(
                        db, user, "CREATE", "CATEGORY", category.id,
                        {"name": name, "source": "Zaitoon inventory import"},
                    )

                elif not category.is_active:
                    raise ValueError(
                        f"Category {name} exists but is inactive."
                    )

                category_cache[key] = category

        # Create or reuse units.
        for row in data:
            source_unit = row["unit"].strip()
            key = source_unit.casefold()

            if key not in unit_cache:
                choice = UNIT_MAP[key]

                if choice == "piece":
                    unit = get_piece_unit(db, user)
                else:
                    unit = resolve_unit(db, user, choice)

                unit_cache[key] = unit

        # Create items using the application's existing validation.
        for row in data:
            name = row["name"].strip()
            code = row["inventory_code"].strip()

            already_imported = get_imported_item_by_code(db, code)

            if already_imported:
                imported_items[code] = already_imported
                continue

            existing = get_existing_item(db, name)

            if existing:
                print(f"SKIPPED existing item: {name}")
                continue

            category = category_cache[
                normalized_category(row["category"]).casefold()
            ]
            unit = unit_cache[row["unit"].strip().casefold()]

            description = (
                f"Imported from Zaitoon inventory. Inventory code: {code}"
            )

            payload = ItemFields(
                name=name,
                category_id=category.id,
                unit=f"unit:{unit.id}",
                minimum_stock=Decimal(row["minimum_stock"]),
                description=description,
                is_active=True,
            )

            check_item_fields(db, user, payload)

            item = Item(
                campus_id=CAMPUS_ID,
                name=payload.name,
                category_id=payload.category_id,
                standard_unit_id=unit.id,
                minimum_stock=payload.minimum_stock,
                description=payload.description,
                is_active=True,
                emoji=None,
            )

            db.add(item)
            db.flush()

            record_audit(
                db, user, "CREATE", "ITEM", item.id,
                {
                    "name": name,
                    "inventory_code": code,
                    "unit": unit.symbol,
                    "source": "Zaitoon inventory import",
                },
            )

            imported_items[code] = item

        # Commit master data before posting the official stock opening.
        db.commit()

        # Prepare positive opening quantities only.
        for row in data:
            quantity = Decimal(row["quantity"])

            if quantity <= 0:
                continue

            code = row["inventory_code"].strip()
            item = imported_items.get(code)

            if item is None:
                continue

            # Never create another opening for an item that already
            # has an opening record or any ledger movement.
            has_opening = db.query(StockOpening.id).filter(
                StockOpening.campus_id == CAMPUS_ID,
                StockOpening.item_id == item.id,
            ).first()

            has_movement = db.query(StockMovement.id).filter(
                StockMovement.campus_id == CAMPUS_ID,
                StockMovement.item_id == item.id,
            ).first()

            if has_opening or has_movement:
                print(f"SKIPPED existing stock history: {item.name}")
                continue

            opening_lines.append(
                OpeningLineInput(
                    item_id=item.id,
                    quantity=quantity,
                    unit_id=item.standard_unit_id,
                    remarks=f"Initial inventory import; code {code}",
                )
            )

        if opening_lines:
            payload = OpeningCreate(
                effective_date=campus_today(),
                lines=opening_lines,
                remarks="Zaitoon initial inventory import",
            )

            # Uses the application's official validated stock workflow.
            result = record_opening_stock(
                payload,
                db=db,
                user=user,
            )

            print(
                f"\nOpening stock recorded: {len(result['items'])} items"
            )

        print("\n========== IMPORT COMPLETED ==========")
        print(f"Source records: {len(data)}")
        print(f"Items processed: {len(imported_items)}")
        print(f"Opening-stock lines submitted: {len(opening_lines)}")
        print("Prices were not added to purchases or stock movements.")

    except Exception:
        db.rollback()
        raise


def main():
    execute = "--execute" in sys.argv
    data = load_data()

    db = SessionLocal()

    try:
        user = db.query(User).filter(
            User.id == ADMIN_ID,
            User.campus_id == CAMPUS_ID,
            User.email == "admin@kitchencopilot.com",
            User.is_active.is_(True),
        ).first()

        if not user:
            raise RuntimeError(
                "The expected active Zaitoon Admin account was not found."
            )

        if not execute:
            preview(db, data)
            print("\nTo perform the import after reviewing the preview:")
            print("python /tmp/import_zaitoon_inventory.py --execute")
            return

        print("EXECUTION MODE: database changes will be made.")
        print("Campus: Zaitoon (K001)")
        print("Actor: admin@kitchencopilot.com")

        execute_import(db, user, data)

    finally:
        db.close()


if __name__ == "__main__":
    main()
