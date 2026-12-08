"""Automation rules, alert detail, action executions, email history, email
templates, SMTP checks and engine health (migration d4a7e1c9b2f5, M10).

Permissions reuse the alert codes:
  alert_rule.read / .create / .update   automation rules (any rule an Admin
                                        set up can be changed only by an Admin)
  alert.read                            alert detail
  manager (Admin, Kitchen Manager)      executions, email history, retries
  ADMIN only                            SMTP settings, connection test, test email
Everything is scoped to the user's campus. SMTP settings come from the
server environment only: no host, port or credential is ever taken from a
request (no SSRF) or returned in a response.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, user_has_permission
from app.api.routes.kitchen_ops import alert_names, alert_out, allowed, manager, page_of
from app.api.routes.master_data import record_audit
from app.core import email as email_core
from app.core.clock import campus_today, utc_iso
from app.core.config import settings
from app.db.session import get_db
from app.models.automation import AlertActionExecution, AlertRuleVersion, EmailDelivery, RuleEvaluation
from app.models.kitchen_ops import SEVERITIES, Alert, AlertRule, KitchenStaff
from app.models.master_data import Category, Item, MealSession, Supplier
from app.models.user import User, UserRole
from app.services.automation import actions as action_service
from app.services.automation import conditions as cond
from app.services.automation import dispatch, engine, mailer, templates
from app.services.automation.sources import OTHER_SOURCE, SOURCES, catalogue as source_catalogue

router = APIRouter(prefix="/api/automation", tags=["Automation"])
NOT_MIGRATED = "The automation engine is not set up yet: the database migration d4a7e1c9b2f5 has not been applied."


def ready(db: Session = Depends(get_db)) -> None:
    if not engine.ready(db):
        raise HTTPException(status_code=503, detail=NOT_MIGRATED)


def can(*codes: str):
    check = allowed(*codes)

    def dep(_r: None = Depends(ready), user: User = Depends(check)) -> User:
        return user

    return dep


def mgr(_r: None = Depends(ready), user: User = Depends(manager)) -> User:
    return user


def admin(_r: None = Depends(ready), user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.ADMIN or not user.campus_id:
        raise HTTPException(status_code=403, detail="Only a campus Admin can manage email settings.")
    return user


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime | None) -> str | None:
    return utc_iso(moment) if moment else None


# ============================================================
# CATALOGUE
# ============================================================

@router.get("/catalogue")
def catalogue(db: Session = Depends(get_db), user: User = Depends(can("alert_rule.read"))):
    from app.api.routes.tasks import assignable_roles
    from app.services import tabular_reports

    campus = user.campus_id
    people = db.query(User).filter(User.campus_id == campus, User.is_active.is_(True)).order_by(User.full_name).all()
    eligible = set(assignable_roles(user))
    return {
        "sources": source_catalogue(),
        # "Other" (owner request 7 Dec 2026): named by the user, never checked.
        "other_source": {"key": OTHER_SOURCE, "label": "Other", "ready": other_source_ready(db),
                         "description": "A source Kitchen Copilot has no data for. The rule is kept for reference "
                                        "and its actions are listed, but it is never checked automatically."},
        "operators": [{"key": k, "label": v, "symbol": cond.SYMBOLS[k]} for k, v in cond.OPERATORS.items()],
        "severities": list(SEVERITIES),
        "action_types": [{"key": k, "label": action_service.ACTION_LABELS[k]} for k in action_service.ACTION_TYPES],
        "templates": templates.catalogue(),
        "placeholders": list(templates.PLACEHOLDERS),
        "reports": [{"key": r.key, "title": r.title} for r in tabular_reports.REPORTS.values() if r.allowed(db, user)],
        "recipient_roles": [{"key": "ADMIN", "label": "Admins"}, {"key": "KITCHEN_MANAGER", "label": "Kitchen Managers"},
                            {"key": "STAFF", "label": "Staff"}],
        "users": [{"id": p.id, "name": p.full_name, "role": p.role.value, "has_email": bool(p.email),
                   "assignable": p.role in eligible} for p in people],
        "scopes": {
            "item": [{"id": i, "name": n} for i, n in db.query(Item.id, Item.name).filter(
                Item.campus_id == campus, Item.is_active.is_(True)).order_by(Item.name)],
            "category": [{"id": i, "name": n} for i, n in db.query(Category.id, Category.name).filter(
                Category.campus_id == campus).order_by(Category.name)],
            "staff": [{"id": i, "name": n} for i, n in db.query(KitchenStaff.id, KitchenStaff.full_name).filter(
                KitchenStaff.campus_id == campus, KitchenStaff.is_deleted.is_(False)).order_by(KitchenStaff.full_name)],
            "supplier": [{"id": i, "name": n} for i, n in db.query(Supplier.id, Supplier.name).filter(
                Supplier.campus_id == campus).order_by(Supplier.name)],
            "meal_session": [{"id": i, "name": n} for i, n in db.query(MealSession.id, MealSession.name).filter(
                MealSession.campus_id == campus).order_by(MealSession.id)],
        },
        "task_priorities": ["LOW", "NORMAL", "HIGH"],
        "email_configured": email_core.is_email_configured(),
        "limits": {"groups": cond.MAX_GROUPS, "conditions": cond.MAX_CONDITIONS, "actions": action_service.MAX_ACTIONS,
                   "escalation_levels": action_service.MAX_LEVELS},
        "can_manage": user_has_permission(db, user, "alert_rule.create") or user_has_permission(db, user,
                                                                                                "alert_rule.update"),
    }


# ============================================================
# RULES
# ============================================================

class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=1000)
    data_source: Literal["INVENTORY", "STOCK_MOVEMENTS", "WASTE", "CONSUMPTION", "HEADCOUNT", "INSPECTIONS", "TASKS",
                         "PURCHASE_ORDERS", "DELIVERIES", "SUPPLIER_BILLS", "OTHER"]
    # OTHER (owner request 7 Dec 2026): a source the system has no data for,
    # named by the user. Such a rule is kept but never checked automatically.
    other_source: str | None = Field(default=None, max_length=100)
    conditions: dict
    window_days: int | None = Field(default=None, ge=1, le=90)
    schedule_minutes: int = Field(default=60, ge=5, le=10080)
    cooldown_minutes: int = Field(default=0, ge=0, le=43200)
    severity: Literal["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"] = "MEDIUM"
    notify_recovery: bool = False
    item_id: int | None = Field(default=None, gt=0)
    category_id: int | None = Field(default=None, gt=0)
    staff_id: int | None = Field(default=None, gt=0)
    supplier_id: int | None = Field(default=None, gt=0)
    meal_session_id: int | None = Field(default=None, gt=0)
    actions: list[dict] = Field(default_factory=list, max_length=20)
    # Saving changes to an active rule needs the person to have seen the preview.
    confirm: bool = False


SCOPE_FIELDS = {"item": ("item_id", Item), "category": ("category_id", Category), "staff": ("staff_id", KitchenStaff),
                "supplier": ("supplier_id", Supplier), "meal_session": ("meal_session_id", MealSession)}


def apply_payload(db: Session, user: User, rule: AlertRule, payload: RuleIn) -> None:
    """Validates the payload against the data source and campus and copies
    it onto the rule (not yet added to the session for previews)."""
    other = " ".join((payload.other_source or "").split())
    if payload.data_source == OTHER_SOURCE:
        if not other_source_ready(db):
            raise HTTPException(status_code=503, detail="The Other data source needs database migration e5f7a9c1b3d6, "
                                                        "which is awaiting authorization.")
        if len(other) < 2:
            raise HTTPException(status_code=422, detail="Name the data source this rule is about.")
        source = None
        conditions = {"logic": "AND", "groups": [], "other_source": other}
    else:
        source = SOURCES[payload.data_source]
        try:
            conditions = cond.validate(payload.conditions, source.metrics, campus_today())
        except cond.ConditionError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
    scope = {}
    for name, (field, model) in SCOPE_FIELDS.items():
        value = getattr(payload, field)
        if value is None:
            continue
        if source is None or name not in source.scopes:
            label = source.label if source else "An Other data source"
            raise HTTPException(status_code=422, detail=f"{label} cannot be limited by {name.replace('_', ' ')}.")
        if not db.query(model.id).filter(model.id == value, model.campus_id == user.campus_id).first():
            raise HTTPException(status_code=404, detail=f"{name.replace('_', ' ').capitalize()} not found")
        scope[field] = value
    if payload.item_id and payload.category_id:
        raise HTTPException(status_code=422, detail="Limit the rule to one item or one category, not both.")
    try:
        actions = action_service.validate_actions(db, user.campus_id, user, payload.actions)
    except action_service.ActionConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if payload.notify_recovery and not any(a["type"] in ("EMAIL", "IN_APP") for a in actions):
        raise HTTPException(status_code=422, detail="A recovery notice goes to the email or in-app recipients: add one.")
    rule.campus_id = user.campus_id
    rule.name, rule.description = " ".join(payload.name.split()), (payload.description or "").strip() or None
    rule.condition_type, rule.data_source = "CUSTOM", payload.data_source
    rule.conditions = {**conditions, "scope": {k: scope[k] for k in ("supplier_id", "meal_session_id") if k in scope}}
    rule.window_days = (payload.window_days or 1) if source and source.windowed else None
    rule.schedule_minutes, rule.cooldown_minutes = payload.schedule_minutes, payload.cooldown_minutes
    rule.severity, rule.notify_recovery, rule.actions = payload.severity, payload.notify_recovery, actions
    rule.item_id, rule.category_id, rule.staff_id = scope.get("item_id"), scope.get("category_id"), scope.get("staff_id")
    rule.threshold = rule.period_days = rule.waste_measure = None
    rule.send_email = rule.notify_managers = rule.notify_in_app = False
    rule.recipient_user_ids = []


_other_ready = False


def other_source_ready(db: Session) -> bool:
    """True once the database accepts data_source OTHER (migration M11)."""
    global _other_ready
    if not _other_ready:
        from sqlalchemy import inspect

        checks = inspect(db.get_bind()).get_check_constraints("alert_rules")
        _other_ready = any(c.get("name") == "ck_alert_rule_source" and "OTHER" in str(c.get("sqltext", ""))
                           for c in checks)
    return _other_ready


def other_label(rule: AlertRule) -> str:
    name = (rule.conditions or {}).get("other_source")
    return f"Other: {name}" if rule.data_source == OTHER_SOURCE and name else (rule.data_source or "")


def get_rule(db: Session, user: User, rule_id: int, lock: bool = False) -> AlertRule:
    query = db.query(AlertRule).filter(AlertRule.id == rule_id, AlertRule.campus_id == user.campus_id,
                                       AlertRule.condition_type == "CUSTOM")
    rule = (query.with_for_update() if lock else query).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    return rule


def owner_is_admin(db: Session, rule: AlertRule) -> bool:
    return db.query(User.role).filter(User.id == rule.created_by).scalar() == UserRole.ADMIN


def check_can_change(db: Session, user: User, rule: AlertRule) -> None:
    """Campus rules (set up by an Admin) are changed only by an Admin;
    Kitchen Managers manage the operational rules they and other managers
    set up."""
    if user.role != UserRole.ADMIN and owner_is_admin(db, rule):
        raise HTTPException(status_code=403, detail="This rule was set up by an Admin; only an Admin can change it.")


def rule_out(db: Session, rule: AlertRule, user: User, names: dict | None = None) -> dict:
    names = names or dict(db.query(User.id, User.full_name).filter(User.campus_id == rule.campus_id))
    source = SOURCES.get(rule.data_source)
    open_alerts = db.query(func.count(Alert.id)).filter(Alert.rule_id == rule.id,
                                                        Alert.status.in_(["OPEN", "ACKNOWLEDGED"])).scalar()
    scope = {"item_id": rule.item_id, "category_id": rule.category_id, "staff_id": rule.staff_id,
             **((rule.conditions or {}).get("scope") or {})}
    return {"id": rule.id, "name": rule.name, "description": rule.description, "data_source": rule.data_source,
            "source_label": source.label if source else other_label(rule),
            "other_source": (rule.conditions or {}).get("other_source") if not source else None,
            "conditions": {k: v for k, v in (rule.conditions or {}).items() if k != "scope"},
            "condition_text": cond.describe(rule.conditions or {}, source.metrics) if source
            else "Not checked automatically",
            "scope": scope, "window_days": rule.window_days, "schedule_minutes": rule.schedule_minutes,
            "cooldown_minutes": rule.cooldown_minutes, "severity": rule.severity,
            "notify_recovery": rule.notify_recovery, "actions": rule.actions or [], "is_enabled": rule.is_enabled,
            "version": rule.version, "created_by": names.get(rule.created_by), "updated_by": names.get(rule.updated_by),
            "created_at": iso(rule.created_at), "updated_at": iso(rule.updated_at),
            "last_evaluated_at": iso(rule.last_evaluated_at), "next_evaluation_at": iso(rule.next_evaluation_at),
            "last_status": rule.last_status, "last_error": rule.last_error, "open_alerts": open_alerts,
            "can_edit": user.role == UserRole.ADMIN or not owner_is_admin(db, rule)}


@router.get("/rules")
def list_rules(q: str | None = Query(default=None, max_length=100), enabled: bool | None = None,
               db: Session = Depends(get_db), user: User = Depends(can("alert_rule.read"))):
    query = db.query(AlertRule).filter(AlertRule.campus_id == user.campus_id, AlertRule.condition_type == "CUSTOM")
    if enabled is not None:
        query = query.filter(AlertRule.is_enabled.is_(enabled))
    if q and q.strip():
        query = query.filter(AlertRule.name.ilike(f"%{q.strip()}%"))
    names = dict(db.query(User.id, User.full_name).filter(User.campus_id == user.campus_id))
    return {"items": [rule_out(db, r, user, names) for r in query.order_by(AlertRule.name, AlertRule.id)]}


@router.get("/rules/{rule_id}")
def read_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(can("alert_rule.read"))):
    rule = get_rule(db, user, rule_id)
    return rule_out(db, rule, user)


@router.post("/rules", status_code=201)
def create_rule(payload: RuleIn, db: Session = Depends(get_db), user: User = Depends(can("alert_rule.create"))):
    """New rules start inactive: activate after checking the preview."""
    rule = AlertRule(created_by=user.id, created_at=now(), updated_at=now(), is_enabled=False, version=1)
    apply_payload(db, user, rule, payload)
    db.add(rule)
    db.flush()
    engine.record_version(db, rule, "CREATE", user.id)
    record_audit(db, user, "CREATE", "ALERT_RULE", rule.id, {"name": rule.name, "data_source": rule.data_source})
    db.commit()
    return rule_out(db, rule, user)


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, payload: RuleIn, db: Session = Depends(get_db),
                user: User = Depends(can("alert_rule.update"))):
    rule = get_rule(db, user, rule_id, lock=True)
    check_can_change(db, user, rule)
    if rule.is_enabled and not payload.confirm:
        raise HTTPException(status_code=409, detail="This rule is active. Check the preview and confirm to save.")
    apply_payload(db, user, rule, payload)
    rule.version += 1
    rule.updated_by, rule.updated_at = user.id, now()
    if rule.is_enabled:
        rule.next_evaluation_at = now()
    engine.record_version(db, rule, "UPDATE", user.id)
    record_audit(db, user, "UPDATE", "ALERT_RULE", rule.id, {"version": rule.version})
    db.commit()
    if rule.is_enabled:
        dispatch.evaluate_rule(db, rule.id, "MANUAL")
        db.refresh(rule)
    return rule_out(db, rule, user)


@router.post("/rules/{rule_id}/duplicate", status_code=201)
def duplicate_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(can("alert_rule.create"))):
    source = get_rule(db, user, rule_id)
    copy = AlertRule(campus_id=user.campus_id, name=f"{source.name} (copy)"[:150], description=source.description,
                     condition_type="CUSTOM", data_source=source.data_source, conditions=source.conditions,
                     window_days=source.window_days, schedule_minutes=source.schedule_minutes,
                     cooldown_minutes=source.cooldown_minutes, severity=source.severity,
                     notify_recovery=source.notify_recovery, item_id=source.item_id, category_id=source.category_id,
                     staff_id=source.staff_id, send_email=False, notify_managers=False, notify_in_app=False,
                     recipient_user_ids=[], created_by=user.id, created_at=now(), updated_at=now(), is_enabled=False,
                     version=1)
    # The copy's actions are re-checked for the person copying (recipients,
    # assignee eligibility, report access).
    try:
        copy.actions = action_service.validate_actions(db, user.campus_id, user, source.actions or [])
    except action_service.ActionConfigError as exc:
        raise HTTPException(status_code=422, detail=f"The rule cannot be copied as it is: {exc}") from None
    db.add(copy)
    db.flush()
    engine.record_version(db, copy, "DUPLICATE", user.id)
    record_audit(db, user, "CREATE", "ALERT_RULE", copy.id, {"duplicated_from": source.id})
    db.commit()
    return rule_out(db, copy, user)


class ConfirmIn(BaseModel):
    confirm: bool = False


@router.post("/rules/{rule_id}/activate")
def activate_rule(rule_id: int, payload: ConfirmIn, db: Session = Depends(get_db),
                  user: User = Depends(can("alert_rule.update"))):
    rule = get_rule(db, user, rule_id, lock=True)
    check_can_change(db, user, rule)
    if not payload.confirm:
        raise HTTPException(status_code=409, detail="Check the preview and confirm to activate this rule.")
    if rule.is_enabled:
        raise HTTPException(status_code=409, detail="This rule is already active.")
    rule.is_enabled, rule.next_evaluation_at = True, now()
    rule.version += 1
    rule.updated_by, rule.updated_at = user.id, now()
    engine.record_version(db, rule, "ACTIVATE", user.id)
    record_audit(db, user, "UPDATE", "ALERT_RULE", rule.id, {"is_enabled": True})
    db.commit()
    dispatch.evaluate_rule(db, rule.id, "ACTIVATION")
    db.refresh(rule)
    return rule_out(db, rule, user)


@router.post("/rules/{rule_id}/deactivate")
def deactivate_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(can("alert_rule.update"))):
    rule = get_rule(db, user, rule_id, lock=True)
    check_can_change(db, user, rule)
    if not rule.is_enabled:
        raise HTTPException(status_code=409, detail="This rule is already inactive.")
    rule.is_enabled, rule.next_evaluation_at = False, None
    rule.version += 1
    rule.updated_by, rule.updated_at = user.id, now()
    engine.record_version(db, rule, "DEACTIVATE", user.id)
    record_audit(db, user, "UPDATE", "ALERT_RULE", rule.id, {"is_enabled": False})
    db.commit()
    return rule_out(db, rule, user)


@router.post("/rules/preview")
def preview_draft(payload: RuleIn, db: Session = Depends(get_db),
                  user: User = Depends(can("alert_rule.create", "alert_rule.update"))):
    """What a rule being written would find now. Nothing is saved or sent."""
    rule = AlertRule(created_by=user.id, version=1)
    apply_payload(db, user, rule, payload)
    try:
        return engine.preview(db, rule)       # the rule is never added to the session
    finally:
        db.rollback()


@router.post("/rules/{rule_id}/preview")
def preview_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(can("alert_rule.read"))):
    rule = get_rule(db, user, rule_id)
    try:
        return engine.preview(db, rule)
    finally:
        db.rollback()


@router.post("/rules/{rule_id}/evaluate")
def evaluate_rule_now(rule_id: int, db: Session = Depends(get_db), user: User = Depends(can("alert_rule.update"))):
    rule = get_rule(db, user, rule_id)
    if not rule.is_enabled:
        raise HTTPException(status_code=409, detail="Activate the rule first.")
    if rule.data_source not in SOURCES:
        raise HTTPException(status_code=409, detail="A rule on an Other data source is not checked automatically.")
    record_audit(db, user, "EVALUATE", "ALERT_RULE", rule.id, {})
    db.commit()
    if dispatch.broker_enabled():
        dispatch.evaluate_rule(db, rule.id, "MANUAL")
        return {"queued": True}
    summary = engine.evaluate_rule_task(db, rule.id, "MANUAL")
    if summary is None:
        raise HTTPException(status_code=409, detail="The rule is being evaluated right now. Try again shortly.")
    return {"queued": False, **{k: v for k, v in summary.items() if k != "executions"}}


@router.get("/rules/{rule_id}/versions")
def rule_versions(rule_id: int, db: Session = Depends(get_db), user: User = Depends(can("alert_rule.read"))):
    get_rule(db, user, rule_id)
    names = dict(db.query(User.id, User.full_name).filter(User.campus_id == user.campus_id))
    rows = db.query(AlertRuleVersion).filter(AlertRuleVersion.rule_id == rule_id,
                                             AlertRuleVersion.campus_id == user.campus_id).order_by(
        AlertRuleVersion.id.desc()).all()
    return {"items": [{"id": v.id, "version": v.version, "change": v.change, "snapshot": v.snapshot,
                       "changed_by": names.get(v.changed_by), "changed_at": iso(v.changed_at)} for v in rows]}


# ============================================================
# EVALUATION AND EXECUTION HISTORY
# ============================================================

@router.get("/evaluations")
def list_evaluations(rule_id: int | None = Query(default=None, gt=0),
                     status: Literal["SUCCESS", "FAILED", "SKIPPED"] | None = None,
                     page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
                     db: Session = Depends(get_db), user: User = Depends(can("alert_rule.read"))):
    query = (db.query(RuleEvaluation, AlertRule.name).join(AlertRule, AlertRule.id == RuleEvaluation.rule_id)
             .filter(RuleEvaluation.campus_id == user.campus_id))
    if rule_id:
        query = query.filter(RuleEvaluation.rule_id == rule_id)
    if status:
        query = query.filter(RuleEvaluation.status == status)
    total, rows = page_of(query.order_by(RuleEvaluation.started_at.desc(), RuleEvaluation.id.desc()), page, page_size)
    return {"total": total, "page": page, "page_size": page_size,
            "items": [{"id": e.id, "rule_id": e.rule_id, "rule_name": name, "trigger": e.trigger, "status": e.status,
                       "records_evaluated": e.records_evaluated, "matches": e.matches,
                       "alerts_created": e.alerts_created, "alerts_recovered": e.alerts_recovered, "error": e.error,
                       "started_at": iso(e.started_at), "finished_at": iso(e.finished_at)} for e, name in rows]}


def execution_out(ex: AlertActionExecution, extra: dict | None = None) -> dict:
    return {"id": ex.id, "alert_id": ex.alert_id, "rule_id": ex.rule_id, "rule_version": ex.rule_version,
            "action_type": ex.action_type, "label": action_service.ACTION_LABELS.get(ex.action_type, ex.action_type),
            "status": ex.status, "attempts": ex.attempts, "max_attempts": ex.max_attempts,
            "scheduled_for": iso(ex.scheduled_for), "started_at": iso(ex.started_at),
            "finished_at": iso(ex.finished_at), "result": ex.result, "error": ex.error,
            "level": (ex.config or {}).get("level"), **(extra or {})}


@router.get("/executions")
def list_executions(status: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED"] | None = None,
                    action_type: str | None = Query(default=None, max_length=20),
                    rule_id: int | None = Query(default=None, gt=0), alert_id: int | None = Query(default=None, gt=0),
                    page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
                    db: Session = Depends(get_db), user: User = Depends(mgr)):
    query = (db.query(AlertActionExecution, Alert.title, AlertRule.name)
             .join(Alert, Alert.id == AlertActionExecution.alert_id)
             .join(AlertRule, AlertRule.id == AlertActionExecution.rule_id)
             .filter(AlertActionExecution.campus_id == user.campus_id))
    for column, value in ((AlertActionExecution.status, status), (AlertActionExecution.action_type, action_type),
                          (AlertActionExecution.rule_id, rule_id), (AlertActionExecution.alert_id, alert_id)):
        if value:
            query = query.filter(column == value)
    total, rows = page_of(query.order_by(AlertActionExecution.created_at.desc(), AlertActionExecution.id.desc()),
                          page, page_size)
    counts = dict(db.query(AlertActionExecution.status, func.count(AlertActionExecution.id)).filter(
        AlertActionExecution.campus_id == user.campus_id).group_by(AlertActionExecution.status))
    return {"total": total, "page": page, "page_size": page_size,
            "counts": {s: counts.get(s, 0) for s in ("PENDING", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED")},
            "items": [execution_out(ex, {"alert_title": title, "rule_name": name}) for ex, title, name in rows]}


@router.post("/executions/{execution_id}/retry")
def retry_execution(execution_id: int, db: Session = Depends(get_db), user: User = Depends(mgr)):
    ex = (db.query(AlertActionExecution).filter(AlertActionExecution.id == execution_id,
                                                AlertActionExecution.campus_id == user.campus_id)
          .with_for_update().first())
    if not ex:
        raise HTTPException(status_code=404, detail="Action not found")
    if ex.status != "FAILED":
        raise HTTPException(status_code=409, detail="Only a failed action can be retried.")
    engine.retry_execution(db, ex, user.id)
    dispatch.run_execution(db, ex.id)
    db.refresh(ex)
    return execution_out(ex)


@router.get("/executions/{execution_id}/report")
def download_report(execution_id: int, db: Session = Depends(get_db), user: User = Depends(can("alert.read"))):
    """Regenerates a GENERATE_REPORT action's report for its period, with the
    downloading person's own report permission."""
    from app.services import tabular_reports
    from app.services.automation.mailer import report_attachment

    ex = db.query(AlertActionExecution).filter(AlertActionExecution.id == execution_id,
                                               AlertActionExecution.campus_id == user.campus_id).first()
    if not ex or ex.action_type != "GENERATE_REPORT" or ex.status != "SUCCEEDED" or not ex.result:
        raise HTTPException(status_code=404, detail="Report not found")
    report = tabular_reports.REPORTS.get(ex.result["report"])
    if report is None or not report.allowed(db, user):
        raise HTTPException(status_code=403, detail="This report needs a permission you do not have.")
    filename, content_type, body = report_attachment(db, {**ex.result, "user_id": user.id})
    return StreamingResponse(io.BytesIO(body), media_type=content_type,
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ============================================================
# ALERT DETAIL
# ============================================================

@router.get("/alerts/{alert_id}")
def alert_detail(alert_id: int, db: Session = Depends(get_db), user: User = Depends(can("alert.read"))):
    alert = db.query(Alert).filter(Alert.id == alert_id, Alert.campus_id == user.campus_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    names = alert_names(db, user.campus_id, [alert])
    out = alert_out(alert, names)
    rule = db.get(AlertRule, alert.rule_id)
    out["rule"] = {"id": rule.id, "name": rule.name, "condition_type": rule.condition_type,
                   "data_source": rule.data_source, "version": rule.version, "is_enabled": rule.is_enabled}
    is_manager = user.role in (UserRole.ADMIN, UserRole.KITCHEN_MANAGER)
    out["executions"] = [execution_out(ex) for ex in db.query(AlertActionExecution).filter(
        AlertActionExecution.alert_id == alert.id).order_by(AlertActionExecution.id)] if is_manager else []
    out["emails"] = [delivery_out(d, names) for d in db.query(EmailDelivery).filter(
        EmailDelivery.alert_id == alert.id).order_by(EmailDelivery.id)] if is_manager else []
    if alert.task_id:
        from app.models.tasks import StaffTask

        task = db.get(StaffTask, alert.task_id)
        out["task"] = {"id": task.id, "title": task.title, "status": task.status,
                       "assigned_to": names.get(("u", task.assigned_to)),
                       "due_date": task.due_date.isoformat() if task.due_date else None} if task else None
    else:
        out["task"] = None
    from app.models.kitchen_ops import Notification

    out["acknowledgements"] = [{"user": names.get(("u", n.user_id)), "acknowledged_at": iso(n.acknowledged_at)}
                               for n in db.query(Notification).filter(Notification.alert_id == alert.id,
                                                                      Notification.requires_ack.is_(True))
                               .order_by(Notification.id)]
    out["history"] = [{"action": a.action, "user": names.get(("u", a.user_id)), "details": a.details,
                       "at": iso(a.created_at)} for a in audit_rows(db, user.campus_id, alert.id)]
    return out


def audit_rows(db: Session, campus_id: int, alert_id: int):
    from app.models.audit_log import AuditLog

    return db.query(AuditLog).filter(AuditLog.campus_id == campus_id, AuditLog.entity_type == "ALERT",
                                     AuditLog.entity_id == alert_id).order_by(AuditLog.id).all()


# ============================================================
# EMAIL HISTORY
# ============================================================

def delivery_out(d: EmailDelivery, names: dict | None = None) -> dict:
    names = names or {}
    return {"id": d.id, "alert_id": d.alert_id, "rule_id": d.rule_id, "execution_id": d.execution_id,
            "recipient": names.get(("u", d.recipient_user_id)), "recipient_email": d.recipient_email,
            "subject": d.subject, "template": d.template, "status": d.status, "attempts": d.attempts,
            "max_attempts": d.max_attempts, "last_error": d.last_error, "next_attempt_at": iso(d.next_attempt_at),
            "created_at": iso(d.created_at), "sent_at": iso(d.sent_at),
            "has_attachment": bool(d.attachment)}


@router.get("/emails")
def list_emails(status: Literal["PENDING", "SENDING", "SENT", "FAILED"] | None = None,
                q: str | None = Query(default=None, max_length=100), rule_id: int | None = Query(default=None, gt=0),
                alert_id: int | None = Query(default=None, gt=0),
                page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
                db: Session = Depends(get_db), user: User = Depends(mgr)):
    query = db.query(EmailDelivery).filter(EmailDelivery.campus_id == user.campus_id)
    if status:
        query = query.filter(EmailDelivery.status == status)
    if rule_id:
        query = query.filter(EmailDelivery.rule_id == rule_id)
    if alert_id:
        query = query.filter(EmailDelivery.alert_id == alert_id)
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(or_(EmailDelivery.subject.ilike(term), EmailDelivery.recipient_email.ilike(term)))
    total, rows = page_of(query.order_by(EmailDelivery.created_at.desc(), EmailDelivery.id.desc()), page, page_size)
    counts = dict(db.query(EmailDelivery.status, func.count(EmailDelivery.id)).filter(
        EmailDelivery.campus_id == user.campus_id).group_by(EmailDelivery.status))
    names = {("u", i): n for i, n in db.query(User.id, User.full_name).filter(User.campus_id == user.campus_id)}
    return {"total": total, "page": page, "page_size": page_size, "email_configured": email_core.is_email_configured(),
            "counts": {s: counts.get(s, 0) for s in ("PENDING", "SENDING", "SENT", "FAILED")},
            "items": [delivery_out(d, names) for d in rows]}


@router.get("/emails/{delivery_id}")
def read_email(delivery_id: int, db: Session = Depends(get_db), user: User = Depends(mgr)):
    d = db.query(EmailDelivery).filter(EmailDelivery.id == delivery_id, EmailDelivery.campus_id == user.campus_id).first()
    if not d:
        raise HTTPException(status_code=404, detail="Email not found")
    names = {("u", i): n for i, n in db.query(User.id, User.full_name).filter(User.campus_id == user.campus_id)}
    return {**delivery_out(d, names), "text_body": d.text_body, "html_body": d.html_body}


@router.post("/emails/{delivery_id}/retry")
def retry_email(delivery_id: int, db: Session = Depends(get_db), user: User = Depends(mgr)):
    d = (db.query(EmailDelivery).filter(EmailDelivery.id == delivery_id, EmailDelivery.campus_id == user.campus_id)
         .with_for_update().first())
    if not d:
        raise HTTPException(status_code=404, detail="Email not found")
    if d.status != "FAILED":
        raise HTTPException(status_code=409, detail="Only a failed email can be retried.")
    if d.recipient_user_id:          # the person's current address and status
        person = db.get(User, d.recipient_user_id)
        if person is None or not person.is_active or not person.email:
            raise HTTPException(status_code=409, detail="The recipient is no longer active or has no email address.")
        d.recipient_email = person.email
    mailer.retry(db, d, user.id)
    dispatch.send_email(db, d.id)
    db.refresh(d)
    return delivery_out(d)


# ============================================================
# TEMPLATES
# ============================================================

@router.get("/templates")
def list_templates(user: User = Depends(can("alert_rule.read"))):
    return {"items": templates.catalogue(), "placeholders": list(templates.PLACEHOLDERS)}


class TemplatePreviewIn(BaseModel):
    template: str = Field(max_length=40)
    subject: str | None = Field(default=None, max_length=200)
    intro: str | None = Field(default=None, max_length=500)


@router.post("/templates/preview")
def preview_template(payload: TemplatePreviewIn, db: Session = Depends(get_db),
                     user: User = Depends(can("alert_rule.read"))):
    from app.models.campus import Campus

    if payload.template not in templates.TEMPLATES:
        raise HTTPException(status_code=404, detail="Template not found")
    campus = db.query(Campus.name).filter(Campus.id == user.campus_id).scalar() or "Campus"
    content = templates.render(
        payload.template, title="Food waste above 15% — Whole campus",
        message="Whole campus: Waste percentage is 18.20% (> 15).", severity="HIGH", campus=campus,
        recipient=user.full_name or "Kitchen Manager", day=campus_today().strftime("%d %b %Y"),
        rule="Food waste above 15%", facts=[("Waste percentage", "18.20%")], category="Food waste",
        condition="Waste percentage > 15 today", record="Whole campus", status="OPEN",
        triggered=campus_today().strftime("%d %b %Y"), record_link="/dashboard/waste",
        alert_link="/dashboard/alerts/1", subject=payload.subject, intro=payload.intro,
        note="Sample data: this is a preview." if payload.template != "TEST" else None)
    return {"subject": content.subject, "text": content.text, "html": content.html}


# ============================================================
# SMTP (Admin only)
# ============================================================

@router.get("/smtp")
def smtp_settings(user: User = Depends(admin)):
    return {**email_core.settings_summary(), "managed_by": "server environment",
            "frontend_base_url_set": bool(settings.FRONTEND_BASE_URL)}


@router.post("/smtp/test-connection")
def smtp_test_connection(db: Session = Depends(get_db), user: User = Depends(admin)):
    record_audit(db, user, "TEST", "SMTP", user.id, {"kind": "connection"})
    db.commit()
    # An SMTP problem is a normal answer (200, ok false, error_kind), so it
    # is never confused with a web server (502) or API (5xx) failure.
    try:
        email_core.check_connection()
    except email_core.EmailDeliveryError as exc:
        return {"ok": False, "error": str(exc), "error_kind": getattr(exc, "kind", "SMTP")}
    return {"ok": True, "error": None, "error_kind": None}


class TestEmailIn(BaseModel):
    user_id: int | None = Field(default=None, gt=0)


@router.post("/smtp/test-email")
def smtp_test_email(payload: TestEmailIn, db: Session = Depends(get_db), user: User = Depends(admin)):
    """Sends the test template to the Admin or to an active user of the
    campus: never to an address typed into the request."""
    from app.models.campus import Campus

    person = user if payload.user_id in (None, user.id) else db.query(User).filter(
        User.id == payload.user_id, User.campus_id == user.campus_id, User.is_active.is_(True)).first()
    if person is None:
        raise HTTPException(status_code=404, detail="User not found")
    if not person.email:
        raise HTTPException(status_code=422, detail="This user has no email address.")
    campus = db.query(Campus.name).filter(Campus.id == user.campus_id).scalar() or "Campus"
    content = templates.render("TEST", title="Kitchen Copilot test email", message="Email delivery is working.",
                               severity="INFO", campus=campus, recipient=person.full_name or person.email,
                               day=campus_today().strftime("%d %b %Y"))
    stamp = now()
    delivery = EmailDelivery(campus_id=user.campus_id, recipient_user_id=person.id, recipient_email=person.email,
                             subject=content.subject, template="TEST", text_body=content.text,
                             html_body=content.html, idempotency_key=f"test:{user.id}:{stamp.timestamp()}",
                             status="PENDING", attempts=0, max_attempts=1, created_by=user.id, created_at=stamp)
    db.add(delivery)
    db.flush()
    record_audit(db, user, "TEST", "SMTP", delivery.id, {"kind": "email", "to_user": person.id})
    db.commit()
    status = mailer.deliver(db, delivery.id)
    db.refresh(delivery)
    return {"ok": status == "SENT", "status": delivery.status, "error": delivery.last_error,
            "recipient_email": delivery.recipient_email}


# ============================================================
# HEALTH
# ============================================================

@router.get("/health")
def automation_health(db: Session = Depends(get_db), user: User = Depends(mgr)):
    """The engine's state for this campus, and the worker and Beat when a
    broker is in use (their heartbeat is written every 30 seconds)."""
    out = {"mode": "celery" if dispatch.broker_enabled() else "inline", "enabled": settings.AUTOMATION_ENABLED,
           "email_configured": email_core.is_email_configured(), "broker": None, "heartbeat_age_seconds": None}
    if dispatch.broker_enabled():
        try:
            import time

            import redis

            client = redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_timeout=2)
            client.ping()
            beat = client.get("kc:automation:heartbeat")
            out["broker"] = "reachable"
            out["heartbeat_age_seconds"] = int(time.time()) - int(beat) if beat else None
        except Exception:  # noqa: BLE001 - reported, never raised
            out["broker"] = "unreachable"
    campus = user.campus_id
    out["pending"] = {
        "executions": db.query(func.count(AlertActionExecution.id)).filter(
            AlertActionExecution.campus_id == campus, AlertActionExecution.status.in_(["PENDING", "RUNNING"])).scalar(),
        "emails": db.query(func.count(EmailDelivery.id)).filter(
            EmailDelivery.campus_id == campus, EmailDelivery.status.in_(["PENDING", "SENDING"])).scalar(),
        "failed_emails": db.query(func.count(EmailDelivery.id)).filter(
            EmailDelivery.campus_id == campus, EmailDelivery.status == "FAILED").scalar(),
    }
    last = db.query(func.max(RuleEvaluation.finished_at)).filter(RuleEvaluation.campus_id == campus).scalar()
    out["last_evaluation_at"] = iso(last)
    out["healthy"] = out["mode"] == "inline" or (out["broker"] == "reachable" and out["heartbeat_age_seconds"] is not None
                                                 and out["heartbeat_age_seconds"] < 120)
    return out


# ============================================================
# DELETE A RULE (owner request 6 Dec 2026)
# ============================================================

@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(can("alert_rule.delete"))):
    """Deletes an automation rule that has never raised an alert, with its
    own version and evaluation history. A rule with alerts is kept for their
    history (alerts, actions and emails point to it): deactivate it instead.
    Same policy as the classic rules."""
    rule = get_rule(db, user, rule_id, lock=True)
    check_can_change(db, user, rule)
    if db.query(Alert.id).filter(Alert.rule_id == rule.id).first() or \
            db.query(EmailDelivery.id).filter(EmailDelivery.rule_id == rule.id).first():
        raise HTTPException(status_code=409, detail="This rule has raised alerts, so it is kept for their history. "
                                                    "Deactivate it instead.")
    if rule.is_enabled:
        raise HTTPException(status_code=409, detail="Deactivate the rule before deleting it.")
    record_audit(db, user, "DELETE", "ALERT_RULE", rule.id,
                 {"name": rule.name, "data_source": rule.data_source, "version": rule.version})
    db.query(AlertRuleVersion).filter(AlertRuleVersion.rule_id == rule.id).delete(synchronize_session=False)
    db.query(RuleEvaluation).filter(RuleEvaluation.rule_id == rule.id).delete(synchronize_session=False)
    db.delete(rule)
    db.commit()
    return {"deleted": rule_id}


