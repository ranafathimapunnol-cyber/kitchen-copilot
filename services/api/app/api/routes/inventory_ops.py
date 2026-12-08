"""Inventory > Waste, Reports and Ledger, and supplier deletion.

Waste recorded here is raw stock that was thrown away: it is stored as a
waste record (RAW_INGREDIENT, stage STORAGE, so the existing waste reports
include it) and takes the quantity out of stock with one ADJUSTMENT movement
(direction -1, reference WASTE_ITEM, source WASTE_ITEM:<id>), in one
transaction. Its estimated cost is the item's weighted average purchase
price. The ledger is append-only: these rows are never edited or deleted,
and the older waste screens refuse to change waste posted to stock.
"""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from app.api.dependencies import user_has_permission
from app.api.routes.simple_ops import balances, money, needs, qty, tidy
from app.api.routes.master_data import record_audit
from app.core.clock import campus_timezone, campus_today, utc_iso
from app.db.session import get_db
from app.models.master_data import Category, Item, Supplier, Unit
from app.models.purchases import GoodsReceipt, Purchase, StockMovement
from app.models.stock import KitchenIssue
from app.models.user import User, UserRole
from app.models.waste import WasteItem, WasteRecord
from app.services import cost_price, stock_ledger
from app.services.alerts import evaluate_after_change
from app.services.stock_ledger import Posting

router = APIRouter(prefix="/api/inventory", tags=["Inventory"])

WASTE_REASONS = ("SPOILED", "EXPIRED", "DAMAGED", "OVERPRODUCTION", "LEFTOVER", "PLATE_WASTE", "OTHER")


# ============================================================
# WASTE
# ============================================================

class WasteIn(BaseModel):
    item_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    waste_date: date
    reason: Literal["SPOILED", "EXPIRED", "DAMAGED", "OVERPRODUCTION", "LEFTOVER", "PLATE_WASTE", "OTHER"]
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("notes")
    @classmethod
    def clean(cls, v):
        return tidy(v)


def waste_rows(db: Session, campus_id: int, ids=None, date_from=None, date_to=None, item_id=None, limit=None,
               offset=0):
    # An edited waste line has several movements (original, reversal,
    # re-post): "posted" is read as a flag so the line is listed once.
    posted = (db.query(func.min(StockMovement.id)).filter(
        StockMovement.campus_id == campus_id, StockMovement.reference_type == "WASTE_ITEM",
        StockMovement.reference_id == WasteItem.id).correlate(WasteItem).scalar_subquery())
    query = (db.query(WasteItem, WasteRecord, Item.name, Unit.symbol, User.full_name, posted)
             .join(WasteRecord, WasteRecord.id == WasteItem.waste_record_id)
             .join(Item, Item.id == WasteItem.item_id)
             .join(Unit, Unit.id == WasteItem.unit_id)
             .outerjoin(User, User.id == WasteRecord.recorded_by)
             .filter(WasteItem.campus_id == campus_id, WasteItem.waste_type == "RAW_INGREDIENT"))
    if ids is not None:
        query = query.filter(WasteItem.id.in_(list(ids) or [0]))
    if date_from:
        query = query.filter(WasteRecord.waste_date >= date_from)
    if date_to:
        query = query.filter(WasteRecord.waste_date <= date_to)
    if item_id:
        query = query.filter(WasteItem.item_id == item_id)
    total = query.count()
    query = query.order_by(WasteRecord.waste_date.desc(), WasteItem.id.desc()).offset(offset)
    if limit:
        query = query.limit(limit)
    return total, [{
        "id": w.id, "record_id": r.id, "date": r.waste_date.isoformat(), "item_id": w.item_id, "item_name": name,
        "quantity": qty(w.quantity), "unit": symbol, "reason": w.waste_reason, "notes": r.notes,
        "estimated_cost": money(w.estimated_cost or 0), "recorded_by": recorder, "created_at": utc_iso(r.created_at),
        "stock_posted": movement_id is not None,
    } for w, r, name, symbol, recorder, movement_id in query.all()]


