"""Portion standards and item classification (Stage 6), per
docs/STAGE-6-PLANNING-PLAN.md. Meal plans (PLAN01, PLAN04–PLAN08) were
removed on 4 Dec 2026 (owner request); their tables and history are kept,
nothing reads or writes them here.

Original Stage 6 notes (meal planning, PLAN01–PLAN08, AT05, AT06), per
docs/STAGE-6-PLANNING-PLAN.md (decisions 6-1 to 6-9 and safeguards S6-1 to
S6-6, approved 24 November 2026; section 12 choices approved the same day).

Decisions applied:
- 6-2 versioned portion standards in their own table; menu main items are
  never changed. Copying them creates DRAFTS only; each is approved
  separately (S6-4).
- 6-3/6-4/6-5 planning is ADMIN and KITCHEN_MANAGER work: every endpoint
  needs that role and the module code; approving is a role check; approving
  one's own draft is allowed (INTERIM until client question Q3).
- 6-6 a DRAFT plan is calculated live from the standards in effect on its
  date; approval writes a snapshot and freezes it (S6-2); a correction is
  cancel-and-replace (INTERIM, proposal §4.2 historical corrections).
- 6-7 one expected total per plan; one live plan per campus, date and meal
  session; plans dated today or later.
- 6-8 only ADMIN and KITCHEN_MANAGER classify items (PUT /api/items/{id}/kind);
  a standard is approved only for a RAW or PREPARED item; OUTSOURCED items are
  not planned until the outsourced-food stage.
- 6-9 plan vs actual for in-house meals; received (outsourced) quantities
  come with Stage 8.
Safeguards:
- S6-1 plans and meal records link only on the exact campus, date and
  meal_session_id. A record or plan in another session with the same name
  (ignoring letter case and extra spaces) is reported, never linked.
- S6-3 a standard's or override's unit is the item's standard unit or has an
  explicit unit_conversions record to it; nothing else is converted.
- S6-5 planning reads stock balances and meal records only. It never writes a
  stock movement, kitchen issue or return, count, adjustment, purchase order,
  bill, receipt, supplier payment or supplier return.
Section 12 choices: corrections by a newer approved version (same effective
date: the higher version wins); effective dates today or later; item kind
can change but not be cleared; headcount ≥ 1; past-dated drafts can only be
cancelled; copies keep a plain reference to the menu main item.
Every query is limited to the user's campus.
"""

from datetime import date, datetime, timezone
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_roles, user_has_permission
from app.api.routes.kitchen import FACTOR_STEP, Reason, clean, names_of, next_number, page_meta
from app.api.routes.master_data import record_audit
from app.api.routes.stock import balances_subquery
from app.core.clock import campus_today, utc_iso
from app.db.session import get_db
from app.models.audit_log import AuditLog
from app.models.master_data import Item, MealSession, Menu, MenuMainItem, Unit, UnitConversion
from app.models.meals import LEFTOVER_CLASSES, MealDish, MealLeftover, MealRecord
from app.models.planning import PLANNABLE_KINDS, PortionStandard, PortionStandardBasis
from app.models.user import User, UserRole
from app.services.stock_ledger import quantity, quantity_text

standards_router = APIRouter(prefix="/api/portion-standards", tags=["Portion Standards"])
items_router = APIRouter(prefix="/api/items", tags=["Items"])

STANDARD_ENTITY = "PORTION_STANDARD"
PLAN_ENTITY = "MEAL_PLAN"
ITEM_ENTITY = "ITEM"
ZERO = Decimal("0")
ONE = Decimal("1")
FINE_STEP = Decimal("0.000001")
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 200
AVAILABILITY_NOTE = "Current availability (today's stock balance), not a forecast."
C5_NOTE = "Meal sessions are used as stored until client question C5 is answered."

managers = require_roles(UserRole.ADMIN, UserRole.KITCHEN_MANAGER)


def planner(code: str):
    """ADMIN or KITCHEN_MANAGER holding the code (6-3: STAFF never plan,
    whatever grants exist)."""

    def check(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
        if user.role not in (UserRole.ADMIN, UserRole.KITCHEN_MANAGER):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="Meal planning is handled by Admins and Kitchen Managers only.")
        if not user_has_permission(db, user, code):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="This permission has not been assigned to you.")
        return user

    return check


# ============================================================
# INPUT
# ============================================================

PerPerson = Field(gt=0, max_digits=15, decimal_places=3)


class StandardFields(BaseModel):
    quantity_per_person: Decimal = PerPerson
    unit_id: int = Field(gt=0)
    effective_from: date
    notes: str | None = Field(default=None, max_length=500)


class StandardCreate(StandardFields):
    menu_id: int = Field(gt=0)
    item_id: int = Field(gt=0)


class CopyInput(BaseModel):
    menu_id: int = Field(gt=0)
    effective_from: date


