import json
import re
import sys
from decimal import Decimal
from pathlib import Path

SOURCE = Path("zaitoon_inventory.txt")
OUTPUT = Path("zaitoon_inventory_import.json")

CODE_RE = re.compile(r"^INV-\d{4}$", re.I)

ROW_RE = re.compile(
    r"^(.*?)\s+—\s+"
    r"(\d+(?:\.\d+)?)\s+([A-Za-z]+)\s+"
    r"(\d+(?:\.\d+)?)\s+([A-Za-z]+)\s+"
    r"(₹[\d,]+(?:\.\d+)?|—)\s+"
    r"(In Stock|Low Stock|Out of Stock)$",
    re.I,
)


def parse():
    if not SOURCE.exists():
        sys.exit(
            f"Missing {SOURCE}. Save your inventory list in this file first."
        )

    lines = SOURCE.read_text(encoding="utf-8").splitlines()

    records = []
    seen = {}
    duplicates = []
    errors = []

    for i, line in enumerate(lines):
        code = line.strip()

        if not CODE_RE.fullmatch(code):
            continue

        name = None
        for previous in reversed(lines[:i]):
            candidate = previous.strip()
            if candidate and re.search(r"[A-Za-z]", candidate):
                name = candidate
                break

        row = None
        for following in lines[i + 1:]:
            if following.strip():
                row = re.sub(r"\s+", " ", following.strip())
                break

        if not name or not row:
            errors.append(f"{code}: missing name or data")
            continue

        match = ROW_RE.fullmatch(row)
        if not match:
            errors.append(f"{code} ({name}): {row}")
            continue

        category, qty, unit, minimum, min_unit, price, status = (
            match.groups()
        )

        key = name.casefold()

        record = {
            "name": name,
            "inventory_code": code.upper(),
            "category": category.strip(),
            "quantity": str(Decimal(qty)),
            "unit": unit,
            "minimum_stock": str(Decimal(minimum)),
            "minimum_unit": min_unit,
            "price": (
                str(Decimal(price.replace("₹", "").replace(",", "")))
                if price != "—" else None
            ),
            "source_status": status,
        }

        if key in seen:
            duplicates.append({
                "name": name,
                "kept_code": seen[key],
                "skipped_code": code.upper(),
            })
            continue

        seen[key] = code.upper()
        records.append(record)

    OUTPUT.write_text(
        json.dumps(records, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("\n========== IMPORT PREVIEW ==========")
    print("Unique items:", len(records))
    print("Duplicate names skipped:", len(duplicates))
    print("Parsing errors:", len(errors))
    print("Output:", OUTPUT)

    if duplicates:
        print("\nDUPLICATES:")
        for item in duplicates:
            print(item)

    if errors:
        print("\nPARSING ERRORS:")
        for error in errors:
            print(error)

    print("\nNo database changes were made.")


if __name__ == "__main__":
    parse()