@router.post("/waste", status_code=201)
def record_waste(payload: WasteIn, db: Session = Depends(get_db), user: User = Depends(needs("waste_tracking.create"))):
    today = campus_today()
    if payload.waste_date > today:
        raise HTTPException(status_code=422, detail="The waste date cannot be in the future.")
    item = db.query(Item).filter(Item.id == payload.item_id, Item.campus_id == user.campus_id).first()
    if not item or item.is_active is False:
        raise HTTPException(status_code=404, detail="Item not found")
    available = balances(db, user.campus_id, [item.id]).get(item.id, Decimal(0))
    if payload.quantity > available:
        raise HTTPException(status_code=422, detail=f"More than the available stock: {qty(payload.quantity)} "
                                                    f"(available {qty(available)}).")
    unit_cost = cost_price.unit_costs(db, user.campus_id, payload.waste_date).get(item.id, Decimal(0))
    now = datetime.now(timezone.utc)
    try:
        record = WasteRecord(campus_id=user.campus_id, waste_date=payload.waste_date, recorded_by=user.id,
                             notes=payload.notes)
        db.add(record)
        db.flush()
        line = WasteItem(campus_id=user.campus_id, waste_record_id=record.id, item_id=item.id,
                         unit_id=item.standard_unit_id, food_name=item.name, waste_type="RAW_INGREDIENT",
                         quantity=payload.quantity, waste_stage="STORAGE", waste_reason=payload.reason,
                         estimated_cost=(payload.quantity * unit_cost).quantize(Decimal("0.01")))
        db.add(line)
        db.flush()
        stock_ledger.post(db, user, [Posting(
            item_id=item.id, movement_type="ADJUSTMENT", direction=-1, quantity=payload.quantity,
            unit_id=item.standard_unit_id, effective_at=stock_ledger.document_effective_at(payload.waste_date, now),
            source_key=f"WASTE_ITEM:{line.id}", reference_type="WASTE_ITEM", reference_id=line.id,
            remarks=f"Waste: {payload.reason.replace('_', ' ').lower()}")])
        record_audit(db, user, "CREATE", "WASTE_RECORD", record.id,
                     {"item_id": item.id, "quantity": str(payload.quantity), "reason": payload.reason,
                      "waste_date": payload.waste_date.isoformat(), "stock_posted": True})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="The waste could not be saved. Reload and try again.") from None
    except HTTPException:
        db.rollback()
        raise
    evaluate_after_change(db, user.campus_id, "waste")
    return waste_rows(db, user.campus_id, ids=[line.id])[1][0]


class WasteRemove(BaseModel):
    reason: str = Field(min_length=3, max_length=300)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, v):
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("Give a short reason.")
        return v


def lock_waste_line(db: Session, user: User, line_id: int) -> tuple[WasteItem, WasteRecord]:
    line = (db.query(WasteItem).filter(WasteItem.id == line_id, WasteItem.campus_id == user.campus_id,
                                       WasteItem.waste_type == "RAW_INGREDIENT").with_for_update().first())
    if not line:
        raise HTTPException(status_code=404, detail="Waste entry not found")
    record = db.query(WasteRecord).filter(WasteRecord.id == line.waste_record_id,
                                          WasteRecord.campus_id == user.campus_id).with_for_update().first()
    others = db.query(func.count(WasteItem.id)).filter(WasteItem.waste_record_id == record.id,
                                                       WasteItem.id != line.id).scalar()
    if others:
        raise HTTPException(status_code=409, detail="This entry is part of a waste record with several items; change "
                                                    "it on the Waste Tracking page.")
    return line, record


def undo_waste_stock(db: Session, user: User, line: WasteItem, reason: str, now: datetime) -> tuple[bool, int]:
    """Returns the line's stock through REVERSAL movements (the ledger is
    never altered). Gives (was it posted, how many movements it had)."""
    from app.api.routes.kitchen import document_movements, reverse_postings

    movements = document_movements(db, user.campus_id, "WASTE_ITEM", line.id)
    if not movements:
        return False, 0
    stock_ledger.post(db, user, reverse_postings(db, user.campus_id, "WASTE_ITEM", line.id, "ADJUSTMENT", reason, now))
    return True, len(movements)


def waste_snapshot(line: WasteItem, record: WasteRecord) -> dict:
    return {"item_id": line.item_id, "quantity": str(line.quantity), "reason": line.waste_reason,
            "waste_date": record.waste_date.isoformat(), "notes": record.notes,
            "estimated_cost": str(line.estimated_cost or 0)}


