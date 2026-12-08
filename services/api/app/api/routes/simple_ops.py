"""Simplified operations (navigation redesign, migration c3e8a5f1b7d9).

One-screen workflows built on the existing records and rules:

- Items: name, category, unit chosen directly (a standard unit such as kg,
  L or Nos is created for the campus the first time it is used), emoji or
  photo. Items are the existing `items` rows.
- Suppliers: the existing `suppliers` rows plus contact person, city, state.
- Record Purchase: one form creates the supplier bill AND an accepted goods
  receipt in one transaction, so stock rises through the same append-only
  ledger as before (RECEIPT movements). New items can be added inline.
- Consumption (single or bulk): a kitchen issue recorded and confirmed in one
  step with a consumption type (Breakfast, Lunch, Dinner) and a reference;
  the ledger refuses any quantity above available stock.
- Menus: dated menus (meal type, date, items, description).

Every action checks the same permission codes as the detailed screens, is
campus-scoped through the signed-in user, and is audited. All routes need
migration c3e8a5f1b7d9; before it they answer 503.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, inspect, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from app.api.dependencies import get_current_user, user_has_permission
from app.api.routes.master_data import record_audit
from app.api.routes.stock import balances_subquery
from app.core.clock import campus_today, utc_iso
from app.db.session import get_db
from app.models.daily_menus import MEAL_TYPES, DailyMenu
from app.models.master_data import Category, Item, Supplier, Unit
from app.models.purchases import GoodsReceipt, GoodsReceiptItem, Purchase, PurchaseItem
from app.models.stock import KitchenIssue, KitchenIssueItem
from app.models.user import User, UserRole
from app.services import campus_media, stock_ledger
from app.services.attachment_storage import AttachmentStorage, get_attachment_storage
from app.services.alerts import evaluate_after_change
from app.services.stock_ledger import Posting

router = APIRouter(prefix="/api/simple", tags=["Simplified operations"])

NOT_MIGRATED = ("These screens need database migration c3e8a5f1b7d9, which is awaiting authorization.")
_ready = False


def ops_ready(db: Session) -> bool:
    global _ready
    if not _ready:
        _ready = any(c["name"] == "emoji" for c in inspect(db.get_bind()).get_columns("items"))
    return _ready


def require_ready(db: Session = Depends(get_db)) -> None:
    if not ops_ready(db):
        raise HTTPException(status_code=503, detail=NOT_MIGRATED)


def needs(*codes: str, any_of: tuple[str, ...] = ()):
    """All `codes`, plus at least one of `any_of` when given."""

    def checker(_r: None = Depends(require_ready), user: User = Depends(get_current_user),
                db: Session = Depends(get_db)) -> User:
        missing = [c for c in codes if not user_has_permission(db, user, c)]
        if missing or (any_of and not any(user_has_permission(db, user, c) for c in any_of)):
            raise HTTPException(status_code=403, detail="You do not have permission to perform this action.")
        return user

    return checker


def tidy(value: str | None, limit: int | None = None) -> str | None:
    value = " ".join(value.split()) if value else None
    if value and limit:
        value = value[:limit]
    return value or None


def qty(value) -> str:
    text = f"{Decimal(str(value)):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def money(value) -> str:
    return f"{Decimal(str(value)).quantize(Decimal('0.01'))}"


def photo_version(key: str | None) -> str | None:
    return key.rsplit("-", 1)[-1].split(".")[0][:12] if key else None


def balances(db: Session, campus_id: int, item_ids=None) -> dict[int, Decimal]:
    sub = balances_subquery(db, campus_id)
    query = db.query(sub.c.item_id, sub.c.balance)
    if item_ids is not None:
        query = query.filter(sub.c.item_id.in_(list(item_ids) or [0]))
    return {i: Decimal(str(b or 0)) for i, b in query}


# ============================================================
# UNITS (chosen directly on the item form)
# ============================================================

# key -> (name, symbol, dimension). Created for the campus on first use.
UNIT_PRESETS = {
    "kg": ("Kilogram", "kg", "weight"), "g": ("Gram", "g", "weight"),
    "l": ("Litre", "L", "volume"), "ml": ("Millilitre", "ml", "volume"),
    "nos": ("Numbers", "Nos", "count"), "pack": ("Pack", "Pack", "count"),
    "packet": ("Packet", "Packet", "count"), "box": ("Box", "Box", "count"),
    "dozen": ("Dozen", "Dozen", "count"), "bottle": ("Bottle", "Bottle", "count"),
    "tin": ("Tin", "Tin", "count"), "bag": ("Bag", "Bag", "count"),
}


# Pick-lists: whoever records a purchase or consumption may list what they
# pick from, as the detailed screens' option endpoints allow.
PICK_ITEMS = ("inventory.read", "consumption.create", "purchase_bill.create")


@router.get("/units")
def unit_choices(db: Session = Depends(get_db),
                 user: User = Depends(needs(any_of=("inventory.read", "purchase_bill.create")))):
    existing = db.query(Unit).filter(Unit.campus_id == user.campus_id, Unit.is_active.is_(True)).all()
    by_symbol = {u.symbol.lower(): u for u in existing}
    presets = [{"key": key, "name": name, "symbol": symbol, "unit_id": by_symbol[symbol.lower()].id
                if symbol.lower() in by_symbol else None} for key, (name, symbol, _d) in UNIT_PRESETS.items()]
    preset_symbols = {s.lower() for _n, s, _d in UNIT_PRESETS.values()}
    others = [{"key": f"unit:{u.id}", "name": u.name, "symbol": u.symbol, "unit_id": u.id}
              for u in existing if u.symbol.lower() not in preset_symbols]
    return {"items": presets + others}


def resolve_unit(db: Session, user: User, choice: str) -> Unit:
    """`kg`, `l`, `nos`… (a preset, created on first use) or `unit:<id>`."""
    if choice.startswith("unit:"):
        try:
            unit_id = int(choice.split(":", 1)[1])
        except ValueError:
            raise HTTPException(status_code=422, detail="Choose a unit.") from None
        unit = db.query(Unit).filter(Unit.id == unit_id, Unit.campus_id == user.campus_id,
                                     Unit.is_active.is_(True)).first()
        if not unit:
            raise HTTPException(status_code=422, detail="Choose a unit.")
        return unit
    if choice not in UNIT_PRESETS:
        raise HTTPException(status_code=422, detail="Choose a unit.")
    name, symbol, dimension = UNIT_PRESETS[choice]
    unit = (db.query(Unit).filter(Unit.campus_id == user.campus_id,
                                  or_(func.lower(Unit.symbol) == symbol.lower(), func.lower(Unit.name) == name.lower()))
            .order_by(Unit.is_active.desc()).first())
    if unit:
        if not unit.is_active:
            raise HTTPException(status_code=409, detail=f"The unit {unit.name} is inactive; an Admin can reactivate it.")
        return unit
    unit = Unit(campus_id=user.campus_id, name=name, symbol=symbol, dimension=dimension, is_active=True)
    db.add(unit)
    db.flush()
    record_audit(db, user, "CREATE", "UNIT", unit.id, {"name": name, "symbol": symbol, "dimension": dimension,
                                                       "created_by": "item form"})
    return unit


# ============================================================
# ITEMS
# ============================================================

# ============================================================
# CATEGORIES (Items > Manage Categories)
# ============================================================

class CategoryFields(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def clean_name(cls, v):
        v = tidy(v) or ""
        if len(v) < 2:
            raise ValueError("Enter a category name of at least 2 characters.")
        return v

    @field_validator("description")
    @classmethod
    def clean_description(cls, v):
        return tidy(v)


def category_out(c: Category, counts: dict, emojis: dict) -> dict:
    return {"id": c.id, "name": c.name, "description": c.description, "is_active": c.is_active is not False,
            "item_count": counts.get(c.id, 0), "item_emoji": emojis.get(c.id)}


def category_stats(db: Session, campus_id: int) -> tuple[dict, dict]:
    counts = dict(db.query(Item.category_id, func.count(Item.id)).filter(Item.campus_id == campus_id)
                  .group_by(Item.category_id))
    emojis: dict = {}
    for category_id, emoji, n in (db.query(Item.category_id, Item.emoji, func.count(Item.id))
                                  .filter(Item.campus_id == campus_id, Item.emoji.isnot(None))
                                  .group_by(Item.category_id, Item.emoji).order_by(func.count(Item.id).desc())):
        emojis.setdefault(category_id, emoji)
    return counts, emojis


def check_category_name(db: Session, user: User, name: str, own_id: int | None = None) -> None:
    query = db.query(Category.id).filter(Category.campus_id == user.campus_id, func.lower(Category.name) == name.lower())
    if own_id:
        query = query.filter(Category.id != own_id)
    if query.first():
        raise HTTPException(status_code=409, detail=f"A category named {name} already exists.")


@router.get("/categories")
def list_categories(db: Session = Depends(get_db), user: User = Depends(needs(any_of=PICK_ITEMS))):
    counts, emojis = category_stats(db, user.campus_id)
    rows = db.query(Category).filter(Category.campus_id == user.campus_id).order_by(
        Category.is_active.desc(), func.lower(Category.name)).all()
    return {"items": [category_out(c, counts, emojis) for c in rows]}


@router.post("/categories", status_code=201)
def create_category(payload: CategoryFields, db: Session = Depends(get_db), user: User = Depends(needs("inventory.create"))):
    check_category_name(db, user, payload.name)
    category = Category(campus_id=user.campus_id, **payload.model_dump())
    db.add(category)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"A category named {payload.name} already exists.") from None
    record_audit(db, user, "CREATE", "CATEGORY", category.id, payload.model_dump())
    db.commit()
    return category_out(category, {}, {})


@router.put("/categories/{category_id}")
def update_category(category_id: int, payload: CategoryFields, db: Session = Depends(get_db),
                    user: User = Depends(needs("inventory.update"))):
    """Renames, describes, activates or deactivates. Categories are never
    deleted here: items keep their category, and an inactive category is
    no longer offered for new items."""
    category = db.query(Category).filter(Category.id == category_id, Category.campus_id == user.campus_id).with_for_update().first()
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
    check_category_name(db, user, payload.name, own_id=category.id)
    before = {"name": category.name, "description": category.description, "is_active": category.is_active}
    category.name, category.description, category.is_active = payload.name, payload.description, payload.is_active
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"A category named {payload.name} already exists.") from None
    record_audit(db, user, "UPDATE", "CATEGORY", category.id, {"before": before, "after": payload.model_dump()})
    db.commit()
    counts, emojis = category_stats(db, user.campus_id)
    return category_out(category, counts, emojis)


class ItemFields(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    category_id: int = Field(gt=0)
    unit: str = Field(min_length=1, max_length=20)
    emoji: str | None = Field(default=None, max_length=16)
    minimum_stock: Decimal = Field(default=Decimal("0"), ge=0, max_digits=18, decimal_places=3)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool = True

    @field_validator("name", "description")
    @classmethod
    def clean(cls, v):
        return tidy(v)

    @field_validator("emoji")
    @classmethod
    def clean_emoji(cls, v):
        v = (v or "").strip()
        if v and (len(v) > 8 or any(ch.isalnum() and ch.isascii() for ch in v)):
            raise ValueError("Use an emoji, not text.")
        return v or None


def item_out(item: Item, categories: dict, units: dict, balance: Decimal | None) -> dict:
    unit = units.get(item.standard_unit_id)
    return {"id": item.id, "name": item.name, "category_id": item.category_id,
            "category_name": categories.get(item.category_id), "unit_id": item.standard_unit_id,
            "unit_symbol": unit.symbol if unit else None, "unit_name": unit.name if unit else None,
            "emoji": item.emoji, "photo": photo_version(item.photo_key), "minimum_stock": qty(item.minimum_stock or 0),
            "description": item.description, "is_active": item.is_active is not False, "item_kind": item.item_kind,
            "stock": qty(balance) if balance is not None else "0"}


def lookups(db: Session, campus_id: int) -> tuple[dict, dict]:
    categories = dict(db.query(Category.id, Category.name).filter(Category.campus_id == campus_id))
    units = {u.id: u for u in db.query(Unit).filter(Unit.campus_id == campus_id)}
    return categories, units


def item_query(db: Session, campus_id: int):
    return db.query(Item).options(undefer(Item.emoji), undefer(Item.photo_key)).filter(Item.campus_id == campus_id)


@router.get("/items")
def list_items(q: str | None = Query(default=None, max_length=100), category_id: int | None = Query(default=None, gt=0),
               status: Literal["active", "inactive", "all"] = "active", in_stock: bool = False,
               db: Session = Depends(get_db), user: User = Depends(needs(any_of=PICK_ITEMS))):
    query = item_query(db, user.campus_id)
    if status != "all":
        query = query.filter(Item.is_active.is_(status == "active"))
    if category_id:
        query = query.filter(Item.category_id == category_id)
    if q:
        query = query.filter(func.lower(Item.name).like(f"%{q.strip().lower()}%"))
    items = query.order_by(func.lower(Item.name)).limit(1000).all()
    stock = balances(db, user.campus_id, [i.id for i in items])
    categories, units = lookups(db, user.campus_id)
    rows = [item_out(i, categories, units, stock.get(i.id, Decimal(0))) for i in items]
    if in_stock:
        rows = [r for r in rows if Decimal(r["stock"]) > 0]
    return {"items": rows}


def check_item_fields(db: Session, user: User, payload: ItemFields, own_id: int | None = None):
    category = db.query(Category).filter(Category.id == payload.category_id, Category.campus_id == user.campus_id).first()
    keeps_own = own_id is not None and category is not None and db.query(Item.id).filter(
        Item.id == own_id, Item.category_id == category.id).first() is not None
    if not category or (category.is_active is False and not keeps_own):
        raise HTTPException(status_code=422, detail="Choose an active category.")
    clash = db.query(Item.id).filter(Item.campus_id == user.campus_id, func.lower(Item.name) == payload.name.lower())
    if own_id:
        clash = clash.filter(Item.id != own_id)
    if clash.first():
        raise HTTPException(status_code=409, detail="Another item already has this name.")


@router.post("/items", status_code=201)
def create_item(payload: ItemFields, db: Session = Depends(get_db), user: User = Depends(needs("inventory.create"))):
    check_item_fields(db, user, payload)
    unit = resolve_unit(db, user, payload.unit)
    item = Item(campus_id=user.campus_id, name=payload.name, category_id=payload.category_id, standard_unit_id=unit.id,
                minimum_stock=payload.minimum_stock, description=payload.description, is_active=payload.is_active,
                emoji=payload.emoji)
    db.add(item)
    db.flush()
    record_audit(db, user, "CREATE", "ITEM", item.id, {"name": item.name, "unit": unit.symbol, "emoji": item.emoji})
    db.commit()
    categories, units = lookups(db, user.campus_id)
    return item_out(item_query(db, user.campus_id).filter(Item.id == item.id).one(), categories, units, Decimal(0))


def item_in_use(db: Session, campus_id: int, item_id: int) -> bool:
    from app.models.purchases import StockMovement

    return bool(db.query(StockMovement.id).filter(StockMovement.campus_id == campus_id, StockMovement.item_id == item_id).first()
                or db.query(PurchaseItem.id).filter(PurchaseItem.campus_id == campus_id, PurchaseItem.item_id == item_id).first())


@router.put("/items/{item_id}")
def update_item(item_id: int, payload: ItemFields, db: Session = Depends(get_db),
                user: User = Depends(needs("inventory.update"))):
    item = item_query(db, user.campus_id).filter(Item.id == item_id).with_for_update().first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    check_item_fields(db, user, payload, item.id)
    unit = resolve_unit(db, user, payload.unit)
    if unit.id != item.standard_unit_id and item_in_use(db, user.campus_id, item.id):
        raise HTTPException(status_code=409, detail="The unit cannot change once the item has stock or purchases.")
    before = {"name": item.name, "category_id": item.category_id, "unit_id": item.standard_unit_id, "emoji": item.emoji,
              "minimum_stock": str(item.minimum_stock), "is_active": item.is_active}
    item.name, item.category_id, item.standard_unit_id = payload.name, payload.category_id, unit.id
    item.emoji, item.minimum_stock = payload.emoji, payload.minimum_stock
    item.description, item.is_active = payload.description, payload.is_active
    after = {"name": item.name, "category_id": item.category_id, "unit_id": item.standard_unit_id, "emoji": item.emoji,
             "minimum_stock": str(item.minimum_stock), "is_active": item.is_active}
    changes = {k: {"from": before[k], "to": after[k]} for k in before if before[k] != after[k]}
    if changes:
        record_audit(db, user, "UPDATE", "ITEM", item.id, {"changes": changes})
    db.commit()
    categories, units = lookups(db, user.campus_id)
    return item_out(item_query(db, user.campus_id).filter(Item.id == item.id).one(), categories, units,
                    balances(db, user.campus_id, [item.id]).get(item.id, Decimal(0)))


@router.put("/items/{item_id}/photo")
def upload_item_photo(item_id: int, file: UploadFile = File(...), db: Session = Depends(get_db),
                      user: User = Depends(needs("inventory.update")),
                      storage: AttachmentStorage = Depends(get_attachment_storage)):
    item = item_query(db, user.campus_id).filter(Item.id == item_id).with_for_update().first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    try:
        clean = campus_media.process(campus_media.ITEM_PHOTO, file.file.read(campus_media.MAX_UPLOAD_BYTES + 1))
    except campus_media.MediaRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    key = campus_media.new_item_key(user.campus_id)
    storage.save(key, clean)
    previous = item.photo_key
    try:
        item.photo_key = key
        record_audit(db, user, "UPDATE", "ITEM", item.id, {"photo": "set" if not previous else "replaced"})
        db.commit()
    except Exception:
        db.rollback()
        storage.delete(key)
        raise
    if previous:
        try:
            storage.delete(previous)
        except (OSError, ValueError):
            pass
    return {"photo": photo_version(key)}


@router.delete("/items/{item_id}/photo")
def remove_item_photo(item_id: int, db: Session = Depends(get_db), user: User = Depends(needs("inventory.update")),
                      storage: AttachmentStorage = Depends(get_attachment_storage)):
    item = item_query(db, user.campus_id).filter(Item.id == item_id).with_for_update().first()
    if not item or not item.photo_key:
        raise HTTPException(status_code=404, detail="No photo")
    previous, item.photo_key = item.photo_key, None
    record_audit(db, user, "UPDATE", "ITEM", item.id, {"photo": "removed"})
    db.commit()
    try:
        storage.delete(previous)
    except (OSError, ValueError):
        pass
    return {"photo": None}


@router.get("/items/{item_id}/photo")
def item_photo(item_id: int, db: Session = Depends(get_db), user: User = Depends(needs("inventory.read")),
               storage: AttachmentStorage = Depends(get_attachment_storage)):
    key = db.query(Item.photo_key).filter(Item.id == item_id, Item.campus_id == user.campus_id).scalar()
    if not key:
        raise HTTPException(status_code=404, detail="No photo")
    try:
        data = storage.read(key)
    except (FileNotFoundError, ValueError):
        raise HTTPException(status_code=404, detail="No photo") from None
    return Response(content=data, media_type="image/png", headers={
        "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'"})


# ============================================================
# SUPPLIERS
# ============================================================

class SupplierFields(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    contact_person: str | None = Field(default=None, max_length=150)
    phone: str | None = Field(default=None, max_length=30, pattern=r"^[0-9+()\- ]{6,30}$")
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    is_active: bool = True

    @field_validator("name", "contact_person", "address", "city", "state")
    @classmethod
    def clean(cls, v):
        return tidy(v)

    @field_validator("phone", mode="before")
    @classmethod
    def blank_phone(cls, v):
        return None if v in ("", None) else v


def supplier_query(db: Session, campus_id: int):
    return (db.query(Supplier).options(undefer(Supplier.contact_person), undefer(Supplier.city), undefer(Supplier.state))
            .filter(Supplier.campus_id == campus_id))


def supplier_out(s: Supplier, purchases: dict | None = None) -> dict:
    stats = (purchases or {}).get(s.id, (0, Decimal(0), None))
    return {"id": s.id, "name": s.name, "contact_person": s.contact_person, "phone": s.phone, "address": s.address,
            "city": s.city, "state": s.state, "is_active": s.is_active is not False,
            "purchase_count": int(stats[0]), "purchase_total": money(stats[1]),
            "last_purchase_date": stats[2].isoformat() if stats[2] else None}


@router.get("/suppliers")
def list_suppliers(q: str | None = Query(default=None, max_length=100),
                   status: Literal["active", "inactive", "all"] = "all",
                   db: Session = Depends(get_db), user: User = Depends(needs(any_of=("inventory.read", "purchase_bill.create")))):
    query = supplier_query(db, user.campus_id)
    if status != "all":
        query = query.filter(Supplier.is_active.is_(status == "active"))
    if q:
        like = f"%{q.strip().lower()}%"
        query = query.filter(or_(func.lower(Supplier.name).like(like), func.lower(Supplier.city).like(like),
                                 func.lower(Supplier.contact_person).like(like), Supplier.phone.like(like)))
    rows = query.order_by(Supplier.is_active.desc(), func.lower(Supplier.name)).all()
    show_money = user_has_permission(db, user, "purchase_bill.read")
    stats = {}
    if show_money:
        stats = {sid: (n, total, last) for sid, n, total, last in db.query(
            Purchase.supplier_id, func.count(Purchase.id), func.coalesce(func.sum(Purchase.grand_total), 0),
            func.max(Purchase.purchase_date)).filter(Purchase.campus_id == user.campus_id).group_by(Purchase.supplier_id)}
    out = [supplier_out(s, stats) for s in rows]
    if not show_money:
        for r in out:
            r.pop("purchase_total")
    return {"items": out}


def check_supplier_name(db: Session, user: User, name: str, own_id: int | None = None):
    clash = db.query(Supplier.id).filter(Supplier.campus_id == user.campus_id, func.lower(Supplier.name) == name.lower())
    if own_id:
        clash = clash.filter(Supplier.id != own_id)
    if clash.first():
        raise HTTPException(status_code=409, detail="Another supplier already has this name.")


@router.post("/suppliers", status_code=201)
def create_supplier(payload: SupplierFields, db: Session = Depends(get_db),
                    user: User = Depends(needs("inventory.create"))):
    check_supplier_name(db, user, payload.name)
    supplier = Supplier(campus_id=user.campus_id, **payload.model_dump())
    db.add(supplier)
    db.flush()
    record_audit(db, user, "CREATE", "SUPPLIER", supplier.id, payload.model_dump())
    db.commit()
    return supplier_out(supplier_query(db, user.campus_id).filter(Supplier.id == supplier.id).one())


@router.put("/suppliers/{supplier_id}")
def update_supplier(supplier_id: int, payload: SupplierFields, db: Session = Depends(get_db),
                    user: User = Depends(needs("inventory.update"))):
    supplier = supplier_query(db, user.campus_id).filter(Supplier.id == supplier_id).with_for_update().first()
    if not supplier:
        raise HTTPException(status_code=404, detail="Supplier not found")
    check_supplier_name(db, user, payload.name, supplier.id)
    values = payload.model_dump()
    changes = {k: {"from": getattr(supplier, k), "to": v} for k, v in values.items() if getattr(supplier, k) != v}
    for k, v in values.items():
        setattr(supplier, k, v)
    if changes:
        record_audit(db, user, "UPDATE", "SUPPLIER", supplier.id, {"changes": changes})
    db.commit()
    return supplier_out(supplier_query(db, user.campus_id).filter(Supplier.id == supplier.id).one())


# ============================================================
# RECORD PURCHASE (bill + accepted receipt + stock, one transaction)
# ============================================================

class NewItem(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    category_id: int = Field(gt=0)
    unit: str = Field(min_length=1, max_length=20)

    @field_validator("name")
    @classmethod
    def clean(cls, v):
        return tidy(v)


class PurchaseLineIn(BaseModel):
    item_id: int | None = Field(default=None, gt=0)
    new_item: NewItem | None = None
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    unit_rate: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    expiry_date: date | None = None

    @model_validator(mode="after")
    def one_item(self):
        if (self.item_id is None) == (self.new_item is None):
            raise ValueError("Choose an existing item or add a new one.")
        return self


class RecordPurchase(BaseModel):
    supplier_id: int = Field(gt=0)
    purchase_date: date
    # Optional (1 Dec 2026). Without one, the purchase is stored with the
    # internal reference NO-INVOICE-<purchase id> (the column is required and
    # unique per supplier) and the API reports invoice_number as null.
    invoice_number: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=500)
    lines: list[PurchaseLineIn] = Field(min_length=1, max_length=100)

    @field_validator("invoice_number")
    @classmethod
    def clean_invoice(cls, v):
        v = " ".join((v or "").split())
        if v.upper().startswith(NO_INVOICE):
            raise ValueError(f"Invoice numbers starting with {NO_INVOICE} are reserved.")
        return v or None


NO_INVOICE = "NO-INVOICE-"


def shown_invoice(number: str | None) -> str | None:
    return None if not number or number.startswith(NO_INVOICE) else number


@router.post("/purchases", status_code=201)
def record_purchase(payload: RecordPurchase, db: Session = Depends(get_db),
                    user: User = Depends(needs("purchase_bill.create", any_of=("goods_receipt.create", "inventory.create")))):
    """Records the supplier bill and receives all of it into stock at once:
    the same Purchase, GoodsReceipt (ACCEPTED) and RECEIPT movements the
    detailed screens create, in one transaction."""
    today = campus_today()
    if payload.purchase_date > today:
        raise HTTPException(status_code=422, detail="The purchase date cannot be in the future.")
    supplier = db.query(Supplier).filter(Supplier.id == payload.supplier_id, Supplier.campus_id == user.campus_id,
                                         Supplier.is_active.is_(True)).first()
    if not supplier:
        raise HTTPException(status_code=422, detail="Choose an active supplier.")
    if payload.invoice_number and db.query(Purchase.id).filter(
            Purchase.campus_id == user.campus_id, Purchase.supplier_id == supplier.id,
            func.lower(Purchase.invoice_number) == payload.invoice_number.lower()).first():
        raise HTTPException(status_code=409, detail="This invoice number is already recorded for this supplier.")
    if any(line.new_item for line in payload.lines) and not user_has_permission(db, user, "inventory.create"):
        raise HTTPException(status_code=403, detail="You cannot add new items.")
    try:
        items: list[Item] = []
        for line in payload.lines:
            if line.new_item:
                nf = ItemFields(name=line.new_item.name, category_id=line.new_item.category_id, unit=line.new_item.unit)
                check_item_fields(db, user, nf)
                unit = resolve_unit(db, user, nf.unit)
                item = Item(campus_id=user.campus_id, name=nf.name, category_id=nf.category_id,
                            standard_unit_id=unit.id, minimum_stock=0, is_active=True)
                db.add(item)
                db.flush()
                record_audit(db, user, "CREATE", "ITEM", item.id, {"name": item.name, "unit": unit.symbol,
                                                                   "created_by": "record purchase"})
            else:
                item = db.query(Item).filter(Item.id == line.item_id, Item.campus_id == user.campus_id,
                                             Item.is_active.is_(True)).first()
                if not item:
                    raise HTTPException(status_code=422, detail="One of the items is not an active item of this campus.")
            if item.item_kind == "OUTSOURCED":
                raise HTTPException(status_code=422, detail=f"{item.name} is outsourced food and is not kept in stock.")
            items.append(item)
        if len({i.id for i in items}) != len(items):
            raise HTTPException(status_code=422, detail="Each item can appear only once in a purchase.")

        totals = [(line.quantity * line.unit_rate).quantize(Decimal("0.01")) for line in payload.lines]
        subtotal = sum(totals, Decimal("0"))
        from uuid import uuid4

        purchase = Purchase(campus_id=user.campus_id, supplier_id=supplier.id,
                            invoice_number=payload.invoice_number or f"{NO_INVOICE}TMP-{uuid4().hex}",
                            purchase_date=payload.purchase_date, subtotal=subtotal, discount=0, extra_charges=0,
                            grand_total=subtotal, remarks=tidy(payload.notes), status="DRAFT", created_by=user.id)
        db.add(purchase)
        db.flush()
        if not payload.invoice_number:
            purchase.invoice_number = f"{NO_INVOICE}{purchase.id}"
            db.flush()
        now = datetime.now(timezone.utc)
        receipt = GoodsReceipt(campus_id=user.campus_id, purchase_id=purchase.id, receipt_date=payload.purchase_date,
                               status="ACCEPTED", remarks="Received in full with the purchase.", accepted_by=user.id,
                               accepted_at=now, created_by=user.id)
        db.add(receipt)
        db.flush()
        effective = stock_ledger.document_effective_at(payload.purchase_date, now)
        postings = []
        for line, item, total in zip(payload.lines, items, totals):
            pline = PurchaseItem(campus_id=user.campus_id, purchase_id=purchase.id, item_id=item.id,
                                 quantity=line.quantity, unit_id=item.standard_unit_id, unit_rate=line.unit_rate,
                                 line_total=total, expiry_date=line.expiry_date)
            db.add(pline)
            db.flush()
            rline = GoodsReceiptItem(campus_id=user.campus_id, receipt_id=receipt.id, purchase_item_id=pline.id,
                                     quantity_received=line.quantity, quantity_accepted=line.quantity,
                                     quantity_rejected=0)
            db.add(rline)
            db.flush()
            postings.append(Posting(item_id=item.id, movement_type="RECEIPT", direction=1, quantity=line.quantity,
                                    unit_id=item.standard_unit_id, effective_at=effective,
                                    source_key=f"RECEIPT_ITEM:{rline.id}", reference_type="GOODS_RECEIPT",
                                    reference_id=receipt.id, receipt_item_id=rline.id))
        stock_ledger.post(db, user, postings)
        record_audit(db, user, "CREATE", "PURCHASE", purchase.id, {
            "invoice_number": purchase.invoice_number, "supplier_id": supplier.id, "grand_total": str(subtotal),
            "item_count": len(items), "recorded_with": "record purchase"})
        record_audit(db, user, "ACCEPT", "GOODS_RECEIPT", receipt.id, {
            "purchase_id": purchase.id, "stock_movement_count": len(postings), "recorded_with": "record purchase"})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="The purchase could not be saved (a duplicate or a conflict). "
                                                    "Reload and try again.") from None
    except HTTPException:
        db.rollback()
        raise
    evaluate_after_change(db, user.campus_id, "stock")
    return purchase_detail(db, user, purchase.id)


def purchase_detail(db: Session, user: User, purchase_id: int) -> dict:
    purchase = db.query(Purchase).filter(Purchase.id == purchase_id, Purchase.campus_id == user.campus_id).first()
    if not purchase:
        raise HTTPException(status_code=404, detail="Purchase not found")
    lines = (db.query(PurchaseItem, Item.name, Unit.symbol).options(undefer(PurchaseItem.expiry_date))
             .join(Item, Item.id == PurchaseItem.item_id).join(Unit, Unit.id == PurchaseItem.unit_id)
             .filter(PurchaseItem.purchase_id == purchase.id).order_by(PurchaseItem.id).all())
    supplier = db.query(Supplier.name).filter(Supplier.id == purchase.supplier_id).scalar()
    return {"id": purchase.id, "invoice_number": shown_invoice(purchase.invoice_number),
            "reference": purchase.invoice_number, "purchase_date": purchase.purchase_date.isoformat(),
            "supplier_id": purchase.supplier_id, "supplier_name": supplier, "notes": purchase.remarks,
            "total": money(purchase.grand_total), "created_at": utc_iso(purchase.created_at),
            "lines": [{"item_id": l.item_id, "item_name": name, "quantity": qty(l.quantity), "unit": symbol,
                       "unit_rate": money(l.unit_rate), "line_total": money(l.line_total),
                       "expiry_date": l.expiry_date.isoformat() if l.expiry_date else None} for l, name, symbol in lines]}


@router.get("/purchases")
def list_recorded_purchases(date_from: date | None = None, date_to: date | None = None,
                            supplier_id: int | None = Query(default=None, gt=0), q: str | None = Query(default=None, max_length=100),
                            page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
                            db: Session = Depends(get_db), user: User = Depends(needs("purchase_bill.read"))):
    query = db.query(Purchase).filter(Purchase.campus_id == user.campus_id)
    if date_from:
        query = query.filter(Purchase.purchase_date >= date_from)
    if date_to:
        query = query.filter(Purchase.purchase_date <= date_to)
    if supplier_id:
        query = query.filter(Purchase.supplier_id == supplier_id)
    if q:
        query = query.filter(func.lower(Purchase.invoice_number).like(f"%{q.strip().lower()}%"))
    total = query.count()
    rows = query.order_by(Purchase.purchase_date.desc(), Purchase.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [purchase_detail(db, user, p.id) for p in rows], "total": total, "page": page, "page_size": page_size}


# ============================================================
# CONSUMPTION (single item or bulk, recorded and posted at once)
# ============================================================

# OTHER and the food (a Menu Items entry, kitchen_issues.menu_id, which the
# detailed issue screen already used): owner request 7 Dec 2026. No schema
# change: consumption_type is a free 20-character column without a check.
ConsumptionType = Literal["BREAKFAST", "LUNCH", "SNACK", "DINNER", "OTHER"]
MEAL_LABELS = {"BREAKFAST": "Breakfast", "LUNCH": "Lunch", "SNACK": "Evening snack", "DINNER": "Dinner", "OTHER": "Other"}


class ConsumptionLine(BaseModel):
    item_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=3)


class RecordConsumption(BaseModel):
    consumption_date: date
    consumption_type: ConsumptionType
    menu_id: int | None = Field(default=None, gt=0)
    reference: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=500)
    lines: list[ConsumptionLine] = Field(min_length=1, max_length=200)


class RemoveConsumption(BaseModel):
    reason: str = Field(min_length=3, max_length=300)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, v):
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("Give a short reason.")
        return v


def check_food(db: Session, user: User, menu_id: int | None):
    """The food must be an active Menu Items entry of the user's campus."""
    if menu_id is None:
        return None
    from app.models.master_data import Menu

    menu = db.query(Menu).filter(Menu.id == menu_id, Menu.campus_id == user.campus_id).first()
    if not menu or menu.is_active is False:
        raise HTTPException(status_code=422, detail="Choose a food from this campus's active menu items.")
    return menu


