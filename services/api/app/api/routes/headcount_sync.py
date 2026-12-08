"""Automatic headcount from the campus headcount API (5 Dec 2026).

The Headcount page calls these for the signed-in person's campus only:

  GET  /api/headcount-sync        today's four sessions and the sync status
  POST /api/headcount-sync        sync today now (throttled), then the same

The sync itself is app/services/erp_headcount.py (create or update the
expected students of a session's meal record; a person's data is never
overwritten). ADMIN and KITCHEN_MANAGER only, as the Headcount page; the
API's URL and switch are set by a Super Admin in the platform console.
"""

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import require_roles, user_has_permission
from app.api.routes.meals import STANDARD_SESSIONS, find_standard_session
from app.core.clock import campus_today, utc_iso
from app.db.session import get_db
from app.models.campus import Campus
from app.models.meals import MealRecord
from app.models.platform import CampusIntegration, ErpHeadcountImport, ErpSyncRun
from app.models.user import User, UserRole
from app.services import erp_headcount as erp

router = APIRouter(prefix="/api/headcount-sync", tags=["Headcount sync"])

# A sync for a campus runs at most once a minute, whoever asks; the page
# refreshes every five minutes (frontend HEADCOUNT_REFRESH_MS).
MIN_SYNC_SECONDS = 60

managers = require_roles(UserRole.ADMIN, UserRole.KITCHEN_MANAGER)


def reader(user: User = Depends(managers), db: Session = Depends(get_db)) -> User:
    if not user_has_permission(db, user, "meal.read"):
        raise HTTPException(status_code=403, detail="You do not have permission to view headcounts.")
    return user


def integration_of(db: Session, campus_id: int) -> CampusIntegration | None:
    return (db.query(CampusIntegration)
            .filter(CampusIntegration.campus_id == campus_id, CampusIntegration.kind == erp.KIND).first())


def source_of(record: MealRecord, session: str, imports: dict[str, str]) -> str:
    """API: still what the sync wrote; EDITED: imported, then changed by a
    person; MANUAL: entered by a person."""
    key = erp.key_of(record.meal_date, session)
    if key not in imports:
        return "MANUAL"
    same = erp.HeadcountRecord(key, record.meal_date, session, record.expected_students).content_hash() == imports[key]
    return "API" if same else "EDITED"


def overview(db: Session, user: User, on: date) -> dict:
    campus = db.get(Campus, user.campus_id)
    integration = integration_of(db, user.campus_id)
    status = erp.status_of(integration)
    last = (db.query(ErpSyncRun).filter(ErpSyncRun.campus_id == user.campus_id)
            .order_by(ErpSyncRun.id.desc()).first())
    keys = [erp.key_of(on, s) for s in STANDARD_SESSIONS]
    imports = dict(db.query(ErpHeadcountImport.external_key, ErpHeadcountImport.payload_hash)
                   .filter(ErpHeadcountImport.campus_id == user.campus_id, ErpHeadcountImport.external_key.in_(keys)))
    sessions = []
    for key, (label, _aliases) in STANDARD_SESSIONS.items():
        session, _exists = find_standard_session(db, user.campus_id, key)
        record = None
        if session:
            record = (db.query(MealRecord).filter(MealRecord.campus_id == user.campus_id, MealRecord.meal_date == on,
                                                  MealRecord.meal_session_id == session.id,
                                                  MealRecord.status != "CANCELLED").first())
        actual = None
        if record and record.actual_students is not None:
            actual = (record.actual_students or 0) + (record.actual_staff or 0) + (record.actual_guests or 0)
        sessions.append({
            "session": key, "label": label, "meal_date": on.isoformat(),
            "record_id": record.id if record else None, "status": record.status if record else None,
            "expected_students": record.expected_students if record else None,
            "expected_total": (record.expected_students + record.expected_staff + record.expected_guests) if record else None,
            "actual_total": actual, "source": source_of(record, key, imports) if record else None,
        })
    ok_run = last is not None and last.status == "SUCCEEDED"
    return {
        "campus": {"id": campus.id, "name": campus.name, "code": campus.code},
        "meal_date": on.isoformat(),
        "integration": {"state": status["state"], "label": status["label"], "enabled": status["enabled"],
                        "last_sync_at": utc_iso(status["last_sync_at"]) if status["last_sync_at"] else None,
                        "last_sync_status": status["last_sync_status"]},
        "last_run": None if last is None else {
            "status": last.status, "started_at": utc_iso(last.started_at),
            "finished_at": utc_iso(last.finished_at) if last.finished_at else None,
            "received": last.records_received, "applied": last.records_applied, "skipped": last.records_skipped,
            # On a successful run this holds notes (records kept, ERP campus).
            "note": last.error if ok_run else None, "error": None if ok_run else last.error},
        "sessions": sessions,
    }


@router.get("")
def headcount_today(meal_date: date | None = Query(default=None), db: Session = Depends(get_db),
                    user: User = Depends(reader)):
    on = meal_date or campus_today()
    if abs((on - campus_today()).days) > 31:
        raise HTTPException(status_code=422, detail="Choose a date within a month of today.")
    return overview(db, user, on)


@router.post("")
def sync_today(db: Session = Depends(get_db), user: User = Depends(reader)):
    """Fetches today's headcounts for this campus, unless a sync ran in the
    last minute or the API is not set up (then nothing is fetched)."""
    today = campus_today()
    integration = integration_of(db, user.campus_id)
    state = erp.status_of(integration)["state"]
    recent = (integration is not None and integration.last_sync_at is not None
              and datetime.now(timezone.utc) - _aware(integration.last_sync_at) < timedelta(seconds=MIN_SYNC_SECONDS))
    synced = False
    if state == "READY" and not recent:
        try:
            erp.sync_campus(db, user.campus_id, user.id, today, today)
            db.commit()
            synced = True
        except IntegrityError:
            # Another sync or a person wrote the same session at the same
            # moment: nothing of this run is kept; the next refresh retries.
            db.rollback()
    return {**overview(db, user, today), "synced": synced,
            "skipped_reason": None if synced else ("not_configured" if state != "READY" else "recent")}


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