@router.put("/waste/{line_id}")
def edit_waste(line_id: int, payload: WasteIn, db: Session = Depends(get_db),
               user: User = Depends(needs("waste_tracking.update"))):
    """Edit (owner request 7 Dec 2026). Stock taken out for the old entry is
    returned by reversal and the corrected quantity is taken out again, in
    one transaction; ledger rows are never changed."""
    if payload.waste_date > campus_today():
        raise HTTPException(status_code=422, detail="The waste date cannot be in the future.")
    item = db.query(Item).filter(Item.id == payload.item_id, Item.campus_id == user.campus_id).first()
    if not item or item.is_active is False:
        raise HTTPException(status_code=404, detail="Item not found")
    now = datetime.now(timezone.utc)
    try:
        line, record = lock_waste_line(db, user, line_id)
        before = waste_snapshot(line, record)
        was_posted, count = undo_waste_stock(db, user, line, "Waste entry edited", now)
        db.flush()
        if was_posted:
            available = balances(db, user.campus_id, [item.id]).get(item.id, Decimal(0))
            if payload.quantity > available:
                raise HTTPException(status_code=422, detail=f"More than the available stock: {qty(payload.quantity)} "
                                                            f"(available {qty(available)}).")
        unit_cost = cost_price.unit_costs(db, user.campus_id, payload.waste_date).get(item.id, Decimal(0))
        record.waste_date, record.notes, record.updated_at = payload.waste_date, payload.notes, now
        line.item_id, line.unit_id, line.food_name = item.id, item.standard_unit_id, item.name
        line.quantity, line.waste_reason = payload.quantity, payload.reason
        line.estimated_cost = (payload.quantity * unit_cost).quantize(Decimal("0.01"))
        db.flush()
        if was_posted:
            stock_ledger.post(db, user, [Posting(
                item_id=item.id, movement_type="ADJUSTMENT", direction=-1, quantity=payload.quantity,
                unit_id=item.standard_unit_id, effective_at=stock_ledger.document_effective_at(payload.waste_date, now),
                source_key=f"WASTE_ITEM:{line.id}:E{count}", reference_type="WASTE_ITEM", reference_id=line.id,
                remarks=f"Waste (edited): {payload.reason.replace('_', ' ').lower()}")])
        record_audit(db, user, "UPDATE", "WASTE_RECORD", record.id,
                     {"waste_item_id": line.id, "before": before, "after": waste_snapshot(line, record),
                      "stock_reposted": was_posted})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="The change could not be saved. Reload and try again.") from None
    except HTTPException:
        db.rollback()
        raise
    evaluate_after_change(db, user.campus_id, "waste")
    return waste_rows(db, user.campus_id, ids=[line_id])[1][0]


@router.post("/waste/{line_id}/remove")
def remove_waste(line_id: int, payload: WasteRemove, db: Session = Depends(get_db),
                 user: User = Depends(needs("waste_tracking.read"))):
    """Delete (owner request 7 Dec 2026), ADMIN and KITCHEN_MANAGER only.
    The stock comes back by reversal and the entry is removed, as the Waste
    Tracking page already removes entries; the audit log keeps a full copy
    and the ledger keeps the original and reversal movements."""
    if user.role not in (UserRole.ADMIN, UserRole.KITCHEN_MANAGER):
        raise HTTPException(status_code=403, detail="Only an Admin or Kitchen Manager can delete a waste entry.")
    now = datetime.now(timezone.utc)
    try:
        line, record = lock_waste_line(db, user, line_id)
        snapshot = waste_snapshot(line, record)
        was_posted, _count = undo_waste_stock(db, user, line, f"Waste entry deleted: {payload.reason}", now)
        record_audit(db, user, "DELETE", "WASTE_RECORD", record.id,
                     {"waste_item_id": line.id, "reason": payload.reason, "removed": snapshot,
                      "stock_reversed": was_posted})
        db.delete(line)
        db.flush()
        db.delete(record)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This entry could not be deleted. Reload and try again.") from None
    except HTTPException:
        db.rollback()
        raise
    evaluate_after_change(db, user.campus_id, "waste")
    return {"id": line_id, "removed": True, "stock_reversed": was_posted}


@router.get("/waste")
def list_waste(date_from: date | None = None, date_to: date | None = None, item_id: int | None = Query(default=None, gt=0),
               page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
               db: Session = Depends(get_db), user: User = Depends(needs("waste_tracking.read"))):
    total, rows = waste_rows(db, user.campus_id, date_from=date_from, date_to=date_to, item_id=item_id,
                             limit=page_size, offset=(page - 1) * page_size)
    manager = user.role in (UserRole.ADMIN, UserRole.KITCHEN_MANAGER)
    return {"items": rows, "total": total, "page": page, "page_size": page_size, "reasons": list(WASTE_REASONS),
            "can_edit": manager or user_has_permission(db, user, "waste_tracking.update"), "can_delete": manager}


# ============================================================
# LEDGER
# ============================================================