def post_consumption(db: Session, user: User, payload: RecordConsumption, now: datetime, extra_audit: dict | None = None):
    """Creates, confirms and posts one consumption (kitchen issue). The
    caller commits. Quantities above available stock are refused."""
    from app.api.routes.kitchen import next_number

    if payload.consumption_date > campus_today():
        raise HTTPException(status_code=422, detail="The date cannot be in the future.")
    check_food(db, user, payload.menu_id)
    ids = [l.item_id for l in payload.lines]
    if len(ids) != len(set(ids)):
        raise HTTPException(status_code=422, detail="Each item can appear only once.")
    items = {i.id: i for i in db.query(Item).filter(Item.campus_id == user.campus_id, Item.id.in_(ids))}
    stock = balances(db, user.campus_id, ids)
    short = []
    for line in payload.lines:
        item = items.get(line.item_id)
        if not item or not item.is_active:
            raise HTTPException(status_code=422, detail="One of the items is not an active item of this campus.")
        if line.quantity > stock.get(item.id, Decimal(0)):
            short.append(f"{item.name} (available {qty(stock.get(item.id, 0))})")
    if short:
        raise HTTPException(status_code=422, detail="More than the available stock: " + ", ".join(short) + ".")
    effective = stock_ledger.document_effective_at(payload.consumption_date, now)
    seq, number = next_number(db, user.campus_id, KitchenIssue, KitchenIssue.issue_seq, "KI")
    issue = KitchenIssue(campus_id=user.campus_id, issue_seq=seq, issue_number=number,
                         issue_date=payload.consumption_date, meal_session_id=None, menu_id=payload.menu_id,
                         consumption_type=payload.consumption_type, reference=tidy(payload.reference, 100),
                         remarks=tidy(payload.notes), status="CONFIRMED", created_by=user.id,
                         confirmed_by=user.id, confirmed_at=now, effective_at=effective)
    db.add(issue)
    db.flush()
    lines = []
    for line in payload.lines:
        item = items[line.item_id]
        row = KitchenIssueItem(campus_id=user.campus_id, issue_id=issue.id, item_id=item.id,
                               quantity=line.quantity, unit_id=item.standard_unit_id,
                               conversion_factor=Decimal(1), standard_quantity=line.quantity,
                               standard_unit_id=item.standard_unit_id)
        db.add(row)
        lines.append(row)
    db.flush()
    stock_ledger.post(db, user, [Posting(
        item_id=l.item_id, movement_type="ISSUE", direction=-1, quantity=Decimal(str(l.standard_quantity)),
        unit_id=l.standard_unit_id, effective_at=effective, source_key=f"ISSUE_ITEM:{l.id}",
        reference_type="KITCHEN_ISSUE", reference_id=issue.id, remarks=issue.remarks) for l in lines])
    record_audit(db, user, "CREATE", "KITCHEN_ISSUE", issue.id, {
        "issue_number": number, "issue_date": payload.consumption_date.isoformat(),
        "consumption_type": payload.consumption_type, "menu_id": payload.menu_id, "reference": issue.reference,
        "lines": [{"item_id": l.item_id, "quantity": str(l.quantity)} for l in lines],
        "recorded_with": "consumption", **(extra_audit or {})})
    record_audit(db, user, "CONFIRM", "KITCHEN_ISSUE", issue.id, {"issue_number": number,
                                                                 "effective_at": utc_iso(effective)})
    return issue, lines


