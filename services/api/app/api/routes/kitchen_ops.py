"""Staff roster, hygiene inspections, kitchen reports,
alerts and in-app notifications (migration d9f1b3a7c5e2, M5).

Who may use these: the staff roster, inspections, kitchen reports,
"check rules now" and the action history are ADMIN and KITCHEN_MANAGER only
(role-checked). Since migration f6b2d8e4a1c9 (M6), alerts, alert rules and
notifications use permission codes (alert.read/acknowledge/resolve,
alert_rule.read/create/update/delete, notification.read/update): ADMIN and
KITCHEN_MANAGER hold them all; STAFF only what an Admin assigns, and never
alert_rule.create/update/delete. Notifications are always the user's own. The campus
always comes from the session, never from the request.

Kitchen Managers manage operational alerts here; nothing in this module
changes a user account, a role or a permission grant. Recipients of alert
actions are chosen from existing campus users.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, user_has_permission
from app.api.routes.master_data import record_audit
from app.core.clock import campus_today, utc_iso
from app.core.email import is_email_configured
from app.db.session import get_db
from app.models.daily_menus import DailyMenu
from app.models.kitchen_ops import (
    CONDITIONS, SEVERITIES, Alert, AlertActionRun, AlertRule, HygieneInspection, KitchenStaff, Notification,
)
from app.models.master_data import Category, Item
from app.models.tasks import StaffTask
from app.models.user import User, UserRole
from app.services import alerts as alert_service

router = APIRouter(tags=["Kitchen operations"])

NOT_MIGRATED = "These screens need database migration d9f1b3a7c5e2, which is awaiting authorization."
MANAGERS = (UserRole.ADMIN, UserRole.KITCHEN_MANAGER)
PHONE = r"^[0-9+()\- ]{6,30}$"


def m5_ready(db: Session = Depends(get_db)) -> None:
    if not alert_service.alerts_ready(db):
        raise HTTPException(status_code=503, detail=NOT_MIGRATED)


def manager(_r: None = Depends(m5_ready), user: User = Depends(get_current_user)) -> User:
    if user.role not in MANAGERS or not user.campus_id:
        raise HTTPException(status_code=403, detail="You do not have permission to perform this action.")
    return user


def allowed(*codes: str):
    """A campus user holding any of `codes` (ADMIN holds all; KITCHEN_MANAGER
    its fixed set; STAFF only by an Admin's assignment). Since migration
    f6b2d8e4a1c9 (M6) alerts, alert rules and notifications use these codes."""

    def check(_r: None = Depends(m5_ready), user: User = Depends(get_current_user),
              db: Session = Depends(get_db)) -> User:
        if not user.campus_id or not any(user_has_permission(db, user, c) for c in codes):
            raise HTTPException(status_code=403, detail="You do not have permission to perform this action.")
        return user

    return check


def now() -> datetime:
    return datetime.now(timezone.utc)


def tidy(value: str | None, limit: int | None = None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return (value[:limit] if limit else value) or None


def page_of(query, page: int, page_size: int):
    total = query.count()
    return total, query.offset((page - 1) * page_size).limit(page_size).all()


# ============================================================
# STAFF ROSTER
# ============================================================

class StaffIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    position: str = Field(min_length=2, max_length=100)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=255)
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"

    @field_validator("full_name", "position")
    @classmethod
    def clean_text(cls, v):
        v = tidy(v)
        if not v or len(v) < 2:
            raise ValueError("Enter at least 2 characters.")
        return v

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, v):
        import re

        v = tidy(v)
        if v and not re.match(PHONE, v):
            raise ValueError("Use 6 to 30 digits, spaces, +, - or brackets.")
        return v

    @field_validator("email")
    @classmethod
    def clean_email(cls, v):
        v = tidy(v)
        if v and ("@" not in v or v.startswith("@") or v.endswith("@") or " " in v):
            raise ValueError("Enter a valid email address.")
        return v.lower() if v else None


def staff_out(s: KitchenStaff, last: dict | None = None) -> dict:
    inspection = (last or {}).get(s.id)
    return {"id": s.id, "full_name": s.full_name, "position": s.position, "phone": s.phone, "email": s.email,
            "status": s.status, "created_at": utc_iso(s.created_at), "updated_at": utc_iso(s.updated_at),
            "last_inspection": inspection}


def get_staff(db: Session, user: User, staff_id: int) -> KitchenStaff:
    staff = db.query(KitchenStaff).filter(KitchenStaff.id == staff_id, KitchenStaff.campus_id == user.campus_id,
                                          KitchenStaff.is_deleted.is_(False)).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff member not found")
    return staff


@router.get("/api/kitchen/staff")
def list_staff(q: str | None = Query(default=None, max_length=100),
               status: Literal["ACTIVE", "INACTIVE", "ALL"] = "ALL",
               page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
               db: Session = Depends(get_db), user: User = Depends(manager)):
    query = db.query(KitchenStaff).filter(KitchenStaff.campus_id == user.campus_id, KitchenStaff.is_deleted.is_(False))
    if status != "ALL":
        query = query.filter(KitchenStaff.status == status)
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter(or_(func.lower(KitchenStaff.full_name).like(like),
                                 func.lower(KitchenStaff.position).like(like), KitchenStaff.phone.like(like)))
    total, rows = page_of(query.order_by(KitchenStaff.status, func.lower(KitchenStaff.full_name)), page, page_size)
    latest = {}
    for i in (db.query(HygieneInspection).filter(HygieneInspection.campus_id == user.campus_id,
                                                 HygieneInspection.staff_id.in_([s.id for s in rows] or [0]))
              .order_by(HygieneInspection.inspection_date, HygieneInspection.id)):
        latest[i.staff_id] = {"date": i.inspection_date.isoformat(), "result": i.result, "score": i.score}
    counts = dict(db.query(KitchenStaff.status, func.count(KitchenStaff.id)).filter(
        KitchenStaff.campus_id == user.campus_id, KitchenStaff.is_deleted.is_(False)).group_by(KitchenStaff.status))
    return {"items": [staff_out(s, latest) for s in rows], "total": total, "page": page, "page_size": page_size,
            "counts": {"ACTIVE": counts.get("ACTIVE", 0), "INACTIVE": counts.get("INACTIVE", 0)}}


@router.post("/api/kitchen/staff", status_code=201)
def create_staff(payload: StaffIn, db: Session = Depends(get_db), user: User = Depends(manager)):
    staff = KitchenStaff(campus_id=user.campus_id, created_by=user.id, created_at=now(), updated_at=now(),
                         is_deleted=False, **payload.model_dump())
    db.add(staff)
    db.flush()
    record_audit(db, user, "CREATE", "KITCHEN_STAFF", staff.id, payload.model_dump())
    db.commit()
    return staff_out(staff)


@router.put("/api/kitchen/staff/{staff_id}")
def update_staff(staff_id: int, payload: StaffIn, db: Session = Depends(get_db), user: User = Depends(manager)):
    staff = get_staff(db, user, staff_id)
    before = {k: getattr(staff, k) for k in payload.model_dump()}
    for key, value in payload.model_dump().items():
        setattr(staff, key, value)
    staff.updated_at = now()
    record_audit(db, user, "UPDATE", "KITCHEN_STAFF", staff.id, {"before": before, "after": payload.model_dump()})
    db.commit()
    return staff_out(staff)


@router.delete("/api/kitchen/staff/{staff_id}")
def delete_staff(staff_id: int, db: Session = Depends(get_db), user: User = Depends(manager)):
    """Removes the person from the roster. Their inspections and alerts keep
    their name, so the row is hidden rather than erased."""
    staff = get_staff(db, user, staff_id)
    staff.is_deleted, staff.deleted_at, staff.status, staff.updated_at = True, now(), "INACTIVE", now()
    for rule in db.query(AlertRule).filter(AlertRule.campus_id == user.campus_id, AlertRule.staff_id == staff.id,
                                           AlertRule.is_enabled.is_(True)):
        rule.is_enabled, rule.updated_at, rule.updated_by = False, now(), user.id
    record_audit(db, user, "DELETE", "KITCHEN_STAFF", staff.id, {"full_name": staff.full_name})
    db.commit()
    return {"deleted": staff_id}


# ============================================================
# HYGIENE INSPECTIONS
# ============================================================

class InspectionIn(BaseModel):
    staff_id: int = Field(gt=0)
    inspection_date: date
    result: Literal["PASS", "FAIL"]
    score: int | None = Field(default=None, ge=0, le=100)
    notes: str | None = Field(default=None, max_length=1000)


def inspection_out(i: HygieneInspection, names: dict) -> dict:
    return {"id": i.id, "staff_id": i.staff_id, "staff_name": names.get(("s", i.staff_id)),
            "inspection_date": i.inspection_date.isoformat(), "result": i.result, "score": i.score, "notes": i.notes,
            "inspected_by": names.get(("u", i.inspected_by)), "created_at": utc_iso(i.created_at)}


def names_for(db: Session, inspections) -> dict:
    out = {("s", i): n for i, n in db.query(KitchenStaff.id, KitchenStaff.full_name).filter(
        KitchenStaff.id.in_({x.staff_id for x in inspections} or {0}))}
    out.update({("u", i): n for i, n in db.query(User.id, User.full_name).filter(
        User.id.in_({x.inspected_by for x in inspections} or {0}))})
    return out


@router.get("/api/kitchen/inspections")
def list_inspections(staff_id: int | None = Query(default=None, gt=0), result: Literal["PASS", "FAIL"] | None = None,
                     date_from: date | None = None, date_to: date | None = None,
                     page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
                     db: Session = Depends(get_db), user: User = Depends(manager)):
    query = db.query(HygieneInspection).filter(HygieneInspection.campus_id == user.campus_id)
    if staff_id:
        query = query.filter(HygieneInspection.staff_id == staff_id)
    if result:
        query = query.filter(HygieneInspection.result == result)
    if date_from:
        query = query.filter(HygieneInspection.inspection_date >= date_from)
    if date_to:
        query = query.filter(HygieneInspection.inspection_date <= date_to)
    total, rows = page_of(query.order_by(HygieneInspection.inspection_date.desc(), HygieneInspection.id.desc()),
                          page, page_size)
    names = names_for(db, rows)
    return {"items": [inspection_out(i, names) for i in rows], "total": total, "page": page, "page_size": page_size}


@router.post("/api/kitchen/inspections", status_code=201)
def create_inspection(payload: InspectionIn, db: Session = Depends(get_db), user: User = Depends(manager)):
    staff = get_staff(db, user, payload.staff_id)
    if payload.inspection_date > campus_today():
        raise HTTPException(status_code=422, detail="The inspection date cannot be in the future.")
    inspection = HygieneInspection(campus_id=user.campus_id, staff_id=staff.id, inspection_date=payload.inspection_date,
                                   result=payload.result, score=payload.score, notes=tidy(payload.notes, 1000),
                                   inspected_by=user.id, created_at=now())
    db.add(inspection)
    db.flush()
    record_audit(db, user, "CREATE", "HYGIENE_INSPECTION", inspection.id, payload.model_dump(mode="json"))
    db.commit()
    alert_service.evaluate_after_change(db, user.campus_id, "hygiene")
    return inspection_out(inspection, names_for(db, [inspection]))


# ============================================================
# KITCHEN REPORTS
# ============================================================

def month_bounds(month: str | None) -> tuple[date, date]:
    today = campus_today()
    if month:
        try:
            start = datetime.strptime(month, "%Y-%m").date()
        except ValueError:
            raise HTTPException(status_code=422, detail="Use a month like 2026-11.") from None
    else:
        start = today.replace(day=1)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return start, end


@router.get("/api/kitchen/reports")
def kitchen_report(month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                   db: Session = Depends(get_db), user: User = Depends(manager)):
    campus = user.campus_id
    start, end = month_bounds(month)
    today = campus_today()
    menus_active = db.query(func.count(DailyMenu.id)).filter(DailyMenu.campus_id == campus,
                                                            DailyMenu.menu_date >= today).scalar() or 0
    menus_total = db.query(func.count(DailyMenu.id)).filter(DailyMenu.campus_id == campus).scalar() or 0
    staff_active = db.query(func.count(KitchenStaff.id)).filter(
        KitchenStaff.campus_id == campus, KitchenStaff.is_deleted.is_(False), KitchenStaff.status == "ACTIVE").scalar() or 0

    def compliance(a: date, b: date) -> dict:
        rows = dict(db.query(HygieneInspection.result, func.count(HygieneInspection.id)).filter(
            HygieneInspection.campus_id == campus, HygieneInspection.inspection_date >= a,
            HygieneInspection.inspection_date <= b).group_by(HygieneInspection.result))
        passed, failed = rows.get("PASS", 0), rows.get("FAIL", 0)
        count = passed + failed
        return {"inspections": count, "passed": passed, "failed": failed,
                "compliance_percent": round(passed * 100 / count, 1) if count else None}

    trend = []
    cursor = start
    for _ in range(6):
        a, b = month_bounds(cursor.strftime("%Y-%m"))
        trend.append({"month": a.strftime("%Y-%m"), **compliance(a, b)})
        cursor = (a - timedelta(days=1)).replace(day=1)
    staff_names = dict(db.query(KitchenStaff.id, KitchenStaff.full_name).filter(KitchenStaff.campus_id == campus))
    failed_recent = [{"id": i.id, "staff_name": staff_names.get(i.staff_id), "date": i.inspection_date.isoformat(),
                      "score": i.score, "notes": i.notes}
                     for i in db.query(HygieneInspection).filter(
                         HygieneInspection.campus_id == campus, HygieneInspection.result == "FAIL",
                         HygieneInspection.inspection_date >= start, HygieneInspection.inspection_date <= end)
                     .order_by(HygieneInspection.inspection_date.desc()).limit(5)]

    menus = [{"id": m.id, "meal_type": m.meal_type, "menu_date": m.menu_date.isoformat(), "items": m.items[:4],
              "item_count": len(m.items), "updated_at": utc_iso(m.updated_at)}
             for m in db.query(DailyMenu).filter(DailyMenu.campus_id == campus)
             .order_by(DailyMenu.updated_at.desc(), DailyMenu.id.desc()).limit(6)]
    activity = []
    for i in db.query(HygieneInspection).filter(HygieneInspection.campus_id == campus).order_by(
            HygieneInspection.created_at.desc()).limit(5):
        activity.append({"kind": "inspection", "at": utc_iso(i.created_at),
                         "text": f"Hygiene inspection {'passed' if i.result == 'PASS' else 'failed'}: "
                                 f"{staff_names.get(i.staff_id, 'staff member')}"})
    for a in db.query(Alert).filter(Alert.campus_id == campus).order_by(Alert.triggered_at.desc()).limit(5):
        activity.append({"kind": "alert", "at": utc_iso(a.triggered_at), "text": a.title, "severity": a.severity,
                         "status": a.status})
    for t in db.query(StaffTask).filter(StaffTask.campus_id == campus, StaffTask.status == "DONE",
                                        StaffTask.completed_at.isnot(None)).order_by(StaffTask.completed_at.desc()).limit(5):
        activity.append({"kind": "task", "at": utc_iso(t.completed_at), "text": f"Task completed: {t.title}"})
    activity.sort(key=lambda x: x["at"] or "", reverse=True)
    return {
        "month": start.strftime("%Y-%m"),
        "overview": {"menus_active": menus_active, "menus_total": menus_total, "active_staff": staff_active},
        "hygiene": {**compliance(start, end), "trend": list(reversed(trend)), "failed_recent": failed_recent},
        "recent": {"menus": menus, "activity": activity[:8]},
    }


# ============================================================
# ALERT RULES
# ============================================================

class RuleIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=1000)
    condition_type: Literal["HYGIENE_FAIL", "LOW_STOCK", "OUT_OF_STOCK", "NEAR_EXPIRY", "TASK_OVERDUE", "WASTE_LIMIT"]
    threshold: Decimal | None = Field(default=None, ge=0, max_digits=15, decimal_places=3)
    period_days: int | None = Field(default=None, ge=1, le=90)
    waste_measure: Literal["COST", "QUANTITY"] | None = None
    item_id: int | None = Field(default=None, gt=0)
    category_id: int | None = Field(default=None, gt=0)
    staff_id: int | None = Field(default=None, gt=0)
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] = "MEDIUM"
    is_enabled: bool = True
    send_email: bool = False
    notify_managers: bool = True
    notify_in_app: bool = True
    recipient_user_ids: list[int] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def fit_condition(self):
        c = self.condition_type
        self.name = tidy(self.name) or ""
        if len(self.name) < 2:
            raise ValueError("Enter a rule name.")
        self.description = tidy(self.description, 1000)
        if c in ("LOW_STOCK", "OUT_OF_STOCK", "NEAR_EXPIRY", "WASTE_LIMIT"):
            self.staff_id = None
        if c == "HYGIENE_FAIL":
            self.item_id = self.category_id = None
            self.threshold = None
        if c == "TASK_OVERDUE":
            self.item_id = self.category_id = self.staff_id = None
        if c == "OUT_OF_STOCK":
            self.threshold = None
        if c in ("NEAR_EXPIRY", "TASK_OVERDUE") and self.threshold is not None:
            if self.threshold != self.threshold.to_integral_value():
                raise ValueError("Enter a whole number of days.")
            if self.threshold > 365:
                raise ValueError("Use at most 365 days.")
        if c == "WASTE_LIMIT" and self.threshold is not None and self.threshold <= 0:
            raise ValueError("Set a waste limit above 0.")
        if self.item_id and self.category_id:
            self.category_id = None             # the item is the narrower scope
        if c == "WASTE_LIMIT":
            self.waste_measure = self.waste_measure or "COST"
            if self.threshold is None:
                raise ValueError("Set the waste limit.")
            if self.waste_measure == "QUANTITY" and not self.item_id:
                raise ValueError("A quantity limit needs one item (quantities of different items cannot be added).")
        else:
            self.waste_measure = None
        if c not in ("WASTE_LIMIT", "HYGIENE_FAIL"):
            self.period_days = None
        if self.send_email and not self.recipient_user_ids:
            raise ValueError("Choose who receives the email, or switch email off.")
        if self.notify_in_app and not self.recipient_user_ids and not self.notify_managers:
            raise ValueError("Choose at least one recipient, or notify the Kitchen Managers.")
        self.recipient_user_ids = sorted(set(self.recipient_user_ids))
        return self


def rule_out(r: AlertRule, names: dict) -> dict:
    return {"id": r.id, "name": r.name, "description": r.description, "condition_type": r.condition_type,
            "condition_label": alert_service.CONDITION_LABELS[r.condition_type],
            "threshold": format(r.threshold.normalize(), "f") if r.threshold is not None else None,
            "period_days": r.period_days, "waste_measure": r.waste_measure,
            "item_id": r.item_id, "item_name": names.get(("i", r.item_id)),
            "category_id": r.category_id, "category_name": names.get(("c", r.category_id)),
            "staff_id": r.staff_id, "staff_name": names.get(("s", r.staff_id)),
            "severity": r.severity, "is_enabled": r.is_enabled, "send_email": r.send_email,
            "notify_managers": r.notify_managers, "notify_in_app": r.notify_in_app,
            "recipient_user_ids": r.recipient_user_ids or [],
            "recipients": [names.get(("u", u)) for u in (r.recipient_user_ids or []) if names.get(("u", u))],
            "created_by": names.get(("u", r.created_by)), "updated_by": names.get(("u", r.updated_by)),
            "created_at": utc_iso(r.created_at), "updated_at": utc_iso(r.updated_at),
            "last_evaluated_at": utc_iso(r.last_evaluated_at) if r.last_evaluated_at else None,
            "open_alerts": names.get(("open", r.id), 0)}


def rule_names(db: Session, campus: int, rules) -> dict:
    out = {}
    out.update({("i", i): n for i, n in db.query(Item.id, Item.name).filter(Item.campus_id == campus)})
    out.update({("c", i): n for i, n in db.query(Category.id, Category.name).filter(Category.campus_id == campus)})
    out.update({("s", i): n for i, n in db.query(KitchenStaff.id, KitchenStaff.full_name).filter(KitchenStaff.campus_id == campus)})
    out.update({("u", i): n for i, n in db.query(User.id, User.full_name).filter(User.campus_id == campus)})
    out.update({("open", r): n for r, n in db.query(Alert.rule_id, func.count(Alert.id)).filter(
        Alert.campus_id == campus, Alert.status != "RESOLVED").group_by(Alert.rule_id)})
    return out


def check_rule_refs(db: Session, user: User, payload: RuleIn) -> None:
    campus = user.campus_id
    if payload.item_id and not db.query(Item.id).filter(Item.id == payload.item_id, Item.campus_id == campus,
                                                       Item.is_active.is_(True)).first():
        raise HTTPException(status_code=422, detail="Choose an active item of this campus.")
    if payload.category_id and not db.query(Category.id).filter(Category.id == payload.category_id,
                                                                Category.campus_id == campus).first():
        raise HTTPException(status_code=422, detail="Choose a category of this campus.")
    if payload.staff_id and not db.query(KitchenStaff.id).filter(
            KitchenStaff.id == payload.staff_id, KitchenStaff.campus_id == campus, KitchenStaff.is_deleted.is_(False)).first():
        raise HTTPException(status_code=422, detail="Choose a staff member of this campus.")
    if payload.recipient_user_ids:
        found = {i for (i,) in db.query(User.id).filter(User.id.in_(payload.recipient_user_ids), User.campus_id == campus,
                                                       User.is_active.is_(True))}
        if found != set(payload.recipient_user_ids):
            raise HTTPException(status_code=422, detail="Recipients must be active users of this campus.")


def get_rule(db: Session, user: User, rule_id: int) -> AlertRule:
    rule = db.query(AlertRule).filter(AlertRule.id == rule_id, AlertRule.campus_id == user.campus_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Alert rule not found")
    if rule.condition_type == "CUSTOM":
        raise HTTPException(status_code=409, detail="This is an automation rule; change it in the rule builder.")
    return rule


@router.get("/api/alerts/options")
def alert_options(db: Session = Depends(get_db), user: User = Depends(allowed("alert_rule.create", "alert_rule.update"))):
    campus = user.campus_id
    return {
        "conditions": [{"value": c, "label": alert_service.CONDITION_LABELS[c]} for c in CONDITIONS if c != "CUSTOM"],
        # Classic rules keep their four severities; INFO is for automation rules.
        "severities": [s for s in SEVERITIES if s != "INFO"],
        "items": [{"id": i, "name": n} for i, n in db.query(Item.id, Item.name).filter(
            Item.campus_id == campus, Item.is_active.is_(True)).order_by(func.lower(Item.name))],
        "categories": [{"id": i, "name": n} for i, n in db.query(Category.id, Category.name).filter(
            Category.campus_id == campus).order_by(func.lower(Category.name))],
        "staff": [{"id": i, "name": n} for i, n in db.query(KitchenStaff.id, KitchenStaff.full_name).filter(
            KitchenStaff.campus_id == campus, KitchenStaff.is_deleted.is_(False)).order_by(func.lower(KitchenStaff.full_name))],
        "users": [{"id": u.id, "name": u.full_name, "role": u.role.value, "has_email": bool(u.email)}
                  for u in db.query(User).filter(User.campus_id == campus, User.is_active.is_(True))
                  .order_by(User.role, func.lower(User.full_name))],
        "email_configured": is_email_configured(),
    }


@router.get("/api/alerts/rules")
def list_rules(db: Session = Depends(get_db), user: User = Depends(allowed("alert_rule.read"))):
    # Automation rules (CUSTOM) have their own API: /api/automation/rules.
    rules = db.query(AlertRule).filter(AlertRule.campus_id == user.campus_id,
                                       AlertRule.condition_type != "CUSTOM").order_by(
        AlertRule.is_enabled.desc(), func.lower(AlertRule.name)).all()
    names = rule_names(db, user.campus_id, rules)
    return {"items": [rule_out(r, names) for r in rules]}


@router.post("/api/alerts/rules", status_code=201)
def create_rule(payload: RuleIn, db: Session = Depends(get_db), user: User = Depends(allowed("alert_rule.create"))):
    check_rule_refs(db, user, payload)
    rule = AlertRule(campus_id=user.campus_id, created_by=user.id, created_at=now(), updated_at=now(),
                     **payload.model_dump())
    db.add(rule)
    db.flush()
    record_audit(db, user, "CREATE", "ALERT_RULE", rule.id, payload.model_dump(mode="json"))
    db.commit()
    if rule.is_enabled:
        alert_service.evaluate_safely(db, user.campus_id, [rule.condition_type])
    return rule_out(db.get(AlertRule, rule.id), rule_names(db, user.campus_id, [rule]))


@router.put("/api/alerts/rules/{rule_id}")
def update_rule(rule_id: int, payload: RuleIn, db: Session = Depends(get_db), user: User = Depends(allowed("alert_rule.update"))):
    rule = get_rule(db, user, rule_id)
    check_rule_refs(db, user, payload)
    before = {k: (str(v) if isinstance(v, Decimal) else v) for k, v in
              ((k, getattr(rule, k)) for k in payload.model_dump())}
    for key, value in payload.model_dump().items():
        setattr(rule, key, value)
    rule.updated_at, rule.updated_by = now(), user.id
    record_audit(db, user, "UPDATE", "ALERT_RULE", rule.id, {"before": before, "after": payload.model_dump(mode="json")})
    db.commit()
    if rule.is_enabled:
        alert_service.evaluate_safely(db, user.campus_id, [rule.condition_type])
    return rule_out(db.get(AlertRule, rule.id), rule_names(db, user.campus_id, [rule]))


class EnabledIn(BaseModel):
    is_enabled: bool


@router.patch("/api/alerts/rules/{rule_id}/enabled")
def set_rule_enabled(rule_id: int, payload: EnabledIn, db: Session = Depends(get_db),
                     user: User = Depends(allowed("alert_rule.update"))):
    rule = get_rule(db, user, rule_id)
    rule.is_enabled, rule.updated_at, rule.updated_by = payload.is_enabled, now(), user.id
    record_audit(db, user, "UPDATE", "ALERT_RULE", rule.id, {"is_enabled": payload.is_enabled})
    db.commit()
    if rule.is_enabled:
        alert_service.evaluate_safely(db, user.campus_id, [rule.condition_type])
    return rule_out(db.get(AlertRule, rule.id), rule_names(db, user.campus_id, [rule]))


@router.delete("/api/alerts/rules/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(allowed("alert_rule.delete"))):
    """Deletes a rule that has never raised an alert. A rule with alerts keeps
    their history: disable it instead."""
    rule = get_rule(db, user, rule_id)
    if db.query(Alert.id).filter(Alert.rule_id == rule.id).first():
        raise HTTPException(status_code=409, detail="This rule has raised alerts, so it is kept for their history. "
                                                    "Disable it instead.")
    record_audit(db, user, "DELETE", "ALERT_RULE", rule.id, {"name": rule.name, "condition_type": rule.condition_type})
    db.delete(rule)
    db.commit()
    return {"deleted": rule_id}


# ============================================================
# ALERTS
# ============================================================

def alert_out(a: Alert, names: dict) -> dict:
    return {"id": a.id, "rule_id": a.rule_id, "rule_name": names.get(("r", a.rule_id)), "title": a.title,
            "message": a.message, "severity": a.severity, "status": a.status, "context": a.context or {},
            "triggered_at": utc_iso(a.triggered_at),
            "acknowledged_by": names.get(("u", a.acknowledged_by)),
            "acknowledged_at": utc_iso(a.acknowledged_at) if a.acknowledged_at else None,
            "resolved_by": names.get(("u", a.resolved_by)),
            "resolved_at": utc_iso(a.resolved_at) if a.resolved_at else None,
            "resolution_note": a.resolution_note,
            "dismissed_by": names.get(("u", a.dismissed_by)),
            "dismissed_at": utc_iso(a.dismissed_at) if a.dismissed_at else None,
            "recovered_at": utc_iso(a.recovered_at) if a.recovered_at else None,
            "escalation_level": a.escalation_level or 0, "requires_ack": bool(a.requires_ack), "task_id": a.task_id,
            "actions": names.get(("runs", a.id), [])}


def alert_names(db: Session, campus: int, alerts) -> dict:
    out = {("r", i): n for i, n in db.query(AlertRule.id, AlertRule.name).filter(AlertRule.campus_id == campus)}
    out.update({("u", i): n for i, n in db.query(User.id, User.full_name).filter(User.campus_id == campus)})
    for run in db.query(AlertActionRun).filter(AlertActionRun.alert_id.in_([a.id for a in alerts] or [0])).order_by(
            AlertActionRun.id):
        out.setdefault(("runs", run.alert_id), []).append(
            {"channel": run.channel, "status": run.status, "recipient": out.get(("u", run.recipient_user_id))})
    return out


@router.get("/api/alerts")
def list_alerts(status: Literal["OPEN", "ACKNOWLEDGED", "RESOLVED", "DISMISSED", "UNRESOLVED", "ALL"] = "UNRESOLVED",
                severity: Literal["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"] | None = None,
                rule_id: int | None = Query(default=None, gt=0),
                q: str | None = Query(default=None, max_length=100),
                page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
                db: Session = Depends(get_db), user: User = Depends(allowed("alert.read"))):
    query = db.query(Alert).filter(Alert.campus_id == user.campus_id)
    if status == "UNRESOLVED":
        query = query.filter(Alert.status.in_(["OPEN", "ACKNOWLEDGED"]))
    elif status != "ALL":
        query = query.filter(Alert.status == status)
    if severity:
        query = query.filter(Alert.severity == severity)
    if rule_id:
        query = query.filter(Alert.rule_id == rule_id)
    if q and q.strip():
        term = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.filter(or_(Alert.title.ilike(term, escape="\\"), Alert.message.ilike(term, escape="\\")))
    total, rows = page_of(query.order_by(Alert.triggered_at.desc(), Alert.id.desc()), page, page_size)
    counts = dict(db.query(Alert.status, func.count(Alert.id)).filter(Alert.campus_id == user.campus_id)
                  .group_by(Alert.status))
    names = alert_names(db, user.campus_id, rows)
    return {"items": [alert_out(a, names) for a in rows], "total": total, "page": page, "page_size": page_size,
            "counts": {s: counts.get(s, 0) for s in ("OPEN", "ACKNOWLEDGED", "RESOLVED", "DISMISSED")}}


def get_alert(db: Session, user: User, alert_id: int) -> Alert:
    alert = (db.query(Alert).filter(Alert.id == alert_id, Alert.campus_id == user.campus_id)
             .with_for_update().first())
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    return alert


@router.post("/api/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: int, db: Session = Depends(get_db), user: User = Depends(allowed("alert.acknowledge"))):
    alert = get_alert(db, user, alert_id)
    if alert.status != "OPEN":
        raise HTTPException(status_code=409, detail=f"This alert is already {alert.status.lower()}.")
    alert.status, alert.acknowledged_by, alert.acknowledged_at = "ACKNOWLEDGED", user.id, now()
    record_audit(db, user, "UPDATE", "ALERT", alert.id, {"status": "ACKNOWLEDGED"})
    db.commit()
    return alert_out(alert, alert_names(db, user.campus_id, [alert]))


class ResolveIn(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


@router.post("/api/alerts/{alert_id}/resolve")
def resolve_alert(alert_id: int, payload: ResolveIn, db: Session = Depends(get_db),
                  user: User = Depends(allowed("alert.resolve"))):
    alert = get_alert(db, user, alert_id)
    if alert.status in ("RESOLVED", "DISMISSED"):
        raise HTTPException(status_code=409, detail=f"This alert is already {alert.status.lower()}.")
    if alert.status == "OPEN":
        alert.acknowledged_by, alert.acknowledged_at = user.id, now()
    alert.status, alert.resolved_by, alert.resolved_at = "RESOLVED", user.id, now()
    alert.resolution_note = tidy(payload.note, 1000)
    record_audit(db, user, "UPDATE", "ALERT", alert.id, {"status": "RESOLVED", "note": alert.resolution_note})
    stop_pending(db, alert, "The alert was resolved.")
    db.commit()
    return alert_out(alert, alert_names(db, user.campus_id, [alert]))


def stop_pending(db: Session, alert: Alert, reason: str) -> None:
    """Escalations and reminders of an automation alert stop once it is
    resolved or dismissed."""
    from app.services.automation import engine

    if engine.ready(db):
        engine.close_pending(db, alert, reason)


@router.post("/api/alerts/{alert_id}/dismiss")
def dismiss_alert(alert_id: int, payload: ResolveIn, db: Session = Depends(get_db),
                  user: User = Depends(allowed("alert.resolve"))):
    """Not a problem / not relevant now. The subject does not alert again
    until its condition has cleared (automation rules) or, for classic stock
    rules, until stock has moved."""
    alert = get_alert(db, user, alert_id)
    if alert.status in ("RESOLVED", "DISMISSED"):
        raise HTTPException(status_code=409, detail=f"This alert is already {alert.status.lower()}.")
    alert.status, alert.dismissed_by, alert.dismissed_at = "DISMISSED", user.id, now()
    alert.resolution_note = tidy(payload.note, 1000)
    record_audit(db, user, "UPDATE", "ALERT", alert.id, {"status": "DISMISSED", "note": alert.resolution_note})
    stop_pending(db, alert, "The alert was dismissed.")
    db.commit()
    return alert_out(alert, alert_names(db, user.campus_id, [alert]))


@router.post("/api/alerts/evaluate")
def evaluate_now(db: Session = Depends(get_db), user: User = Depends(manager)):
    created = alert_service.evaluate_safely(db, user.campus_id)
    if created is None:
        raise HTTPException(status_code=503, detail="The rules could not be checked right now. Try again shortly.")
    return {"created": created, "evaluated_at": utc_iso(now())}


# ============================================================
# ACTION HISTORY
# ============================================================

@router.get("/api/alerts/actions")
def list_actions(status: Literal["PENDING", "SENT", "FAILED", "DELIVERED"] | None = None,
                 channel: Literal["EMAIL", "IN_APP"] | None = None,
                 page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
                 db: Session = Depends(get_db), user: User = Depends(manager)):
    query = (db.query(AlertActionRun, Alert.title, Alert.severity, User.full_name)
             .join(Alert, Alert.id == AlertActionRun.alert_id)
             .outerjoin(User, User.id == AlertActionRun.recipient_user_id)
             .filter(AlertActionRun.campus_id == user.campus_id))
    if status:
        query = query.filter(AlertActionRun.status == status)
    if channel:
        query = query.filter(AlertActionRun.channel == channel)
    total, rows = page_of(query.order_by(AlertActionRun.created_at.desc(), AlertActionRun.id.desc()), page, page_size)
    counts = dict(db.query(AlertActionRun.status, func.count(AlertActionRun.id)).filter(
        AlertActionRun.campus_id == user.campus_id).group_by(AlertActionRun.status))
    return {"total": total, "page": page, "page_size": page_size, "email_configured": is_email_configured(),
            "counts": {s: counts.get(s, 0) for s in ("PENDING", "SENT", "FAILED", "DELIVERED")},
            "items": [{"id": r.id, "alert_id": r.alert_id, "alert_title": title, "severity": severity,
                       "action_type": r.action_type, "channel": r.channel, "recipient": who,
                       "recipient_email": r.recipient_email, "status": r.status, "error": r.error,
                       "attempts": r.attempts, "created_at": utc_iso(r.created_at),
                       "completed_at": utc_iso(r.completed_at) if r.completed_at else None}
                      for r, title, severity, who in rows]}


@router.post("/api/alerts/actions/{run_id}/retry")
def retry_action(run_id: int, db: Session = Depends(get_db), user: User = Depends(manager)):
    run = (db.query(AlertActionRun).filter(AlertActionRun.id == run_id, AlertActionRun.campus_id == user.campus_id)
           .with_for_update().first())
    if not run:
        raise HTTPException(status_code=404, detail="Action not found")
    if run.channel != "EMAIL" or run.status not in ("FAILED", "PENDING"):
        raise HTTPException(status_code=409, detail="Only a pending or failed email can be sent.")
    if run.recipient_user_id:          # use the person's current address
        current = db.query(User.email).filter(User.id == run.recipient_user_id).scalar()
        run.recipient_email = current or run.recipient_email
    record_audit(db, user, "SEND", "ALERT_ACTION", run.id, {"previous_status": run.status, "alert_id": run.alert_id})
    alert_service.deliver_email(db, run)          # locks the run again, sends, commits
    db.refresh(run)
    return {"id": run.id, "status": run.status, "error": run.error, "attempts": run.attempts}


# ============================================================
# NOTIFICATIONS (own only)
# ============================================================

@router.get("/api/notifications")
def my_notifications(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db),
                     user: User = Depends(allowed("notification.read"))):
    base = db.query(Notification).filter(Notification.user_id == user.id, Notification.campus_id == user.campus_id)
    unread = base.filter(Notification.read_at.is_(None)).count()
    rows = base.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).all()
    return {"unread": unread, "items": [{"id": n.id, "title": n.title, "body": n.body, "link": n.link,
                                         "created_at": utc_iso(n.created_at), "read": n.read_at is not None,
                                         "alert_id": n.alert_id, "requires_ack": bool(n.requires_ack),
                                         "acknowledged_at": utc_iso(n.acknowledged_at) if n.acknowledged_at else None}
                                        for n in rows]}


@router.post("/api/notifications/{notification_id}/acknowledge")
def acknowledge_notification(notification_id: int, db: Session = Depends(get_db),
                             user: User = Depends(allowed("notification.update"))):
    """The recipient confirms an alert that asked for acknowledgement. The
    alert itself moves to Acknowledged only for someone allowed to do that."""
    n = (db.query(Notification).filter(Notification.id == notification_id, Notification.user_id == user.id,
                                       Notification.campus_id == user.campus_id).with_for_update().first())
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")
    stamp = now()
    first = n.acknowledged_at is None
    n.acknowledged_at = n.acknowledged_at or stamp
    n.read_at = n.read_at or stamp
    alert_status = None
    if n.alert_id:
        alert = db.query(Alert).filter(Alert.id == n.alert_id, Alert.campus_id == user.campus_id).with_for_update().first()
        if alert and alert.status == "OPEN" and user_has_permission(db, user, "alert.acknowledge"):
            alert.status, alert.acknowledged_by, alert.acknowledged_at = "ACKNOWLEDGED", user.id, stamp
            record_audit(db, user, "UPDATE", "ALERT", alert.id, {"status": "ACKNOWLEDGED", "via": "notification"})
        alert_status = alert.status if alert else None
    if first:
        record_audit(db, user, "ACKNOWLEDGE", "NOTIFICATION", n.id, {"alert_id": n.alert_id})
    db.commit()
    return {"id": n.id, "acknowledged_at": utc_iso(n.acknowledged_at), "alert_status": alert_status}


@router.post("/api/notifications/{notification_id}/read")
def read_notification(notification_id: int, db: Session = Depends(get_db),
                      user: User = Depends(allowed("notification.update"))):
    n = db.query(Notification).filter(Notification.id == notification_id, Notification.user_id == user.id,
                                      Notification.campus_id == user.campus_id).first()
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")
    n.read_at = n.read_at or now()
    db.commit()
    return {"id": n.id, "read": True}


@router.post("/api/notifications/read-all")
def read_all(db: Session = Depends(get_db), user: User = Depends(allowed("notification.update"))):
    count = db.query(Notification).filter(Notification.user_id == user.id, Notification.campus_id == user.campus_id,
                                          Notification.read_at.is_(None)).update(
        {Notification.read_at: now()}, synchronize_session=False)
    db.commit()
    return {"marked": count}