LEDGER_TYPES = {
    "PURCHASE": lambda: StockMovement.movement_type == "RECEIPT",
    "CONSUMPTION": lambda: StockMovement.movement_type == "ISSUE",
    "WASTE": lambda: StockMovement.reference_type == "WASTE_ITEM",
    "ADJUSTMENT": lambda: (StockMovement.movement_type == "ADJUSTMENT") & (StockMovement.reference_type != "WASTE_ITEM"),
    "OPENING": lambda: StockMovement.movement_type == "OPENING",
    "RETURN": lambda: StockMovement.movement_type.in_(("UNUSED_RETURN", "SUPPLIER_RETURN")),
    "REVERSAL": lambda: StockMovement.movement_type == "REVERSAL",
}
TYPE_LABELS = {"RECEIPT": "Purchase", "ISSUE": "Consumption", "OPENING": "Opening stock", "ADJUSTMENT": "Adjustment",
               "UNUSED_RETURN": "Return to store", "SUPPLIER_RETURN": "Return to supplier", "REVERSAL": "Reversal"}


def campus_day_bounds(day: date, end: bool = False) -> datetime:
    moment = datetime.combine(day + timedelta(days=1) if end else day, time.min, tzinfo=campus_timezone())
    return moment.astimezone(timezone.utc)


