"""Campus ERP headcount integration (contract implemented 5 Dec 2026).

Contract (the campus headcount API, as served by mocks/headcount_mock_api.py):

  GET {base_url}/api/headcount?days=N
  -> {"campus": "<ERP campus code>", "data": [
        {"date": "YYYY-MM-DD", "meal_session": "Breakfast|Lunch|Snacks|Dinner",
         "headcount": <int>}, ...]}

The last N days up to today. A token, when ERP_HEADCOUNT_API_TOKEN is set,
is sent as "Authorization: Bearer"; it is optional (the mock needs none).

What a sync does, per campus (configuration in campus_integrations):
- fetches the requested dates, validates every record (unknown sessions,
  bad dates, negative or absurd counts are skipped and counted);
- maps each record to the campus's meal record for that date and session
  (the same row the Headcount form writes) and sets its EXPECTED students;
  staff, guests and actual counts are never touched;
- creates the record when there is none; updates it only while it still
  holds exactly what the last sync wrote (OPEN, no actual counts, the
  expected students unchanged since the import); a record a person entered,
  edited, counted, closed or cancelled is kept as it is and reported;
- remembers each applied record per campus by its key (date|session) and a
  hash of its content (erp_headcount_imports), so repeated or overlapping
  syncs never apply a record twice; syncs of one campus run one at a time
  (row lock on the integration);
- records every run (erp_sync_runs) with counts and a cleaned error, and the
  integration's last-sync time and status.

Interim rules (not client decisions): the ERP's campus code is shown, not
matched (each campus has its own configured URL; storing an expected code
would need a new column); ERP headcount = expected students.
"""

import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.platform import CampusIntegration, ErpHeadcountImport, ErpSyncRun

KIND = "ERP_HEADCOUNT"
CONTRACT = "headcount-v1"
SESSIONS = {"breakfast": "BREAKFAST", "lunch": "LUNCH", "snacks": "SNACKS", "snack": "SNACKS", "dinner": "DINNER"}
MAX_COUNT = 100000
SOURCE_REMARK = "Expected students from the campus headcount API."


class ErpError(Exception):
    """Base class; messages are safe to store and show."""


class NotConfigured(ErpError):
    pass


class TransportError(ErpError):
    pass


# ---------- status ----------

def credential_set() -> bool:
    return bool(settings.ERP_HEADCOUNT_API_TOKEN)


def status_of(integration: CampusIntegration | None) -> dict:
    """What the platform and the campus show. Never includes a secret."""
    base_url = integration.base_url if integration else None
    if not integration or not base_url:
        state, label = "NOT_CONFIGURED", "Headcount API not configured"
    elif not integration.is_enabled:
        state, label = "DISABLED", "Configured, switched off"
    else:
        state, label = "READY", "Connected: headcounts sync automatically"
    return {
        "kind": KIND, "state": state, "label": label,
        "enabled": bool(integration and integration.is_enabled),
        "base_url": base_url, "credential": "set" if credential_set() else "not set",
        "timeout_seconds": integration.timeout_seconds if integration else 15,
        "max_retries": integration.max_retries if integration else 2,
        "last_sync_at": integration.last_sync_at if integration else None,
        "last_sync_status": integration.last_sync_status if integration else None,
        "last_error": integration.last_error if integration else None,
        "contract": CONTRACT,
    }


# ---------- transport ----------

def redact(message: str) -> str:
    """Removes the credential and anything that looks like one."""
    token = settings.ERP_HEADCOUNT_API_TOKEN
    if token:
        message = message.replace(token, "[redacted]")
    message = re.sub(r"(?i)(authorization|token|api[_-]?key|password|secret)\s*[:=]\s*\S+", r"\1=[redacted]", message)
    message = re.sub(r"//[^/@\s]+@", "//[redacted]@", message)  # user:pass@host
    return message[:500]


@dataclass
class Transport:
    """HTTP with timeout and bounded retries. The authentication header and
    paths are supplied by the contract implementation, not invented here."""
    base_url: str
    timeout_seconds: float
    max_retries: int
    sleep: Callable[[float], None] = time.sleep
    client_factory: Callable[..., httpx.Client] = httpx.Client

    def get_json(self, path: str, *, params: dict | None = None, headers: dict | None = None) -> Any:
        url = self.base_url.rstrip("/") + "/" + path.lstrip("/")
        last = "no attempt made"
        for attempt in range(self.max_retries + 1):
            try:
                with self.client_factory(timeout=self.timeout_seconds) as client:
                    response = client.get(url, params=params, headers=headers or {})
                if response.status_code == 429 or response.status_code >= 500:
                    last = f"ERP answered HTTP {response.status_code}"
                elif response.status_code >= 400:
                    raise TransportError(f"ERP refused the request (HTTP {response.status_code})")
                else:
                    try:
                        return response.json()
                    except ValueError:
                        raise TransportError("ERP answer was not valid JSON") from None
            except httpx.TimeoutException:
                last = f"ERP did not answer within {self.timeout_seconds:g} s"
            except httpx.HTTPError as exc:
                last = redact(f"ERP connection failed: {type(exc).__name__}")
            if attempt < self.max_retries:
                self.sleep(min(2 ** attempt, 8))
        raise TransportError(redact(f"{last} (after {self.max_retries + 1} attempts)"))