class SuggestionInput(BaseModel):
    menu_id: int = Field(gt=0)
    item_id: int = Field(gt=0)
    meal_record_ids: list[int] = Field(min_length=1, max_length=200)
    unit_id: int | None = Field(default=None, gt=0)

    @field_validator("meal_record_ids")
    @classmethod
    def distinct(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("Select each meal record once.")
        return value


class SuggestionSave(SuggestionInput):
    unit_id: int = Field(gt=0)
    effective_from: date
    notes: str | None = Field(default=None, max_length=500)


class KindInput(BaseModel):
    item_kind: Literal["RAW", "PREPARED", "OUTSOURCED"]


# ============================================================
# UNITS AND CONVERSIONS (S6-3)
# ============================================================

class Units:
    """The campus's units and explicit conversion records, read once. A
    factor exists only for the same unit or an explicit record (either
    direction, as get_unit_conversion_factor reads it)."""

    def __init__(self, db: Session, campus_id: int):
        self.by_id = {u.id: u for u in db.query(Unit).filter(Unit.campus_id == campus_id)}
        self.direct = {(c.from_unit_id, c.to_unit_id): Decimal(str(c.factor))
                       for c in db.query(UnitConversion).filter(UnitConversion.campus_id == campus_id)}

    def factor(self, from_id: int, to_id: int) -> Decimal | None:
        if from_id == to_id:
            return ONE
        if (from_id, to_id) in self.direct:
            return self.direct[(from_id, to_id)].quantize(FACTOR_STEP)
        if (to_id, from_id) in self.direct:
            return (ONE / self.direct[(to_id, from_id)]).quantize(FACTOR_STEP)
        return None

    def symbol(self, unit_id) -> str | None:
        unit = self.by_id.get(unit_id)
        return unit.symbol if unit else None

    def check(self, item: Item, unit_id: int) -> tuple[Unit, Decimal]:
        """The unit of a standard or override for this item, with its factor
        to the item's standard unit; refused without an explicit record."""
        unit, base = self.by_id.get(unit_id), self.by_id.get(item.standard_unit_id)
        if unit is None:
            raise HTTPException(status_code=422, detail="Choose a unit of this campus.")
        if not unit.is_active:
            raise HTTPException(status_code=422, detail=f"{unit.name} is inactive.")
        if base is None or unit.dimension != base.dimension:
            raise HTTPException(status_code=422, detail=(
                f"{item.name} is measured in {base.symbol if base else '?'} ({base.dimension if base else '?'}); "
                f"{unit.symbol} is {unit.dimension}. Conversions between dimensions, such as weight to pieces, "
                "are never assumed."))
        factor = self.factor(unit.id, base.id)
        if factor is None:
            raise HTTPException(status_code=422, detail=(
                f"There is no approved conversion between {unit.symbol} and {base.symbol} (the standard unit of "
                f"{item.name}). Add an explicit unit conversion first."))
        return unit, factor

    def choices(self, item: Item) -> list[dict]:
        base = self.by_id.get(item.standard_unit_id)
        out = []
        for unit in sorted(self.by_id.values(), key=lambda u: u.id):
            if not unit.is_active or base is None or unit.dimension != base.dimension:
                continue
            factor = self.factor(unit.id, base.id)
            if factor is not None:
                out.append({"id": unit.id, "symbol": unit.symbol, "dimension": unit.dimension,
                            "factor_to_base": str(factor)})
        return out

    def display(self, amount: Decimal | None, unit_id) -> list[dict]:
        """Also in kg (from g) or L (from ml), only through an explicit
        record (PLAN04 gram-to-kilogram display)."""
        unit = self.by_id.get(unit_id)
        if amount is None or unit is None:
            return []
        larger = {"g": "kg", "ml": "l"}.get(unit.symbol.strip().lower())
        if not larger:
            return []
        for other in self.by_id.values():
            if other.symbol.strip().lower() == larger and other.dimension == unit.dimension:
                factor = self.factor(unit.id, other.id)
                if factor is not None:
                    return [{"quantity": quantity_text(amount * factor), "unit_symbol": other.symbol,
                             "factor": str(factor)}]
        return []


def fine_text(value: Decimal | None) -> str | None:
    """A per-person quantity with up to six decimals (at least three)."""
    if value is None:
        return None
    text = format(Decimal(value).quantize(FINE_STEP, rounding=ROUND_HALF_UP), "f")
    whole, _, decimals = text.partition(".")
    decimals = decimals.rstrip("0").ljust(3, "0")
    return f"{whole}.{decimals}"


# ============================================================
# MEAL-SESSION MATCHING (S6-1)
# ============================================================

def normal_name(name: str | None) -> str:
    return " ".join((name or "").split()).casefold()


def similar_sessions(db: Session, campus_id: int, session_id: int) -> list[MealSession]:
    """Other sessions of the campus whose name is the same ignoring letter
    case and extra spaces (plan section 12, choice 3)."""
    sessions = db.query(MealSession).filter(MealSession.campus_id == campus_id).all()
    mine = next((s for s in sessions if s.id == session_id), None)
    if mine is None:
        return []
    return [s for s in sessions if s.id != session_id and normal_name(s.name) == normal_name(mine.name)]


def day_text(value: date) -> str:
    return value.strftime("%d %b %Y")


def live_record(db: Session, campus_id: int, on_date: date, session_id: int) -> MealRecord | None:
    return db.query(MealRecord).filter(
        MealRecord.campus_id == campus_id, MealRecord.meal_date == on_date,
        MealRecord.meal_session_id == session_id, MealRecord.status != "CANCELLED").first()


def record_warnings(db: Session, campus_id: int, on_date: date, session_id: int) -> list[str]:
    """Meal records on the date in a same-named other session: reported, not linked."""
    out = []
    for other in similar_sessions(db, campus_id, session_id):
        record = live_record(db, campus_id, on_date, other.id)
        if record:
            out.append(f"Meal record #{record.id} for “{other.name}” on {day_text(on_date)} is in a different meal "
                       f"session with the same name, so it is not linked to this plan. {C5_NOTE}")
    return out


def session_notes(db: Session, campus_id: int, session_id: int) -> list[str]:
    others = similar_sessions(db, campus_id, session_id)
    if not others:
        return []
    names = ", ".join(f"“{s.name}” (#{s.id}{'' if s.is_active else ', inactive'})" for s in others)
    return [f"This campus has another meal session with the same name: {names}. Plans and meal records link only "
            f"within the same meal session. {C5_NOTE}"]


# ============================================================
# STANDARDS (PLAN02, PLAN06)
# ============================================================

def standard_state(standard: PortionStandard, approved: list[PortionStandard], today: date) -> str:
    """DRAFT / CANCELLED, or for an approved version: IN_EFFECT (today),
    SCHEDULED (a later date, not superseded) or SUPERSEDED."""
    if standard.status != "APPROVED":
        return standard.status
    current = best_version(approved, today)
    if current is not None and current.id == standard.id:
        return "IN_EFFECT"
    if standard.effective_from > today:
        same_day = [s for s in approved if s.effective_from == standard.effective_from]
        if max(same_day, key=lambda s: s.version_no).id == standard.id:
            return "SCHEDULED"
    return "SUPERSEDED"


def best_version(approved: list[PortionStandard], on_date: date) -> PortionStandard | None:
    """The approved version in effect on a date: latest effective date on or
    before it, then the highest version (section 12, choice 1)."""
    candidates = [s for s in approved if s.status == "APPROVED" and s.effective_from <= on_date]
    return max(candidates, key=lambda s: (s.effective_from, s.version_no)) if candidates else None


def approved_for_menu(db: Session, campus_id: int, menu_id: int, item_ids=None) -> dict[int, list[PortionStandard]]:
    query = db.query(PortionStandard).filter(
        PortionStandard.campus_id == campus_id, PortionStandard.menu_id == menu_id,
        PortionStandard.status == "APPROVED")
    if item_ids is not None:
        query = query.filter(PortionStandard.item_id.in_(list(item_ids) or [0]))
    found: dict[int, list[PortionStandard]] = {}
    for row in query:
        found.setdefault(row.item_id, []).append(row)
    return found


def in_effect(db: Session, campus_id: int, menu_id: int, on_date: date, item_ids=None) -> dict[int, PortionStandard]:
    return {item_id: best for item_id, rows in approved_for_menu(db, campus_id, menu_id, item_ids).items()
            if (best := best_version(rows, on_date)) is not None}


def campus_menu(db: Session, user: User, menu_id: int, active: bool = True) -> Menu:
    menu = db.query(Menu).filter(Menu.id == menu_id, Menu.campus_id == user.campus_id).first()
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    if active and not menu.is_active:
        raise HTTPException(status_code=422, detail=f"The menu {menu.name} is inactive.")
    return menu


def campus_item(db: Session, user: User, item_id: int) -> Item:
    item = db.query(Item).filter(Item.id == item_id, Item.campus_id == user.campus_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


def plannable_item(item: Item, for_approval: bool) -> None:
    if not item.is_active:
        raise HTTPException(status_code=422, detail=f"{item.name} is inactive.")
    if item.item_kind == "OUTSOURCED":
        raise HTTPException(status_code=422, detail=(
            f"{item.name} is an outsourced item; outsourced items are not planned until the outsourced-food stage."))
    if for_approval and item.item_kind not in PLANNABLE_KINDS:
        raise HTTPException(status_code=422, detail=(
            f"Classify {item.name} as raw or prepared before approving its standard (Admin or Kitchen Manager)."))


def check_effective_date(value: date) -> None:
    if value < campus_today():
        raise HTTPException(status_code=422, detail=(
            f"The effective date must be today ({campus_today().isoformat()}) or later; standards are not back-dated."))


def lock_standard(db: Session, user: User, standard_id: int) -> PortionStandard:
    standard = (db.query(PortionStandard)
                .filter(PortionStandard.id == standard_id, PortionStandard.campus_id == user.campus_id)
                .with_for_update(key_share=True).first())
    if not standard:
        raise HTTPException(status_code=404, detail="Portion standard not found")
    return standard


def require_draft_standard(standard: PortionStandard) -> None:
    if standard.status == "APPROVED":
        raise HTTPException(status_code=409, detail=(
            "This standard is approved and cannot be changed. Approve a newer version instead."))
    if standard.status == "CANCELLED":
        raise HTTPException(status_code=409, detail="This draft was cancelled and cannot be changed.")


def standard_values(standard: PortionStandard) -> dict:
    return {"menu_id": standard.menu_id, "item_id": standard.item_id,
            "quantity_per_person": quantity_text(standard.quantity_per_person), "unit_id": standard.unit_id,
            "effective_from": standard.effective_from.isoformat(), "notes": standard.notes,
            "source": standard.source, "copied_from_menu_main_item_id": standard.copied_from_menu_main_item_id}


def standard_problems(db: Session, user: User, standard: PortionStandard, units: Units) -> list[str]:
    """Why a draft cannot be approved now (empty when it can)."""
    if standard.status != "DRAFT":
        return []
    problems = []
    for check in (
        lambda: campus_menu(db, user, standard.menu_id),
        lambda: plannable_item(campus_item(db, user, standard.item_id), True),
        lambda: units.check(campus_item(db, user, standard.item_id), standard.unit_id),
        lambda: check_effective_date(standard.effective_from),
    ):
        try:
            check()
        except HTTPException as exc:
            problems.append(str(exc.detail))
    return problems


def standard_row(standard: PortionStandard, state: str, menus: dict, items: dict, sessions: dict,
                 units: Units, names: dict) -> dict:
    menu, item = menus.get(standard.menu_id), items.get(standard.item_id)
    return {
        "id": standard.id,
        "menu_id": standard.menu_id, "menu_name": menu.name if menu else None,
        "meal_session_name": sessions.get(menu.meal_session_id) if menu else None,
        "item_id": standard.item_id, "item_name": item.name if item else None,
        "item_kind": standard.item_kind if standard.status == "APPROVED" else (item.item_kind if item else None),
        "quantity_per_person": quantity_text(standard.quantity_per_person),
        "unit_id": standard.unit_id, "unit_symbol": units.symbol(standard.unit_id),
        "base_unit_symbol": units.symbol(item.standard_unit_id) if item else None,
        "effective_from": standard.effective_from.isoformat(),
        "version_no": standard.version_no, "status": standard.status, "state": state, "source": standard.source,
        "copied_from_menu_main_item_id": standard.copied_from_menu_main_item_id,
        "notes": standard.notes,
        "created_by_name": names.get(standard.created_by), "created_at": utc_iso(standard.created_at),
        "approved_by_name": names.get(standard.approved_by),
        "approved_at": utc_iso(standard.approved_at) if standard.approved_at else None,
        "cancelled_by_name": names.get(standard.cancelled_by),
        "cancelled_at": utc_iso(standard.cancelled_at) if standard.cancelled_at else None,
        "cancellation_reason": standard.cancellation_reason,
    }


def lookups(db: Session, standards: list[PortionStandard]):
    menus = {m.id: m for m in db.query(Menu).filter(Menu.id.in_({s.menu_id for s in standards} or {0}))}
    items = {i.id: i for i in db.query(Item).filter(Item.id.in_({s.item_id for s in standards} or {0}))}
    sessions = dict(db.query(MealSession.id, MealSession.name).filter(
        MealSession.id.in_({m.meal_session_id for m in menus.values()} or {0})))
    names = names_of(db, [u for s in standards for u in (s.created_by, s.approved_by, s.cancelled_by)])
    return menus, items, sessions, names


def history_of(db: Session, user: User, entity: str, entity_id: int) -> list[dict]:
    rows = (db.query(AuditLog).filter(AuditLog.campus_id == user.campus_id, AuditLog.entity_type == entity,
                                      AuditLog.entity_id == entity_id).order_by(AuditLog.id).all())
    names = names_of(db, [r.user_id for r in rows])
    return [{"id": r.id, "action": r.action, "user_name": names.get(r.user_id),
             "created_at": utc_iso(r.created_at), "details": r.details} for r in rows]


def standard_detail(db: Session, user: User, standard: PortionStandard) -> dict:
    today = campus_today()
    units = Units(db, user.campus_id)
    versions = (db.query(PortionStandard)
                .filter(PortionStandard.campus_id == user.campus_id, PortionStandard.menu_id == standard.menu_id,
                        PortionStandard.item_id == standard.item_id)
                .all())
    approved = [v for v in versions if v.status == "APPROVED"]
    menus, items, sessions, names = lookups(db, versions)
    order = sorted(versions, key=lambda v: (v.status != "DRAFT", -(v.version_no or 0), -v.id))
    basis = (db.query(PortionStandardBasis, MealRecord)
             .join(MealRecord, MealRecord.id == PortionStandardBasis.meal_record_id)
             .filter(PortionStandardBasis.standard_id == standard.id).order_by(MealRecord.meal_date).all())
    basis_sessions = dict(db.query(MealSession.id, MealSession.name).filter(
        MealSession.id.in_({r.meal_session_id for _b, r in basis} or {0})))
    total_used = sum((Decimal(str(b.quantity_used)) for b, _r in basis), ZERO)
    total_people = sum(b.people_served for b, _r in basis)
    return {
        **standard_row(standard, standard_state(standard, approved, today), menus, items, sessions, units, names),
        "today": today.isoformat(),
        "approval_problems": standard_problems(db, user, standard, units),
        "versions": [standard_row(v, standard_state(v, approved, today), menus, items, sessions, units, names)
                     for v in order],
        "basis": [{
            "meal_record_id": r.id, "meal_date": r.meal_date.isoformat(),
            "meal_session_name": basis_sessions.get(r.meal_session_id),
            "quantity_used": quantity_text(b.quantity_used), "unit_symbol": units.symbol(b.unit_id),
            "people_served": b.people_served,
        } for b, r in basis],
        "basis_totals": None if not basis else {
            "quantity_used": quantity_text(total_used), "people_served": total_people,
            "per_person": fine_text(total_used / total_people),
            "unit_symbol": units.symbol(basis[0][0].unit_id),
        },
        "history": history_of(db, user, STANDARD_ENTITY, standard.id),
    }


# ---------- suggestions from closed meal records (PLAN03) ----------

def suggestion(db: Session, user: User, menu: Menu, item: Item, record_ids: list[int], units: Units,
               unit_id: int | None) -> dict:
    """Total net usage ÷ total actual people served over the selected
    records. Only CLOSED records with actual counts, people served and a net
    usage of the item recorded in its standard unit are used; the others are
    listed with the reason."""
    records = {r.id: r for r in db.query(MealRecord).filter(
        MealRecord.id.in_(record_ids), MealRecord.campus_id == user.campus_id)}
    missing = [i for i in record_ids if i not in records]
    if missing:
        raise HTTPException(status_code=422, detail=f"Meal record(s) not found: {', '.join(f'#{i}' for i in missing)}.")
    base_symbol = units.symbol(item.standard_unit_id)
    sessions = dict(db.query(MealSession.id, MealSession.name).filter(
        MealSession.id.in_({r.meal_session_id for r in records.values()} or {0})))
    rows, used_total, people_total = [], ZERO, 0
    for record in sorted(records.values(), key=lambda r: (r.meal_date, r.id)):
        people = None if record.actual_students is None else (
            record.actual_students + record.actual_staff + record.actual_guests)
        usage = (record.closed_usage or {}).get(str(item.id)) if record.status == "CLOSED" else None
        used = Decimal(usage["net_quantity"]) if usage else None
        reason = None
        if record.status != "CLOSED":
            reason = "Not closed" if record.status == "OPEN" else "Cancelled"
        elif not people:
            reason = "No people served were recorded"
        elif usage is None:
            reason = f"No net usage of {item.name} at closing"
        elif usage.get("unit_symbol") != base_symbol:
            reason = f"Usage recorded in {usage.get('unit_symbol')}, not {base_symbol}"
        elif used <= 0:
            reason = f"No net usage of {item.name} at closing"
        if reason is None:
            used_total += used
            people_total += people
        rows.append({"meal_record_id": record.id, "meal_date": record.meal_date.isoformat(),
                     "meal_session_name": sessions.get(record.meal_session_id), "status": record.status,
                     "people_served": people, "quantity_used": quantity_text(used) if used is not None else None,
                     "included": reason is None, "excluded_reason": reason})
    per_person = used_total / people_total if people_total else None
    result = {
        "menu_id": menu.id, "item_id": item.id, "item_name": item.name, "base_unit_symbol": base_symbol,
        "records": rows, "included_count": sum(1 for r in rows if r["included"]),
        "total_quantity_used": quantity_text(used_total), "total_people_served": people_total,
        "per_person_in_base_unit": fine_text(per_person),
        "unit_id": None, "unit_symbol": None, "per_person_in_unit": None, "suggested_quantity_per_person": None,
    }
    if per_person is not None and unit_id is not None:
        unit, factor = units.check(item, unit_id)  # factor: unit → base
        in_unit = per_person / factor
        result.update({"unit_id": unit.id, "unit_symbol": unit.symbol, "per_person_in_unit": fine_text(in_unit),
                       "suggested_quantity_per_person": quantity_text(in_unit)})
    return result


# ============================================================
# ENDPOINTS — ITEM KIND (6-8)
# ============================================================

def refuse_kind_change(db: Session, item: Item, kind: str) -> None:
    """Stage 8a (P8-5): outsourced food never enters raw-ingredient stock,
    so an item with stock movements (or on a draft goods receipt, kitchen
    issue or count) is not classified OUTSOURCED; and an item on outsourced
    orders keeps that kind. The item row is locked by the caller, as every
    stock posting locks it, so the check cannot race a posting."""
    from app.models.outsourced import OutsourcedOrderLine
    from app.models.purchases import GoodsReceipt, GoodsReceiptItem, PurchaseItem, StockMovement
    from app.models.stock import KitchenIssue, KitchenIssueItem, StockCountItem, StockOpening

    if kind == "OUTSOURCED":
        if db.query(StockMovement.id).filter(StockMovement.item_id == item.id).first():
            raise HTTPException(status_code=409, detail=(
                f"{item.name} has raw-ingredient stock movements, so it cannot be classified as outsourced food: "
                "outsourced food never enters stock and the ledger must stay explainable. Create a separate item "
                "for the outsourced dish."))
        drafts = []
        if (db.query(GoodsReceiptItem.id).join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptItem.receipt_id)
                .join(PurchaseItem, PurchaseItem.id == GoodsReceiptItem.purchase_item_id)
                .filter(PurchaseItem.item_id == item.id, GoodsReceipt.status == "DRAFT").first()):
            drafts.append("a draft goods receipt")
        if (db.query(KitchenIssueItem.id).join(KitchenIssue, KitchenIssue.id == KitchenIssueItem.issue_id)
                .filter(KitchenIssueItem.item_id == item.id, KitchenIssue.status == "DRAFT").first()):
            drafts.append("a draft kitchen issue")
        if db.query(StockOpening.id).filter(StockOpening.item_id == item.id).first():
            drafts.append("an opening stock entry")
        if db.query(StockCountItem.id).filter(StockCountItem.item_id == item.id).first():
            drafts.append("a stock count")
        if drafts:
            raise HTTPException(status_code=409, detail=(
                f"{item.name} is on {' and '.join(drafts)}, so it cannot be classified as outsourced food. "
                "Cancel those first, or create a separate item for the outsourced dish."))
    elif item.item_kind == "OUTSOURCED":
        if db.query(OutsourcedOrderLine.id).filter(OutsourcedOrderLine.item_id == item.id).first():
            raise HTTPException(status_code=409, detail=(
                f"{item.name} is on outsourced orders, so it stays classified as outsourced food."))


@items_router.put("/{item_id}/kind")
def set_item_kind(item_id: int, payload: KindInput, db: Session = Depends(get_db), user: User = Depends(managers)):
    """ADMIN or KITCHEN_MANAGER only, by role: no inventory.* grant
    classifies an item. The kind can change but not be cleared; approved
    standards and plan lines keep the kind they were approved with."""
    item = (db.query(Item).filter(Item.id == item_id, Item.campus_id == user.campus_id)
            .with_for_update(key_share=True).first())
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    if not item.is_active:
        raise HTTPException(status_code=409, detail="Inactive records cannot be edited.")
    if item.item_kind != payload.item_kind:
        refuse_kind_change(db, item, payload.item_kind)
        before = item.item_kind
        item.item_kind = payload.item_kind
        record_audit(db, user, "SET_KIND", ITEM_ENTITY, item.id, {"before": {"item_kind": before},
                                                                 "after": {"item_kind": payload.item_kind}})
        db.commit()
        db.refresh(item)
    return {"id": item.id, "name": item.name, "item_kind": item.item_kind}


# ============================================================
# ENDPOINTS — PORTION STANDARDS
# ============================================================

@standards_router.get("/options")
def standard_options(db: Session = Depends(get_db), user: User = Depends(planner("portion_standard.read"))):
    units = Units(db, user.campus_id)
    sessions = dict(db.query(MealSession.id, MealSession.name).filter(MealSession.campus_id == user.campus_id))
    items = db.query(Item).filter(Item.campus_id == user.campus_id, Item.is_active.is_(True)).order_by(func.lower(Item.name)).all()
    return {
        "today": campus_today().isoformat(),
        "menus": [{"id": m.id, "name": m.name, "meal_session_id": m.meal_session_id,
                   "meal_session_name": sessions.get(m.meal_session_id)}
                  for m in db.query(Menu).filter(Menu.campus_id == user.campus_id, Menu.is_active.is_(True))
                  .order_by(func.lower(Menu.name))],
        "items": [{"id": i.id, "name": i.name, "item_kind": i.item_kind, "base_unit_id": i.standard_unit_id,
                   "base_unit_symbol": units.symbol(i.standard_unit_id), "unit_choices": units.choices(i)}
                  for i in items],
    }


@standards_router.get("")
def list_standards(
    menu_id: int | None = Query(default=None, gt=0),
    item_id: int | None = Query(default=None, gt=0),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(DRAFT|APPROVED|CANCELLED)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    user: User = Depends(planner("portion_standard.read")),
):
    query = db.query(PortionStandard).filter(PortionStandard.campus_id == user.campus_id)
    if menu_id:
        query = query.filter(PortionStandard.menu_id == menu_id)
    if item_id:
        query = query.filter(PortionStandard.item_id == item_id)
    counts = dict(query.with_entities(PortionStandard.status, func.count(PortionStandard.id))
                  .group_by(PortionStandard.status))
    if status_filter:
        query = query.filter(PortionStandard.status == status_filter)
    total = query.count()
    rows = (query.order_by(PortionStandard.menu_id, PortionStandard.item_id,
                           PortionStandard.status != "DRAFT", PortionStandard.version_no.desc(), PortionStandard.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    approved: dict[tuple, list] = {}
    for s in db.query(PortionStandard).filter(
            PortionStandard.campus_id == user.campus_id, PortionStandard.status == "APPROVED",
            PortionStandard.menu_id.in_({r.menu_id for r in rows} or {0})):
        approved.setdefault((s.menu_id, s.item_id), []).append(s)
    today = campus_today()
    units = Units(db, user.campus_id)
    menus, items, sessions, names = lookups(db, rows)
    return {
        "today": today.isoformat(),
        "items": [standard_row(s, standard_state(s, approved.get((s.menu_id, s.item_id), []), today),
                               menus, items, sessions, units, names) for s in rows],
        "status_counts": {k: counts.get(k, 0) for k in ("DRAFT", "APPROVED", "CANCELLED")},
        **page_meta(total, page, page_size),
    }


@standards_router.post("", status_code=201)
def create_standard(payload: StandardCreate, db: Session = Depends(get_db),
                    user: User = Depends(planner("portion_standard.create"))):
    menu = campus_menu(db, user, payload.menu_id)
    item = campus_item(db, user, payload.item_id)
    plannable_item(item, False)
    units = Units(db, user.campus_id)
    unit, _factor = units.check(item, payload.unit_id)
    check_effective_date(payload.effective_from)
    standard = PortionStandard(campus_id=user.campus_id, menu_id=menu.id, item_id=item.id,
                               quantity_per_person=quantity(payload.quantity_per_person), unit_id=unit.id,
                               effective_from=payload.effective_from, status="DRAFT", source="MANUAL",
                               notes=clean(payload.notes), created_by=user.id)
    db.add(standard)
    db.flush()
    record_audit(db, user, "CREATE", STANDARD_ENTITY, standard.id, standard_values(standard))
    db.commit()
    db.refresh(standard)
    return standard_detail(db, user, standard)


@standards_router.post("/copy-from-menu")
def copy_from_menu(payload: CopyInput, db: Session = Depends(get_db),
                   user: User = Depends(planner("portion_standard.create"))):
    """Draft standards from a menu's main items (6-2, S6-4). Nothing is
    approved; menu main items are not changed. Items that are inactive,
    outsourced, without an approved conversion, or already copied into a
    pending draft are skipped with the reason."""
    menu = campus_menu(db, user, payload.menu_id)
    check_effective_date(payload.effective_from)
    db.query(Menu).filter(Menu.id == menu.id).with_for_update(key_share=True).one()  # one copy at a time per menu
    units = Units(db, user.campus_id)
    created, skipped = [], []
    sources = db.query(MenuMainItem).filter(MenuMainItem.campus_id == user.campus_id,
                                            MenuMainItem.menu_id == menu.id).order_by(MenuMainItem.id).all()
    items = {i.id: i for i in db.query(Item).filter(Item.id.in_({s.item_id for s in sources} or {0}))}
    for source in sources:
        item = items[source.item_id]
        pending = db.query(PortionStandard.id).filter(
            PortionStandard.campus_id == user.campus_id, PortionStandard.status == "DRAFT",
            PortionStandard.copied_from_menu_main_item_id == source.id).scalar()
        reason = None
        if pending:
            reason = f"A draft copy already exists (#{pending})."
        else:
            try:
                plannable_item(item, False)
                units.check(item, source.unit_id)
            except HTTPException as exc:
                reason = str(exc.detail)
        if reason:
            skipped.append({"menu_main_item_id": source.id, "item_name": item.name, "reason": reason})
            continue
        standard = PortionStandard(campus_id=user.campus_id, menu_id=menu.id, item_id=item.id,
                                   quantity_per_person=quantity(source.quantity_per_person), unit_id=source.unit_id,
                                   effective_from=payload.effective_from, status="DRAFT", source="COPIED",
                                   copied_from_menu_main_item_id=source.id,
                                   notes=f"Copied from menu main item #{source.id}", created_by=user.id)
        db.add(standard)
        db.flush()
        record_audit(db, user, "CREATE", STANDARD_ENTITY, standard.id, standard_values(standard))
        created.append({"id": standard.id, "item_name": item.name,
                        "quantity_per_person": quantity_text(standard.quantity_per_person),
                        "unit_symbol": units.symbol(standard.unit_id)})
    db.commit()
    return {"menu_id": menu.id, "menu_name": menu.name, "created": created, "skipped": skipped,
            "note": "Copied standards are drafts. Each one needs approval by an Admin or Kitchen Manager."}


@standards_router.get("/suggestion/records")
def suggestion_records(
    item_id: int = Query(gt=0),
    meal_session_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    user: User = Depends(planner("portion_standard.create")),
):
    """Closed meal records that used the item (net usage at closing), most
    recent first, for the user to select (PLAN03)."""
    item = campus_item(db, user, item_id)
    query = db.query(MealRecord).filter(MealRecord.campus_id == user.campus_id, MealRecord.status == "CLOSED")
    if meal_session_id:
        query = query.filter(MealRecord.meal_session_id == meal_session_id)
    records = [r for r in query.order_by(MealRecord.meal_date.desc(), MealRecord.id.desc()).limit(500)
               if str(item.id) in (r.closed_usage or {})][:200]
    sessions = dict(db.query(MealSession.id, MealSession.name).filter(
        MealSession.id.in_({r.meal_session_id for r in records} or {0})))
    return {
        "item_id": item.id, "item_name": item.name,
        "session_notes": session_notes(db, user.campus_id, meal_session_id) if meal_session_id else [],
        "items": [{
            "id": r.id, "meal_date": r.meal_date.isoformat(), "meal_session_name": sessions.get(r.meal_session_id),
            "actual_total": None if r.actual_students is None else r.actual_students + r.actual_staff + r.actual_guests,
            "net_quantity": r.closed_usage[str(item.id)]["net_quantity"],
            "unit_symbol": r.closed_usage[str(item.id)].get("unit_symbol"),
        } for r in records],
    }


@standards_router.post("/suggestion/preview")
def suggestion_preview(payload: SuggestionInput, db: Session = Depends(get_db),
                       user: User = Depends(planner("portion_standard.create"))):
    menu = campus_menu(db, user, payload.menu_id)
    item = campus_item(db, user, payload.item_id)
    return suggestion(db, user, menu, item, payload.meal_record_ids, Units(db, user.campus_id), payload.unit_id)


@standards_router.post("/suggestion", status_code=201)
def save_suggestion(payload: SuggestionSave, db: Session = Depends(get_db),
                    user: User = Depends(planner("portion_standard.create"))):
    """Saves the suggestion as a DRAFT standard with its basis records; it is
    applied only after a responsible user approves it (PLAN03)."""
    menu = campus_menu(db, user, payload.menu_id)
    item = campus_item(db, user, payload.item_id)
    plannable_item(item, False)
    check_effective_date(payload.effective_from)
    units = Units(db, user.campus_id)
    result = suggestion(db, user, menu, item, payload.meal_record_ids, units, payload.unit_id)
    if not result["included_count"]:
        raise HTTPException(status_code=422, detail="None of the selected meal records can be used for a suggestion.")
    value = Decimal(result["suggested_quantity_per_person"])
    if value <= 0:
        raise HTTPException(status_code=422, detail=f"The suggestion rounds to 0 {result['unit_symbol']}; choose a smaller unit.")
    standard = PortionStandard(campus_id=user.campus_id, menu_id=menu.id, item_id=item.id, quantity_per_person=value,
                               unit_id=payload.unit_id, effective_from=payload.effective_from, status="DRAFT",
                               source="SUGGESTED", notes=clean(payload.notes), created_by=user.id)
    db.add(standard)
    db.flush()
    for row in result["records"]:
        if row["included"]:
            db.add(PortionStandardBasis(campus_id=user.campus_id, standard_id=standard.id,
                                        meal_record_id=row["meal_record_id"],
                                        quantity_used=Decimal(row["quantity_used"]), unit_id=item.standard_unit_id,
                                        people_served=row["people_served"]))
    record_audit(db, user, "CREATE", STANDARD_ENTITY, standard.id, {
        **standard_values(standard),
        "suggestion": {k: result[k] for k in ("total_quantity_used", "total_people_served",
                                              "per_person_in_base_unit", "per_person_in_unit")},
        "basis_meal_record_ids": [r["meal_record_id"] for r in result["records"] if r["included"]],
        "excluded": [{"meal_record_id": r["meal_record_id"], "reason": r["excluded_reason"]}
                     for r in result["records"] if not r["included"]],
    })
    db.commit()
    db.refresh(standard)
    return standard_detail(db, user, standard)


@standards_router.get("/{standard_id}")
def get_standard(standard_id: int, db: Session = Depends(get_db),
                 user: User = Depends(planner("portion_standard.read"))):
    standard = db.query(PortionStandard).filter(PortionStandard.id == standard_id,
                                                PortionStandard.campus_id == user.campus_id).first()
    if not standard:
        raise HTTPException(status_code=404, detail="Portion standard not found")
    return standard_detail(db, user, standard)


@standards_router.put("/{standard_id}")
def update_standard(standard_id: int, payload: StandardFields, db: Session = Depends(get_db),
                    user: User = Depends(planner("portion_standard.update"))):
    standard = lock_standard(db, user, standard_id)
    require_draft_standard(standard)
    item = campus_item(db, user, standard.item_id)
    plannable_item(item, False)
    unit, _factor = Units(db, user.campus_id).check(item, payload.unit_id)
    check_effective_date(payload.effective_from)
    before = standard_values(standard)
    standard.quantity_per_person = quantity(payload.quantity_per_person)
    standard.unit_id = unit.id
    standard.effective_from = payload.effective_from
    standard.notes = clean(payload.notes)
    standard.updated_at = datetime.now(timezone.utc)
    record_audit(db, user, "UPDATE", STANDARD_ENTITY, standard.id, {"before": before, "after": standard_values(standard)})
    db.commit()
    db.refresh(standard)
    return standard_detail(db, user, standard)


@standards_router.post("/{standard_id}/cancel")
def cancel_standard(standard_id: int, payload: Reason, db: Session = Depends(get_db),
                    user: User = Depends(planner("portion_standard.update"))):
    standard = lock_standard(db, user, standard_id)
    require_draft_standard(standard)
    now = datetime.now(timezone.utc)
    standard.status, standard.cancelled_by, standard.cancelled_at = "CANCELLED", user.id, now
    standard.cancellation_reason, standard.updated_at = payload.reason, now
    record_audit(db, user, "CANCEL", STANDARD_ENTITY, standard.id, {"reason": payload.reason})
    db.commit()
    db.refresh(standard)
    return standard_detail(db, user, standard)


@standards_router.post("/{standard_id}/approve")
def approve_standard(standard_id: int, db: Session = Depends(get_db), user: User = Depends(managers)):
    """ADMIN or KITCHEN_MANAGER (6-5). The draft gets the next version number
    for its menu and item and becomes final (S6-2)."""
    if not user_has_permission(db, user, "portion_standard.update"):
        raise HTTPException(status_code=403, detail="This permission has not been assigned to you.")
    standard = lock_standard(db, user, standard_id)
    require_draft_standard(standard)
    menu = campus_menu(db, user, standard.menu_id)
    item = campus_item(db, user, standard.item_id)
    plannable_item(item, True)
    Units(db, user.campus_id).check(item, standard.unit_id)
    check_effective_date(standard.effective_from)
    db.query(Menu).filter(Menu.id == menu.id).with_for_update(key_share=True).one()  # serialises version numbers
    latest = db.query(func.max(PortionStandard.version_no)).filter(
        PortionStandard.campus_id == user.campus_id, PortionStandard.menu_id == menu.id,
        PortionStandard.item_id == item.id).scalar() or 0
    now = datetime.now(timezone.utc)
    standard.status, standard.version_no = "APPROVED", latest + 1
    standard.approved_by, standard.approved_at, standard.item_kind = user.id, now, item.item_kind
    standard.updated_at = now
    record_audit(db, user, "APPROVE", STANDARD_ENTITY, standard.id, {
        **standard_values(standard), "version_no": standard.version_no, "item_kind": standard.item_kind})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Another version of this standard was approved at the same time. Try again.")
    db.refresh(standard)
    return standard_detail(db, user, standard)