@router.get("/ledger")
def ledger(q: str | None = Query(default=None, max_length=100), item_id: int | None = Query(default=None, gt=0),
           movement: Literal["PURCHASE", "CONSUMPTION", "WASTE", "ADJUSTMENT", "OPENING", "RETURN", "REVERSAL"] | None = None,
           date_from: date | None = None, date_to: date | None = None,
           page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
           db: Session = Depends(get_db), user: User = Depends(needs("inventory.read"))):
    campus = user.campus_id
    query = (db.query(StockMovement, Item.name, Item.emoji, Unit.symbol, User.full_name)
             .join(Item, (Item.id == StockMovement.item_id) & (Item.campus_id == campus))
             .join(Unit, Unit.id == StockMovement.unit_id)
             .outerjoin(User, User.id == StockMovement.created_by)
             .filter(StockMovement.campus_id == campus))
    if item_id:
        query = query.filter(StockMovement.item_id == item_id)
    if movement:
        query = query.filter(LEDGER_TYPES[movement]())
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter(or_(func.lower(Item.name).like(like), func.lower(func.coalesce(StockMovement.remarks, "")).like(like)))
    if date_from:
        query = query.filter(StockMovement.effective_at >= campus_day_bounds(date_from))
    if date_to:
        query = query.filter(StockMovement.effective_at < campus_day_bounds(date_to, end=True))
    total = query.count()
    rows = (query.order_by(StockMovement.effective_at.desc(), StockMovement.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    refs = ledger_references(db, campus, [m for m, *_ in rows])
    zone = campus_timezone()
    return {"total": total, "page": page, "page_size": page_size, "types": list(LEDGER_TYPES), "items": [{
        "id": m.id, "date": stock_ledger.as_utc(m.effective_at).astimezone(zone).date().isoformat(),
        "effective_at": utc_iso(m.effective_at), "item_id": m.item_id, "item_name": name, "emoji": emoji,
        "type": "Waste" if m.reference_type == "WASTE_ITEM" else TYPE_LABELS.get(m.movement_type, m.movement_type.title()),
        "direction": m.direction, "quantity": qty(m.quantity), "unit": symbol,
        "reference": refs.get((m.reference_type, m.reference_id)) or m.remarks or m.reference_type.replace("_", " ").title(),
        "user": who,
    } for m, name, emoji, symbol, who in rows]}


def ledger_references(db: Session, campus: int, movements) -> dict:
    out = {}
    ids = lambda kind: {m.reference_id for m in movements if m.reference_type == kind}  # noqa: E731
    for rid, invoice, supplier in (db.query(GoodsReceipt.id, Purchase.invoice_number, Supplier.name)
                                   .join(Purchase, Purchase.id == GoodsReceipt.purchase_id)
                                   .outerjoin(Supplier, Supplier.id == Purchase.supplier_id)
                                   .filter(GoodsReceipt.campus_id == campus, GoodsReceipt.id.in_(ids("GOODS_RECEIPT") or {0}))):
        out[("GOODS_RECEIPT", rid)] = f"Invoice {invoice}" + (f" · {supplier}" if supplier else "")
    for iid, number, ref in (db.query(KitchenIssue.id, KitchenIssue.issue_number, KitchenIssue.reference)
                             .filter(KitchenIssue.campus_id == campus, KitchenIssue.id.in_(ids("KITCHEN_ISSUE") or {0}))):
        out[("KITCHEN_ISSUE", iid)] = number + (f" · {ref}" if ref else "")
    for wid, reason in (db.query(WasteItem.id, WasteItem.waste_reason)
                        .filter(WasteItem.campus_id == campus, WasteItem.id.in_(ids("WASTE_ITEM") or {0}))):
        out[("WASTE_ITEM", wid)] = f"Waste · {reason.replace('_', ' ').lower()}"
    for key, (number, _issue, _count) in stock_ledger.movement_documents(db, campus, movements).items():
        out.setdefault(key, number)
    return out


# ============================================================
# INVENTORY REPORT
# ============================================================

@router.get("/report")
def inventory_report(period: Literal["this_month", "last_month", "last_7_days", "last_3_months", "custom"] = "this_month",
                     date_from: date | None = None, date_to: date | None = None,
                     db: Session = Depends(get_db), user: User = Depends(needs("inventory.read"))):
    from app.api.routes.insights import resolve

    start, end, today = resolve(period, date_from, date_to)
    campus = user.campus_id
    show_money = user_has_permission(db, user, "purchase_bill.read")
    stock = balances(db, campus)
    units = dict(db.query(Unit.id, Unit.symbol).filter(Unit.campus_id == campus))
    categories = dict(db.query(Category.id, Category.name).filter(Category.campus_id == campus))
    moved = {i for (i,) in db.query(StockMovement.item_id).filter(StockMovement.campus_id == campus).distinct()}
    costs = cost_price.unit_costs(db, campus, today) if show_money else {}
    items = (db.query(Item).options(undefer(Item.emoji), undefer(Item.photo_key))
             .filter(Item.campus_id == campus, Item.is_active.is_(True),
                     func.coalesce(Item.item_kind, "RAW") != "OUTSOURCED").order_by(func.lower(Item.name)).all())
    rows, low, out = [], [], []
    value_total = Decimal(0)
    for item in items:
        balance = stock.get(item.id, Decimal(0))
        minimum = Decimal(str(item.minimum_stock or 0))
        value = balance * costs[item.id] if show_money and item.id in costs and balance > 0 else None
        if value is not None:
            value_total += value
        row = {"item_id": item.id, "item_name": item.name, "emoji": item.emoji, "category": categories.get(item.category_id),
               "unit": units.get(item.standard_unit_id), "stock": qty(balance), "minimum": qty(minimum),
               "value": money(value) if value is not None else None}
        if balance > 0:
            rows.append(row)
        if balance <= 0 and item.id in moved:
            out.append(row)
        elif minimum > 0 and 0 < balance < minimum:
            low.append(row)
    purchases = db.query(func.count(Purchase.id), func.coalesce(func.sum(Purchase.grand_total), 0)).filter(
        Purchase.campus_id == campus, Purchase.purchase_date >= start, Purchase.purchase_date <= end).one()
    consumption = cost_price.consumption_lines(db, campus, start, end)
    waste = cost_price.waste_entries(db, campus, start, end)
    period_costs = cost_price.unit_costs(db, campus, end) if show_money else {}
    used_value = sum((l["quantity"] * period_costs[l["item_id"]] for l in consumption if l["item_id"] in period_costs),
                     Decimal(0))
    return {
        "period": {"date_from": start.isoformat(), "date_to": end.isoformat()},
        "summary": {"items_tracked": len(items), "in_stock": len(rows), "low_stock": len(low), "out_of_stock": len(out),
                    "stock_value": money(value_total) if show_money else None},
        "activity": {
            "purchases": {"count": int(purchases[0]), "total": money(purchases[1]) if show_money else None},
            "consumption": {"entries": len({l["issue"].id for l in consumption}), "lines": len(consumption),
                            "cost": money(used_value) if show_money else None},
            "waste": {"entries": len(waste), "cost": money(sum((w["cost"] for w in waste), Decimal(0))) if show_money else None},
        },
        "current_stock": rows, "low_stock": low, "out_of_stock": out, "show_money": show_money,
    }


# ============================================================
# SUPPLIER DELETE
# ============================================================

@router.delete("/suppliers/{supplier_id}")
def delete_supplier(supplier_id: int, db: Session = Depends(get_db), user: User = Depends(needs("inventory.update"))):
    """Deletes a supplier with no records. A supplier named on a purchase,
    order or payment is kept (deactivate it instead)."""
    supplier = db.query(Supplier).filter(Supplier.id == supplier_id, Supplier.campus_id == user.campus_id).first()
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found")
    name = supplier.name
    try:
        with db.begin_nested():
            db.delete(supplier)
            db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"{name} has purchases or other records, so it cannot be deleted. "
                                                    "Set it to Inactive instead.") from None
    record_audit(db, user, "DELETE", "SUPPLIER", supplier_id, {"name": name})
    db.commit()
    return {"deleted": supplier_id}