# ---------- idempotency ----------

@dataclass(frozen=True)
class HeadcountRecord:
    """A validated ERP record, in application terms."""
    external_key: str
    meal_date: date
    session: str          # BREAKFAST | LUNCH | SNACKS | DINNER
    count: int

    def content_hash(self) -> str:
        body = json.dumps({"d": self.meal_date.isoformat(), "s": self.session, "c": self.count}, sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()


def key_of(on: date, session: str) -> str:
    return f"{on.isoformat()}|{session}"


def plan_imports(db: Session, campus_id: int, records: list[HeadcountRecord]) -> dict[str, list[HeadcountRecord]]:
    """Splits records into new / already applied / changed since applied,
    dropping duplicates within the batch (the first wins)."""
    seen: dict[str, HeadcountRecord] = {}
    duplicates: list[HeadcountRecord] = []
    for record in records:
        if record.external_key in seen:
            duplicates.append(record)
        else:
            seen[record.external_key] = record
    applied = dict(db.query(ErpHeadcountImport.external_key, ErpHeadcountImport.payload_hash)
                   .filter(ErpHeadcountImport.campus_id == campus_id,
                           ErpHeadcountImport.external_key.in_(list(seen) or [""])))
    out: dict[str, list[HeadcountRecord]] = {"new": [], "unchanged": [], "changed": [], "duplicate": duplicates}
    for key, record in seen.items():
        if key not in applied:
            out["new"].append(record)
        elif applied[key] == record.content_hash():
            out["unchanged"].append(record)
        else:
            out["changed"].append(record)
    return out


# ---------- the contract ----------

def auth_headers() -> dict:
    token = settings.ERP_HEADCOUNT_API_TOKEN
    return {"Authorization": f"Bearer {token}"} if token else {}


def fetch_headcounts(transport: Transport, date_from: date, date_to: date) -> Any:
    """The API serves the last N days up to its today."""
    from app.core.clock import campus_today

    days = max(1, min(365, (campus_today() - date_from).days + 1))
    return transport.get_json("api/headcount", params={"days": days}, headers=auth_headers())


@dataclass
class Batch:
    campus_label: str | None
    records: list[HeadcountRecord]
    rejected: int


def validate(raw: Any, date_from: date, date_to: date) -> Batch:
    """Keeps the well-formed records inside the requested dates; anything
    else is counted as rejected. A malformed answer is an error."""
    if not isinstance(raw, dict) or not isinstance(raw.get("data"), list):
        raise TransportError("The headcount API answered in an unexpected format (no data list).")
    label = raw.get("campus")
    label = str(label).strip()[:100] if isinstance(label, (str, int)) and str(label).strip() else None
    records: list[HeadcountRecord] = []
    rejected = 0
    for item in raw["data"][:5000]:
        try:
            on = date.fromisoformat(str(item["date"]))
            session = SESSIONS[str(item["meal_session"]).strip().lower()]
            count = item["headcount"]
            if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= MAX_COUNT:
                raise ValueError("count")
        except (KeyError, TypeError, ValueError):
            rejected += 1
            continue
        if date_from <= on <= date_to:
            records.append(HeadcountRecord(key_of(on, session), on, session, count))
    return Batch(label, records, rejected)


@dataclass
class Actor:
    """Who a sync acts as on campus records (audit and created_by): the
    campus user who triggered it, or a platform account for that campus."""
    id: int
    campus_id: int


def audit(db: Session, actor: Actor, action: str, entity_id: int, details: dict) -> None:
    from fastapi.encoders import jsonable_encoder

    from app.models.audit_log import AuditLog

    db.add(AuditLog(campus_id=actor.campus_id, user_id=actor.id, action=action, entity_type="MEAL_RECORD",
                    entity_id=entity_id, details=jsonable_encoder({**details, "source": KIND})))


def apply_record(db: Session, actor: Actor, record: HeadcountRecord, previous_hash: str | None) -> str:
    """created | updated | kept (a person's data) | no_session. Flushes, never commits."""
    from app.api.routes import outsourced
    from app.api.routes.meals import STANDARD_SESSIONS, find_standard_session
    from app.models.master_data import MealSession
    from app.models.meals import MealRecord

    campus_id = actor.campus_id
    session, exists = find_standard_session(db, campus_id, record.session)
    if session is None:
        if exists:
            return "no_session"              # deactivated by the campus: never reactivated here
        session = MealSession(campus_id=campus_id, name=STANDARD_SESSIONS[record.session][0], is_active=True)
        db.add(session)
        db.flush()
    outsourced.lock_session(db, campus_id, session.id)
    live = outsourced.live_meal_record(db, campus_id, record.meal_date, session.id, lock=True)
    if live is None and previous_hash is not None:
        return "kept"                        # imported before, then cancelled by a person: never re-created
    if live is None:
        live = MealRecord(campus_id=campus_id, meal_date=record.meal_date, meal_session_id=session.id, status="OPEN",
                          expected_students=record.count, expected_staff=0, expected_guests=0,
                          remarks=SOURCE_REMARK, created_by=actor.id)
        db.add(live)
        db.flush()
        audit(db, actor, "CREATE", live.id, {"meal_date": record.meal_date.isoformat(), "meal_session_id": session.id,
                                             "expected_students": record.count})
        outsourced.attach_received(db, actor, live)
        return "created"
    untouched = (previous_hash is not None and live.status == "OPEN" and live.actual_students is None
                 and HeadcountRecord(record.external_key, record.meal_date, record.session,
                                     live.expected_students).content_hash() == previous_hash)
    if not untouched:
        return "kept"
    if live.expected_students != record.count:
        before = live.expected_students
        live.expected_students = record.count
        live.updated_at = datetime.now(timezone.utc)
        audit(db, actor, "UPDATE", live.id, {"expected_students": {"before": before, "after": record.count}})
    return "updated"


# ---------- one sync ----------

def sync_campus(db: Session, campus_id: int, triggered_by: int | None, date_from: date, date_to: date) -> ErpSyncRun:
    """Runs one sync and records it (flushed; the caller commits). Syncs of
    one campus are serialised by a lock on its integration row."""
    integration = (db.query(CampusIntegration)
                   .filter(CampusIntegration.campus_id == campus_id, CampusIntegration.kind == KIND)
                   .with_for_update().first())
    run = ErpSyncRun(campus_id=campus_id, status="RUNNING", triggered_by=triggered_by)
    db.add(run)
    db.flush()
    status = status_of(integration)
    try:
        if status["state"] == "NOT_CONFIGURED":
            raise NotConfigured("The headcount API is not configured for this campus (a base URL is needed).")
        if status["state"] == "DISABLED":
            raise NotConfigured("The headcount API is switched off for this campus.")
        if triggered_by is None:
            raise NotConfigured("A sync needs the person who started it.")
        transport = Transport(integration.base_url, integration.timeout_seconds, integration.max_retries)
        batch = validate(fetch_headcounts(transport, date_from, date_to), date_from, date_to)
        plan = plan_imports(db, campus_id, batch.records)
        previous = dict(db.query(ErpHeadcountImport.external_key, ErpHeadcountImport.payload_hash)
                        .filter(ErpHeadcountImport.campus_id == campus_id,
                                ErpHeadcountImport.external_key.in_([r.external_key for r in plan["changed"]] or [""])))
        actor = Actor(triggered_by, campus_id)
        applied = kept = 0
        for record in plan["new"] + plan["changed"]:
            outcome = apply_record(db, actor, record, previous.get(record.external_key))
            if outcome in ("created", "updated"):
                applied += 1
                row = (db.query(ErpHeadcountImport).filter(ErpHeadcountImport.campus_id == campus_id,
                                                          ErpHeadcountImport.external_key == record.external_key).first())
                if row is None:
                    db.add(ErpHeadcountImport(campus_id=campus_id, external_key=record.external_key,
                                              payload_hash=record.content_hash(), sync_run_id=run.id))
                else:
                    row.payload_hash, row.sync_run_id, row.applied_at = record.content_hash(), run.id, datetime.now(timezone.utc)
            else:
                kept += 1
        db.flush()
        run.records_received = len(batch.records) + batch.rejected
        run.records_applied = applied
        run.records_skipped = run.records_received - applied
        run.status = "SUCCEEDED"
        run.error = (f"{kept} kept as entered by a person; {batch.rejected} invalid record(s) skipped."
                     if kept or batch.rejected else None)
        if batch.campus_label:
            run.error = ((run.error + " ") if run.error else "") + f"ERP campus: {batch.campus_label}."
    except NotConfigured as exc:
        run.status, run.error = "NOT_CONFIGURED", redact(str(exc))
    except ErpError as exc:
        run.status, run.error = "FAILED", redact(str(exc))
    run.finished_at = datetime.now(timezone.utc)
    if integration:
        integration.last_sync_at, integration.last_sync_status = run.finished_at, run.status
        integration.last_error = run.error if run.status != "SUCCEEDED" else None
    return run
