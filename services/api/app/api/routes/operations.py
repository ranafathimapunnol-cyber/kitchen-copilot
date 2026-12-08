"""Operations (owner request 4 Dec 2026): live operational alerts, the
operational dashboard, analysis pages and read-only administration
information. Every query is scoped to the session's campus; each section
follows the viewer's permissions (STAFF only by their grants)."""

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_permission, require_roles, user_has_permission
from app.api.routes.headcount_sync import integration_of
from app.core.clock import campus_today, utc_iso
from app.core.config import settings
from app.core.email import is_email_configured
from app.db.session import get_db
from app.models.campus import Campus
from app.models.user import User, UserRole
from app.services import erp_headcount, operations, operations_dashboard

router = APIRouter(prefix="/api/operations", tags=["Operations"])
MAX_DAYS = 366
IssueType = Literal["LOW_STOCK", "EXPIRING", "EXPIRED", "NOT_RECEIVED", "OVERDUE_DELIVERY", "DELAYED_DELIVERY",
                    "OVERDUE_TASK", "PENDING_APPROVAL"]


def period(date_from: date | None, date_to: date | None) -> tuple[date, date, date]:
    today = campus_today()
    end = date_to or today
    start = date_from or end - timedelta(days=29)
    if start > end:
        raise HTTPException(status_code=422, detail="The start date must be on or before the end date.")
    if (end - start).days >= MAX_DAYS:
        raise HTTPException(status_code=422, detail="Choose a period of one year or less.")
    return start, end, today


def alert_reader(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
    if user_has_permission(db, user, "alert.read"):
        return user
    raise HTTPException(status_code=403, detail="This permission has not been assigned to you.")


@router.get("/alerts")
def operational_alerts(type: IssueType | None = None, db: Session = Depends(get_db),
                       user: User = Depends(alert_reader)):
    """Every condition that needs attention now, computed from live records,
    so the same unresolved condition is listed once."""
    found = operations.current_issues(db, user.campus_id)
    counts: dict[str, int] = {}
    for i in found:
        counts[i["type"]] = counts.get(i["type"], 0) + 1
    if type:
        found = [i for i in found if i["type"] == type]
    severities: dict[str, int] = {}
    for i in found:
        severities[i["severity"]] = severities.get(i["severity"], 0) + 1
    return {"items": found, "counts": counts, "severities": severities,
            "labels": operations.TYPE_LABELS, "checked_at": campus_today().isoformat()}


@router.get("/dashboard")
def operations_dashboard_data(date_from: date | None = None, date_to: date | None = None,
                              db: Session = Depends(get_db), user: User = Depends(require_permission("dashboard.read"))):
    start, end, today = period(date_from, date_to)
    return operations_dashboard.build(db, user, start, end, today, lambda code: user_has_permission(db, user, code))


@router.get("/analysis/{topic}")
def analysis(topic: Literal["headcount", "inventory", "purchases", "outsourced", "consumption"],
             date_from: date | None = None, date_to: date | None = None,
             db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not user_has_permission(db, user, operations_dashboard.ANALYSIS_TOPICS[topic]):
        raise HTTPException(status_code=403, detail="This permission has not been assigned to you.")
    start, end, today = period(date_from, date_to)
    return operations_dashboard.analysis(db, user, topic, start, end, today)


# ------------------------------------------------------------
# Administration (ADMIN): read-only campus, ERP and system information
# ------------------------------------------------------------

admins = require_roles(UserRole.ADMIN)


@router.get("/admin/campus")
def campus_settings(db: Session = Depends(get_db), admin: User = Depends(admins)):
    campus = db.get(Campus, admin.campus_id)
    roles = dict(db.query(User.role, func.count(User.id)).filter(User.campus_id == admin.campus_id,
                                                                 User.is_active.is_(True)).group_by(User.role))
    return {"name": campus.name, "code": campus.code, "is_active": campus.is_active,
            "active_users": {r.value if hasattr(r, "value") else r: n for r, n in roles.items()},
            "timezone": "Asia/Kolkata (campus calendar)", "today": campus_today().isoformat()}


@router.get("/admin/erp")
def erp_integration(db: Session = Depends(get_db), admin: User = Depends(admins)):
    """This campus's headcount API status (read-only; a Super Admin sets the
    URL and switch in the platform console)."""
    status = erp_headcount.status_of(integration_of(db, admin.campus_id))
    synced = utc_iso(status["last_sync_at"]) if status["last_sync_at"] else None
    if status["state"] == "READY":
        return {"provider": "HEADCOUNT_API", "connected": True, "state": status["state"],
                "headcount_source": "The campus headcount API (synced automatically on the Headcount page)",
                "note": "Breakfast, Lunch, Snacks and Dinner headcounts are fetched automatically and saved as "
                        "each meal's expected students. Counts entered or changed by a person are never overwritten.",
                "last_sync_at": synced, "last_sync_status": status["last_sync_status"]}
    return {"provider": "MOCK", "connected": False, "state": status["state"],
            "headcount_source": "Mock ERP data — demonstration only (GET /api/meal-records/mock-headcount)",
            "note": ("The headcount API is switched off for this campus. " if status["state"] == "DISABLED" else
                     "No headcount API is connected for this campus. ")
                    + "Headcounts are entered by hand or loaded from clearly labelled mock data that is never "
                      "saved without review.",
            "last_sync_at": synced, "last_sync_status": status["last_sync_status"]}


@router.get("/admin/system")
def system_settings(db: Session = Depends(get_db), admin: User = Depends(admins)):
    try:
        revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:  # noqa: BLE001 - a database built without Alembic (tests)
        db.rollback()
        revision = None
    return {"app_version": settings.APP_VERSION, "database_revision": revision,
            "copilot_enabled": bool(settings.AGENT_ENABLED), "email_configured": is_email_configured(),
            "attachment_storage": settings.ATTACHMENT_STORAGE_BACKEND,
            "system_tasks_enabled": bool(settings.SYSTEM_TASKS_ENABLED),
            "system_task_interval_minutes": round(settings.SYSTEM_TASK_INTERVAL_SECONDS / 60, 1)}