def withdraw_consumption(db: Session, user: User, issue_id: int, reason: str, now: datetime) -> KitchenIssue:
    """Takes a confirmed consumption back out of the books: its stock returns
    through REVERSAL movements (the ledger is never altered) and the record
    is kept as REVERSED history. Refused while it has a confirmed return."""
    from app.api.routes.kitchen import lock_issue, reverse_postings
    from app.models.stock import KitchenReturn

    issue = lock_issue(db, user, issue_id)
    if issue.status != "CONFIRMED":
        raise HTTPException(status_code=409, detail="This consumption was already changed or removed. Reload the list.")
    if db.query(KitchenReturn.id).filter(KitchenReturn.issue_id == issue.id, KitchenReturn.status == "CONFIRMED").first():
        raise HTTPException(status_code=409, detail="Unused stock was returned against this consumption; reverse that "
                                                    "return first (Stock Movements).")
    postings = reverse_postings(db, user.campus_id, "KITCHEN_ISSUE", issue.id, "ISSUE", reason, now)
    stock_ledger.post(db, user, postings)
    issue.status, issue.reversed_by, issue.reversed_at, issue.reversal_reason = "REVERSED", user.id, now, reason
    db.flush()
    return issue


@router.post("/consumption", status_code=201)
def record_consumption(payload: RecordConsumption, db: Session = Depends(get_db),
                       user: User = Depends(needs("consumption.create", "consumption.update"))):
    """A kitchen issue recorded and confirmed in one step. Quantities are in
    each item's own unit; any quantity above available stock is refused."""
    try:
        issue, lines = post_consumption(db, user, payload, datetime.now(timezone.utc))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="The consumption could not be saved. Reload and try again.") from None
    except HTTPException:
        db.rollback()
        raise
    evaluate_after_change(db, user.campus_id, "stock")
    return {"id": issue.id, "number": issue.issue_number, "lines": len(lines)}