# ============================================================
# ALERT ACTIONS LOG (owner request 6 Dec 2026)
# ============================================================
# One list for every action taken for an alert: each email (automation and
# classic rules, with its subject), each in-app notification of a classic
# rule, and each other automation action (task, escalation, acknowledgement
# request, report). An automation EMAIL action is shown through its emails;
# it is listed itself only when it did not complete (no email to show).
# Nothing is sent from here; a failed email is retried only by a person.

STATUS_GROUPS = {"PENDING": ("PENDING", "SENDING", "RUNNING"), "COMPLETED": ("SENT", "DELIVERED", "SUCCEEDED", "SKIPPED"),
                 "FAILED": ("FAILED",)}
DELIVERY_TEMPLATE_LABELS = {"ESCALATION": "Escalation email", "ACK_REMINDER": "Acknowledgement reminder",
                            "RECOVERY": "Recovery email", "TEST": "Test email"}


def _execution_recipient(ex: AlertActionExecution, names: dict) -> str | None:
    result = ex.result or {}
    people = result.get("notified") or result.get("requested_from") or result.get("reminded") or []
    if result.get("assigned_to"):
        people = [result["assigned_to"]]
    if people:
        shown = [names.get(("u", p)) or f"User #{p}" for p in people[:4]]
        return ", ".join(shown) + (f" and {len(people) - 4} more" if len(people) > 4 else "")
    if result.get("title"):
        return result["title"]
    return None


