"""Approval requests prepared by Kitchen Copilot (4 Dec 2026).

The agent never changes stock, bills or orders. A request such as "Add 400 kg
of rice to stock" becomes:

  DRAFT    prepared here from the conversation, with a confirmation summary
  PENDING  after the requester presses "Submit for approval"
  APPROVED -> EXECUTED | FAILED   when an authorised person (the requester too) approves it
  REJECTED | CANCELLED | EXPIRED  otherwise

Only on approval does app/agent/executor.py run the existing application
function (the simple purchase: supplier bill + accepted goods receipt + stock
movements in one transaction). This module only validates and prepares.

Interim rules (not client decisions):
- quantities and prices are converted to the item's standard unit through
  the campus's recorded unit conversions; without one the request is refused;
- the unit price is per the unit the person names (per kg for "400 kg");
- a stock receipt request needs purchase_bill.create or goods_receipt.create;
  deciding needs purchase_bill.create plus goods_receipt.create or
  inventory.create (Admin, Kitchen Manager or Staff); the requester may
  approve their own request (owner decision 4 Dec 2026).
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.agent.ops_tools import balances, clean_name, find_items, find_suppliers, m, q, units
from app.api.dependencies import user_has_permission
from app.core.clock import campus_today
from app.models.master_data import Item, Unit
from app.models.purchases import Purchase
from app.models.user import User
from app.services.purchase_analytics import Conversions

MAX_QUANTITY = Decimal("100000")
RECEIPT_ACTION = "RECORD_STOCK_RECEIPT"
ORDER_ACTION = "CREATE_PURCHASE_ORDER_DRAFT"


UNIT_WORDS = {"kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg", "grams": "g", "gram": "g",
              "litre": "l", "litres": "l", "liter": "l", "liters": "l", "ltr": "l", "pieces": "pcs", "piece": "pcs",
              "nos": "pcs", "no": "pcs"}


def tidy_unit(v: str | None) -> str | None:
    v = (v or "").strip().lower().rstrip(".")
    return UNIT_WORDS.get(v, v) or None


class StockRequestArgs(BaseModel):
    item_name: str | None = Field(default=None, max_length=150)
    quantity: Decimal | None = Field(default=None, gt=0, le=MAX_QUANTITY, max_digits=15, decimal_places=3)
    unit: str | None = Field(default=None, max_length=20)
    supplier_name: str | None = Field(default=None, max_length=150)
    unit_price: Decimal | None = Field(default=None, ge=0, le=Decimal("10000000"), max_digits=18, decimal_places=4)
    reference: str | None = Field(default=None, max_length=100)

    @field_validator("item_name", "supplier_name", "reference")
    @classmethod
    def tidy(cls, v):
        return clean_name(v)

    @field_validator("unit")
    @classmethod
    def clean_unit(cls, v):
        return tidy_unit(v)


def unit_by_symbol(db: Session, campus_id: int, symbol: str | None) -> Unit | None:
    if not symbol:
        return None
    return db.query(Unit).filter(Unit.campus_id == campus_id, func.lower(Unit.symbol) == symbol.lower()).first()


def recent_suppliers(db: Session, user: User, item: Item) -> list[str]:
    from app.agent.ops_tools import price_rows

    if not user_has_permission(db, user, "purchase_bill.read"):
        return []
    seen: list[str] = []
    for r in sorted(price_rows(db, user, item), key=lambda r: r["date"], reverse=True):
        if r["supplier"] and r["supplier"] not in seen:
            seen.append(r["supplier"])
    return seen[:5]


def prepare_stock_receipt(db: Session, user: User, args: StockRequestArgs) -> dict:
    """Either what is still missing (with choices) or a complete summary
    ready to be saved as a DRAFT approval request. Writes nothing."""
    out: dict = {"missing": [], "choices": {}, "problems": []}
    item = None
    if args.item_name:
        found = find_items(db, user, args.item_name)
        exact = [i for i in found if i.name.lower() == args.item_name.lower()]
        if len(exact) == 1 or len(found) == 1:
            item = (exact or found)[0]
        elif found:
            out["missing"].append("item")
            out["choices"]["item"] = [i.name for i in found[:6]]
        else:
            out["problems"].append(f"No active item called “{args.item_name}” on this campus.")
    else:
        out["missing"].append("item")
    if item is not None and (item.item_kind or "RAW") == "OUTSOURCED":
        out["problems"].append(f"{item.name} is outsourced food and is not kept in stock.")
        item = None
    if args.quantity is None:
        out["missing"].append("quantity")
    supplier = None
    if args.supplier_name:
        found = [s for s in find_suppliers(db, user, args.supplier_name) if getattr(s, "is_active", True)]
        if len(found) == 1:
            supplier = found[0]
        elif found:
            out["missing"].append("supplier")
            out["choices"]["supplier"] = [s.name for s in found[:6]]
        else:
            out["problems"].append(f"No active supplier called “{args.supplier_name}” on this campus.")
    else:
        out["missing"].append("supplier")
        if item is not None:
            out["choices"]["supplier"] = recent_suppliers(db, user, item)
    if args.unit_price is None:
        out["missing"].append("unit_price")
    if item is None or out["problems"] or out["missing"]:
        out["item"] = item.name if item else None
        return out

    standard = db.get(Unit, item.standard_unit_id)
    named = unit_by_symbol(db, user.campus_id, args.unit) if args.unit else standard
    if named is None:
        out["problems"].append(f"“{args.unit}” is not a unit of this campus.")
        return out
    factor = Conversions(db, user.campus_id).factor(named.id, standard.id)
    if factor is None:
        out["problems"].append(f"There is no recorded conversion from {named.symbol} to {standard.symbol}, the unit "
                               f"{item.name} is kept in. Give the quantity in {standard.symbol}.")
        return out
    std_qty = (args.quantity * factor).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    if std_qty <= 0 or std_qty > MAX_QUANTITY:
        out["problems"].append("The quantity is outside the allowed range.")
        return out
    std_rate = (args.unit_price / factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = (std_qty * std_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if args.reference and db.query(Purchase.id).filter(
            Purchase.campus_id == user.campus_id, Purchase.supplier_id == supplier.id,
            func.lower(Purchase.invoice_number) == args.reference.lower()).first():
        out["problems"].append(f"Invoice {args.reference} is already recorded for {supplier.name}.")
        return out
    current = balances(db, user.campus_id).get(item.id, Decimal("0"))
    out["summary"] = {
        "item_id": item.id, "item_name": item.name, "supplier_id": supplier.id, "supplier_name": supplier.name,
        "requested_quantity": q(args.quantity), "requested_unit": named.symbol, "quantity": q(std_qty),
        "unit_id": standard.id, "unit": standard.symbol, "unit_rate": m(std_rate), "total": m(total),
        "reference": args.reference, "current_stock": q(current), "expected_stock": q(current + std_qty),
        "requested_on": campus_today().isoformat(),
    }
    return out


class PurchaseRequestArgs(BaseModel):
    item_name: str | None = Field(default=None, max_length=150)
    quantity: Decimal | None = Field(default=None, gt=0, le=MAX_QUANTITY, max_digits=15, decimal_places=3)
    unit: str | None = Field(default=None, max_length=20)
    supplier_name: str | None = Field(default=None, max_length=150)

    @field_validator("item_name", "supplier_name")
    @classmethod
    def tidy(cls, v):
        return clean_name(v)

    @field_validator("unit")
    @classmethod
    def clean_unit(cls, v):
        return tidy_unit(v)


def prepare_purchase_request(db: Session, user: User, args: PurchaseRequestArgs) -> dict:
    """A draft purchase order request (supplier, item, quantity); the order
    itself is created as a DRAFT order only after approval."""
    base = prepare_stock_receipt(db, user, StockRequestArgs(item_name=args.item_name, quantity=args.quantity, unit=args.unit,
                                                            supplier_name=args.supplier_name, unit_price=Decimal("0")))
    base["missing"] = [k for k in base["missing"] if k != "unit_price"]
    if "summary" in base:
        s = base["summary"]
        base["summary"] = {"item_id": s["item_id"], "item_name": s["item_name"], "supplier_id": s["supplier_id"],
                           "supplier_name": s["supplier_name"], "requested_quantity": s["requested_quantity"],
                           "requested_unit": s["requested_unit"], "quantity": s["quantity"], "unit_id": s["unit_id"],
                           "unit": s["unit"], "current_stock": s["current_stock"], "requested_on": s["requested_on"]}
    return base


def order_payload(summary: dict) -> dict:
    """The CREATE_PURCHASE_ORDER_DRAFT payload the executor already knows."""
    return {"supplier_id": summary["supplier_id"], "supplier_name": summary["supplier_name"],
            "order_date": campus_today().isoformat(), "expected_date": None,
            "remarks": "Requested through Kitchen Copilot and approved by a person.",
            "items": [{"item_id": summary["item_id"], "quantity": summary["quantity"], "unit_id": summary["unit_id"],
                       "item_name": summary["item_name"], "unit_symbol": summary["unit"]}],
            "summary": summary}


def number_in(text: str) -> Decimal | None:
    m_ = re.search(r"(\d+(?:\.\d+)?)", text.replace(",", ""))
    return Decimal(m_.group(1)) if m_ else None