@router.put("/consumption/{issue_id}")
def edit_consumption(issue_id: int, payload: RecordConsumption, db: Session = Depends(get_db),
                     user: User = Depends(needs("consumption.create", "consumption.update"))):
    """Edit (owner request 7 Dec 2026). A posted consumption is never
    rewritten: the old record is reversed (its stock comes back) and the
    corrected one is posted in the same transaction, so stock always agrees
    with the ledger. Both stay in the history and the audit log links them."""
    now = datetime.now(timezone.utc)
    try:
        old = withdraw_consumption(db, user, issue_id, "Edited", now)
        issue, lines = post_consumption(db, user, payload, now, {"replaces": old.issue_number})
        old.reversal_reason = f"Edited; replaced by {issue.issue_number}"
        record_audit(db, user, "UPDATE", "KITCHEN_ISSUE", old.id, {
            "issue_number": old.issue_number, "replaced_by": issue.issue_number, "replaced_by_id": issue.id,
            "recorded_with": "consumption"})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="The change could not be saved. Reload and try again.") from None
    except HTTPException:
        db.rollback()
        raise
    evaluate_after_change(db, user.campus_id, "stock")
    return {"id": issue.id, "number": issue.issue_number, "replaces": old.issue_number, "lines": len(lines)}


@router.post("/consumption/{issue_id}/remove")
def remove_consumption(issue_id: int, payload: RemoveConsumption, db: Session = Depends(get_db),
                       user: User = Depends(needs("consumption.read"))):
    """Delete (owner request 7 Dec 2026), ADMIN and KITCHEN_MANAGER only:
    the stock comes back and the record leaves the list, but it stays in the
    database as REVERSED history with the reason, like any reversed issue."""
    if user.role not in (UserRole.ADMIN, UserRole.KITCHEN_MANAGER):
        raise HTTPException(status_code=403, detail="Only an Admin or Kitchen Manager can delete a consumption record.")
    now = datetime.now(timezone.utc)
    try:
        issue = withdraw_consumption(db, user, issue_id, payload.reason, now)
        record_audit(db, user, "DELETE", "KITCHEN_ISSUE", issue.id, {
            "issue_number": issue.issue_number, "reason": payload.reason, "stock_reversed": True,
            "recorded_with": "consumption"})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This consumption was already removed.") from None
    except HTTPException:
        db.rollback()
        raise
    evaluate_after_change(db, user.campus_id, "stock")
    return {"id": issue.id, "number": issue.issue_number, "status": issue.status}


