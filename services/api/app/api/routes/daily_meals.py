"""Daily meals (owner request 3 Dec 2026, migration a1f5c7e3b9d2, M7): the
simple daily meal log. Each row is a date, a meal session (Breakfast, Lunch,
Snacks, Dinner), a menu item and the headcount served.

Permissions reuse the meal codes: meal.read lists, meal.create records,
meal.update edits. ADMIN and KITCHEN_MANAGER hold them; STAFF only as an
Admin assigns. Deleting is ADMIN and KITCHEN_MANAGER only. Menu items are
offered from the Weekly Menu saved for that date and session. The campus
always comes from the session; every change is in the audit log.

The detailed meal records (/api/meal-records: expected and actual counts,
dishes, leftovers, open and closed status) are separate and unchanged.
"""

from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import require_any_permission, require_permission, require_roles
from app.api.routes.master_data import record_audit
from app.core.clock import campus_today, utc_iso
from app.db.session import get_db
from app.models.daily_menus import DailyMealRecord, DailyMenu
from app.models.user import User, UserRole

router = APIRouter(prefix="/api/daily-meals", tags=["Daily meals"])
ENTITY = "DAILY_MEAL_RECORD"
MealType = Literal["BREAKFAST", "LUNCH", "SNACK", "DINNER"]
ORDER = {"BREAKFAST": 0, "LUNCH": 1, "SNACK": 2, "DINNER": 3}
LABELS = {"BREAKFAST": "Breakfast", "LUNCH": "Lunch", "SNACK": "Snacks", "DINNER": "Dinner"}
managers = require_roles(UserRole.ADMIN, UserRole.KITCHEN_MANAGER)


class DailyMealIn(BaseModel):
    meal_date: date
    meal_type: MealType
    menu_item: str = Field(min_length=1, max_length=150)
    headcount: int = Field(ge=0, le=100000)

    @field_validator("menu_item")
    @classmethod
    def clean_item(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Choose the menu item.")
        return v


def check_date(value: date) -> None:
    if value > campus_today():
        raise HTTPException(status_code=422, detail="Meals can be recorded for today or earlier only.")


def out(r: DailyMealRecord) -> dict:
    return {"id": r.id, "meal_date": r.meal_date.isoformat(), "meal_type": r.meal_type, "menu_item": r.menu_item,
            "headcount": r.headcount, "created_at": utc_iso(r.created_at), "updated_at": utc_iso(r.updated_at)}


def clash(payload: DailyMealIn) -> HTTPException:
    return HTTPException(status_code=409, detail=(
        f"{payload.menu_item} is already recorded for {LABELS[payload.meal_type]} on "
        f"{payload.meal_date.strftime('%d %b %Y')}. Edit that entry instead."))


def taken(db: Session, campus_id: int, payload: DailyMealIn, except_id: int | None = None) -> None:
    query = db.query(DailyMealRecord.id).filter(
        DailyMealRecord.campus_id == campus_id, DailyMealRecord.meal_date == payload.meal_date,
        DailyMealRecord.meal_type == payload.meal_type)
    if except_id:
        query = query.filter(DailyMealRecord.id != except_id)
    if any(r.lower() == payload.menu_item.lower() for (r,) in query.with_entities(DailyMealRecord.menu_item)):
        raise clash(payload)


def record_for(db: Session, user: User, record_id: int) -> DailyMealRecord:
    record = db.query(DailyMealRecord).filter(DailyMealRecord.id == record_id,
                                              DailyMealRecord.campus_id == user.campus_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Meal entry not found")
    return record


@router.get("")
def list_daily_meals(date_from: date | None = None, date_to: date | None = None, meal_type: MealType | None = None,
                     page: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=200),
                     db: Session = Depends(get_db), user: User = Depends(require_permission("meal.read"))):
    query = db.query(DailyMealRecord).filter(DailyMealRecord.campus_id == user.campus_id)
    if date_from:
        query = query.filter(DailyMealRecord.meal_date >= date_from)
    if date_to:
        query = query.filter(DailyMealRecord.meal_date <= date_to)
    if meal_type:
        query = query.filter(DailyMealRecord.meal_type == meal_type)
    rows = query.all()
    rows.sort(key=lambda r: (-r.meal_date.toordinal(), ORDER[r.meal_type], r.menu_item.lower()))
    total = len(rows)
    page_rows = rows[(page - 1) * page_size: page * page_size]
    return {"items": [out(r) for r in page_rows], "total": total, "page": page, "page_size": page_size,
            "headcount_total": sum(r.headcount for r in rows), "today": campus_today().isoformat()}


@router.get("/menu-items")
def menu_items(meal_date: date, meal_type: MealType, db: Session = Depends(get_db),
               user: User = Depends(require_any_permission("meal.create", "meal.update"))):
    """The items of the Weekly Menu saved for this date and session, so the
    form does not need menu.read."""
    menu = db.query(DailyMenu).filter(DailyMenu.campus_id == user.campus_id, DailyMenu.menu_date == meal_date,
                                      DailyMenu.meal_type == meal_type).first()
    return {"items": list(menu.items) if menu else [], "has_menu": menu is not None}


@router.post("", status_code=201)
def create_daily_meal(payload: DailyMealIn, db: Session = Depends(get_db),
                      user: User = Depends(require_permission("meal.create"))):
    check_date(payload.meal_date)
    taken(db, user.campus_id, payload)
    now = datetime.now(timezone.utc)
    try:
        record = DailyMealRecord(campus_id=user.campus_id, meal_date=payload.meal_date, meal_type=payload.meal_type,
                                 menu_item=payload.menu_item, headcount=payload.headcount, created_by=user.id,
                                 created_at=now, updated_at=now)
        db.add(record)
        db.flush()
        record_audit(db, user, "CREATE", ENTITY, record.id, payload.model_dump(mode="json"))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise clash(payload) from None
    return out(record)


@router.put("/{record_id}")
def update_daily_meal(record_id: int, payload: DailyMealIn, db: Session = Depends(get_db),
                      user: User = Depends(require_permission("meal.update"))):
    check_date(payload.meal_date)
    record = record_for(db, user, record_id)
    taken(db, user.campus_id, payload, except_id=record.id)
    fields = ("meal_date", "meal_type", "menu_item", "headcount")
    before = {f: getattr(record, f) for f in fields}
    record.meal_date, record.meal_type = payload.meal_date, payload.meal_type
    record.menu_item, record.headcount = payload.menu_item, payload.headcount
    changes = {f: {"from": str(before[f]), "to": str(getattr(record, f))} for f in fields if before[f] != getattr(record, f)}
    if changes:
        record.updated_by, record.updated_at = user.id, datetime.now(timezone.utc)
        record_audit(db, user, "UPDATE", ENTITY, record.id, {"changes": changes})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise clash(payload) from None
    return out(record)


@router.delete("/{record_id}")
def delete_daily_meal(record_id: int, db: Session = Depends(get_db), user: User = Depends(managers)):
    record = record_for(db, user, record_id)
    record_audit(db, user, "DELETE", ENTITY, record.id, {"meal_date": record.meal_date.isoformat(),
                                                         "meal_type": record.meal_type, "menu_item": record.menu_item,
                                                         "headcount": record.headcount})
    db.delete(record)
    db.commit()
    return {"deleted": record_id}