@router.get("/activity")
def list_activity(status: Literal["PENDING", "COMPLETED", "FAILED"] | None = None,
                  channel: Literal["EMAIL", "OTHER"] | None = None,
                  page: int = Query(default=1, ge=1, le=200), page_size: int = Query(default=25, ge=1, le=100),
                  db: Session = Depends(get_db), user: User = Depends(mgr)):
    from app.models.campus import Campus
    from app.models.kitchen_ops import AlertActionRun
    from app.services import alert_email

    campus_id = user.campus_id
    statuses = STATUS_GROUPS.get(status) if status else None
    need = page * page_size
    rows: list[dict] = []
    total = 0
    names = {("u", i): n for i, n in db.query(User.id, User.full_name).filter(User.campus_id == campus_id)}

    # 1. Emails of automation rules (and SMTP tests).
    if channel in (None, "EMAIL"):
        query = (db.query(EmailDelivery, Alert.title, Alert.severity).outerjoin(Alert, Alert.id == EmailDelivery.alert_id)
                 .filter(EmailDelivery.campus_id == campus_id))
        if statuses:
            query = query.filter(EmailDelivery.status.in_(statuses))
        total += query.count()
        for d, title, severity in query.order_by(EmailDelivery.created_at.desc(), EmailDelivery.id.desc()).limit(need):
            rows.append({"key": f"email:{d.id}", "id": d.id, "kind": "EMAIL", "channel": "EMAIL",
                         "action": DELIVERY_TEMPLATE_LABELS.get(d.template, "Send email"),
                         "alert_id": d.alert_id, "alert_title": title, "severity": severity,
                         "recipient": names.get(("u", d.recipient_user_id)), "recipient_email": d.recipient_email,
                         "external": d.recipient_user_id is None and d.template != "TEST",
                         "subject": d.subject, "status": d.status, "attempts": d.attempts, "error": d.last_error,
                         "at": iso(d.sent_at or d.sending_started_at or d.created_at), "created_at": iso(d.created_at),
                         "can_retry": d.status == "FAILED"})

    # 2. Classic rules: one row per email or in-app notification.
    query = (db.query(AlertActionRun, Alert, AlertRule.condition_type)
             .join(Alert, Alert.id == AlertActionRun.alert_id).join(AlertRule, AlertRule.id == Alert.rule_id)
             .filter(AlertActionRun.campus_id == campus_id))
    if channel == "EMAIL":
        query = query.filter(AlertActionRun.channel == "EMAIL")
    elif channel == "OTHER":
        query = query.filter(AlertActionRun.channel == "IN_APP")
    if statuses:
        query = query.filter(AlertActionRun.status.in_(statuses))
    total += query.count()
    campus = db.query(Campus.name).filter(Campus.id == campus_id).scalar() or "Campus"
    for r, alert, kind in query.order_by(AlertActionRun.created_at.desc(), AlertActionRun.id.desc()).limit(need):
        email = r.channel == "EMAIL"
        rows.append({"key": f"run:{r.id}", "id": r.id, "kind": "CLASSIC", "channel": r.channel,
                     "action": ("Email Kitchen Manager" if r.action_type == "NOTIFY_MANAGER" else "Send email") if email
                     else ("Notify Kitchen Manager" if r.action_type == "NOTIFY_MANAGER" else "In-app notification"),
                     "alert_id": alert.id, "alert_title": alert.title, "severity": alert.severity,
                     "recipient": names.get(("u", r.recipient_user_id)), "recipient_email": r.recipient_email,
                     "external": False,
                     "subject": templates.default_subject("ALERT", severity=alert.severity, title=alert.title,
                                                          campus=campus,
                                                          category=alert_email.CLASSIC_CATEGORY.get(kind))
                     if email else None,
                     "status": r.status, "attempts": r.attempts, "error": r.error,
                     "at": iso(r.completed_at or r.created_at), "created_at": iso(r.created_at),
                     "can_retry": email and r.status == "FAILED"})

    # 3. Other automation actions (tasks, in-app, escalation, acknowledgement,
    #    reports), and email actions that did not complete.
    if channel in (None, "OTHER", "EMAIL"):
        query = (db.query(AlertActionExecution, Alert.title, Alert.severity)
                 .join(Alert, Alert.id == AlertActionExecution.alert_id)
                 .filter(AlertActionExecution.campus_id == campus_id))
        not_email = AlertActionExecution.action_type != "EMAIL"
        unfinished_email = (AlertActionExecution.action_type == "EMAIL") & (AlertActionExecution.status != "SUCCEEDED")
        if channel == "OTHER":
            query = query.filter(not_email)
        elif channel == "EMAIL":
            query = query.filter(unfinished_email)
        else:
            query = query.filter(or_(not_email, unfinished_email))
        if statuses:
            query = query.filter(AlertActionExecution.status.in_(statuses))
        total += query.count()
        for ex, title, severity in query.order_by(AlertActionExecution.created_at.desc(),
                                                  AlertActionExecution.id.desc()).limit(need):
            rows.append({"key": f"exec:{ex.id}", "id": ex.id, "kind": "EXECUTION",
                         "channel": "EMAIL" if ex.action_type == "EMAIL" else "OTHER",
                         "action": action_service.ACTION_LABELS.get(ex.action_type, ex.action_type)
                         + (f" (level {(ex.config or {}).get('level')})" if ex.action_type == "ESCALATE" else ""),
                         "alert_id": ex.alert_id, "alert_title": title, "severity": severity,
                         "recipient": _execution_recipient(ex, names), "recipient_email": None, "external": False,
                         "subject": None, "status": ex.status, "attempts": ex.attempts, "error": ex.error,
                         "at": iso(ex.finished_at or ex.started_at or ex.scheduled_for),
                         "created_at": iso(ex.created_at), "can_retry": ex.status == "FAILED"})

    rows.sort(key=lambda r: (r["created_at"] or "", r["key"]), reverse=True)
    items = rows[(page - 1) * page_size: page * page_size]
    counts = {"sent": 0, "pending": 0, "failed": 0, "other": 0}
    for model, column, kind in ((EmailDelivery, EmailDelivery.status, "email"),
                                (AlertActionRun, AlertActionRun.status, "run")):
        for value, n in db.query(column, func.count()).filter(model.campus_id == campus_id).group_by(column):
            if value == "SENT":
                counts["sent"] += n
            elif value in ("PENDING", "SENDING"):
                counts["pending"] += n
            elif value == "FAILED":
                counts["failed"] += n
            elif value == "DELIVERED":
                counts["other"] += n
    for value, n in (db.query(AlertActionExecution.status, func.count())
                     .filter(AlertActionExecution.campus_id == campus_id, AlertActionExecution.action_type != "EMAIL")
                     .group_by(AlertActionExecution.status)):
        if value in ("PENDING", "RUNNING"):
            counts["pending"] += n
        elif value == "FAILED":
            counts["failed"] += n
        else:
            counts["other"] += n
    return {"total": total, "page": page, "page_size": page_size, "items": items, "counts": counts,
            "email_configured": email_core.is_email_configured()}