@router.get("/consumption/foods")
def consumption_foods(on: date | None = None, meal: ConsumptionType | None = None, db: Session = Depends(get_db),
                      user: User = Depends(needs(any_of=("consumption.create", "consumption.update", "consumption.read")))):
    """The campus's active Menu Items, those on that day's menu for that meal
    first (matched by name), so a food is picked rather than retyped."""
    from app.models.daily_menus import DailyMenu
    from app.models.master_data import Menu

    planned: set[str] = set()
    if on and meal:
        for (names,) in db.query(DailyMenu.items).filter(DailyMenu.campus_id == user.campus_id, DailyMenu.menu_date == on,
                                                         DailyMenu.meal_type == meal):
            planned |= {" ".join(str(n).split()).lower() for n in (names or [])}
    foods = db.query(Menu.id, Menu.name).filter(Menu.campus_id == user.campus_id, Menu.is_active.isnot(False)).all()
    rows = [{"id": i, "name": n, "on_menu": " ".join(n.split()).lower() in planned} for i, n in foods]
    rows.sort(key=lambda r: (not r["on_menu"], r["name"].lower()))
    return {"items": rows}


@router.get("/consumption")
def list_consumption(date_from: date | None = None, date_to: date | None = None, limit: int = Query(default=30, ge=1, le=200),
                     db: Session = Depends(get_db), user: User = Depends(needs("consumption.read"))):
    from app.models.master_data import MealSession, Menu

    query = (db.query(KitchenIssue).options(undefer(KitchenIssue.consumption_type), undefer(KitchenIssue.reference))
             .filter(KitchenIssue.campus_id == user.campus_id, KitchenIssue.status == "CONFIRMED"))
    if date_from:
        query = query.filter(KitchenIssue.issue_date >= date_from)
    if date_to:
        query = query.filter(KitchenIssue.issue_date <= date_to)
    issues = query.order_by(KitchenIssue.issue_date.desc(), KitchenIssue.id.desc()).limit(limit).all()
    lines = (db.query(KitchenIssueItem, Item.name, Unit.symbol).join(Item, Item.id == KitchenIssueItem.item_id)
             .join(Unit, Unit.id == KitchenIssueItem.unit_id)
             .filter(KitchenIssueItem.issue_id.in_([i.id for i in issues] or [0])).all())
    by_issue: dict[int, list] = {}
    for l, name, symbol in lines:
        by_issue.setdefault(l.issue_id, []).append({"item_id": l.item_id, "item_name": name, "quantity": qty(l.quantity),
                                                    "unit": symbol})
    sessions = dict(db.query(MealSession.id, MealSession.name).filter(
        MealSession.id.in_({i.meal_session_id for i in issues if i.meal_session_id} or {0})))
    foods = dict(db.query(Menu.id, Menu.name).filter(Menu.campus_id == user.campus_id,
                                                     Menu.id.in_({i.menu_id for i in issues if i.menu_id} or {0})))
    people = dict(db.query(User.id, User.full_name).filter(User.campus_id == user.campus_id))
    manager = user.role in (UserRole.ADMIN, UserRole.KITCHEN_MANAGER)
    can_edit = manager or (user_has_permission(db, user, "consumption.create")
                           and user_has_permission(db, user, "consumption.update"))
    return {"can_edit": can_edit, "can_delete": manager,
            "items": [{"id": i.id, "number": i.issue_number, "date": i.issue_date.isoformat(),
                       "type": i.consumption_type or (sessions.get(i.meal_session_id) or "").upper() or None,
                       "menu_id": i.menu_id, "food": foods.get(i.menu_id),
                       "reference": i.reference, "notes": i.remarks, "recorded_by": people.get(i.created_by),
                       "lines": by_issue.get(i.id, [])} for i in issues]}


# ============================================================
# MENUS (dated)
# ============================================================

def snack_ready(db: Session, meal_type: str) -> None:
    """Snack is accepted from migration d9f1b3a7c5e2 (M5) on."""
    from app.services.alerts import alerts_ready

    if meal_type == "SNACK" and not alerts_ready(db):
        raise HTTPException(status_code=503, detail="Snack needs database migration d9f1b3a7c5e2, which is awaiting "
                                                    "authorization.")

class MenuFields(BaseModel):
    meal_type: Literal["BREAKFAST", "LUNCH", "SNACK", "DINNER"]
    menu_date: date
    items: list[str] = Field(min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("items")
    @classmethod
    def clean_items(cls, v):
        out = []
        for entry in v:
            entry = tidy(entry, 150)
            if entry and entry.lower() not in {e.lower() for e in out}:
                out.append(entry)
        if not out:
            raise ValueError("Enter at least one menu item.")
        return out

    @field_validator("description")
    @classmethod
    def clean_description(cls, v):
        return v.strip() or None if v else None


MEAL_NAMES = {"BREAKFAST": "Breakfast", "LUNCH": "Lunch", "SNACK": "Snacks", "DINNER": "Dinner"}


def menu_taken(db: Session, campus_id: int, menu_date: date, meal_type: str, except_id: int | None = None) -> None:
    """One menu per campus, date and meal session (M7, unique index
    uq_daily_menus_campus_date_meal); this gives the readable refusal."""
    query = db.query(DailyMenu.id).filter(DailyMenu.campus_id == campus_id, DailyMenu.menu_date == menu_date,
                                          DailyMenu.meal_type == meal_type)
    if except_id:
        query = query.filter(DailyMenu.id != except_id)
    if query.first():
        raise HTTPException(status_code=409, detail=(
            f"A {MEAL_NAMES[meal_type]} menu for {menu_date.strftime('%d %b %Y')} already exists. Edit that menu instead."))


def menu_clash(payload) -> HTTPException:
    return HTTPException(status_code=409, detail=(
        f"A {MEAL_NAMES[payload.meal_type]} menu for {payload.menu_date.strftime('%d %b %Y')} was saved at the same "
        "time. Reload and edit that menu instead."))


def menu_out(m: DailyMenu, names: dict) -> dict:
    return {"id": m.id, "meal_type": m.meal_type, "menu_date": m.menu_date.isoformat(), "items": m.items,
            "description": m.description, "created_by_name": names.get(m.created_by),
            "created_at": utc_iso(m.created_at), "updated_at": utc_iso(m.updated_at)}


def user_names(db: Session, ids) -> dict[int, str]:
    return dict(db.query(User.id, User.full_name).filter(User.id.in_(set(ids) or {0})))


@router.get("/menus")
def list_menus(date_from: date | None = None, date_to: date | None = None,
               meal_type: Literal["BREAKFAST", "LUNCH", "SNACK", "DINNER"] | None = None,
               q: str | None = Query(default=None, max_length=100),
               page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
               db: Session = Depends(get_db), user: User = Depends(needs("menu.read"))):
    query = db.query(DailyMenu).filter(DailyMenu.campus_id == user.campus_id)
    if date_from:
        query = query.filter(DailyMenu.menu_date >= date_from)
    if date_to:
        query = query.filter(DailyMenu.menu_date <= date_to)
    if meal_type:
        query = query.filter(DailyMenu.meal_type == meal_type)
    rows = query.order_by(DailyMenu.menu_date.desc(), DailyMenu.meal_type, DailyMenu.id.desc()).all()
    if q:
        needle = q.strip().lower()
        rows = [m for m in rows if needle in " ".join(m.items).lower() or needle in (m.description or "").lower()]
    total = len(rows)
    rows = rows[(page - 1) * page_size: page * page_size]
    names = user_names(db, [m.created_by for m in rows])
    return {"items": [menu_out(m, names) for m in rows], "total": total, "page": page, "page_size": page_size,
            "meal_types": list(MEAL_TYPES)}


@router.post("/menus", status_code=201)
def create_menu(payload: MenuFields, db: Session = Depends(get_db), user: User = Depends(needs("menu.create"))):
    snack_ready(db, payload.meal_type)
    menu_taken(db, user.campus_id, payload.menu_date, payload.meal_type)
    try:
        menu = DailyMenu(campus_id=user.campus_id, meal_type=payload.meal_type, menu_date=payload.menu_date,
                         items=payload.items, description=payload.description, created_by=user.id)
        db.add(menu)
        db.flush()
        record_audit(db, user, "CREATE", "DAILY_MENU", menu.id, payload.model_dump(mode="json"))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise menu_clash(payload) from None
    return menu_out(menu, user_names(db, [user.id]))


@router.put("/menus/{menu_id}")
def update_menu(menu_id: int, payload: MenuFields, db: Session = Depends(get_db), user: User = Depends(needs("menu.update"))):
    snack_ready(db, payload.meal_type)
    menu = db.query(DailyMenu).filter(DailyMenu.id == menu_id, DailyMenu.campus_id == user.campus_id).first()
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    menu_taken(db, user.campus_id, payload.menu_date, payload.meal_type, except_id=menu.id)
    before = {"meal_type": menu.meal_type, "menu_date": menu.menu_date.isoformat(), "items": menu.items,
              "description": menu.description}
    menu.meal_type, menu.menu_date, menu.items, menu.description = (payload.meal_type, payload.menu_date,
                                                                     payload.items, payload.description)
    menu.updated_at = datetime.now(timezone.utc)
    record_audit(db, user, "UPDATE", "DAILY_MENU", menu.id, {"before": before, "after": payload.model_dump(mode="json")})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise menu_clash(payload) from None
    return menu_out(menu, user_names(db, [menu.created_by]))


@router.delete("/menus/{menu_id}")
def delete_menu(menu_id: int, db: Session = Depends(get_db), user: User = Depends(needs("menu.update"))):
    menu = db.query(DailyMenu).filter(DailyMenu.id == menu_id, DailyMenu.campus_id == user.campus_id).first()
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    record_audit(db, user, "DELETE", "DAILY_MENU", menu.id, {"meal_type": menu.meal_type,
                                                             "menu_date": menu.menu_date.isoformat(), "items": menu.items})
    db.delete(menu)
    db.commit()
    return {"deleted": menu_id}


@router.get("/status")
def simple_status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"ready": ops_ready(db), "message": None if ops_ready(db) else NOT_MIGRATED}
