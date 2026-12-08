"""The automation engine: evaluates rules, raises and recovers alerts, runs
their actions and finds due work.

Evaluation of one rule (evaluate_rule):
  1. lock the rule row (FOR UPDATE SKIP LOCKED): two workers never evaluate
     the same rule at once; a disabled rule is never evaluated;
  2. fetch the data source's subjects and check the conditions, inside a
     savepoint, so a failure is recorded (RuleEvaluation FAILED, the rule's
     last_error) without affecting any other rule;
  3. for each matching subject, raise an alert unless the subject already
     has an unresolved alert, its dismissed alert has not recovered yet, or
     the cooldown since the last alert has not passed. The partial unique
     index on (rule_id, subject_key) is the final guard;
  4. recovery: an unresolved alert whose subject no longer matches is
     resolved automatically (recovered_at), its pending escalations and
     reminders are skipped, and a recovery notice is sent when the rule
     asks for one;
  5. one RuleEvaluation records what happened; everything commits together.
Each new alert gets one AlertActionExecution per action (unique
idempotency key), which run independently (run_execution).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import campus_today
from app.core.config import settings
from app.models.automation import AlertActionExecution, AlertRuleVersion, EmailDelivery, RuleEvaluation
from app.models.kitchen_ops import Alert, AlertRule
from app.services.automation import actions as action_service
from app.services.automation import conditions as cond
from app.services.automation import dispatch, mailer
from app.services.automation.sources import SOURCES, Scope, Subject

logger = logging.getLogger(__name__)
TICK_LOCK = 12003
DEFAULT_SCHEDULE_MINUTES = 60
GRACE_SECONDS = 30
BATCH = 500


def _now() -> datetime:
    return datetime.now(timezone.utc)


def aware(moment: datetime | None) -> datetime | None:
    """Stored times are UTC; SQLite returns them without the zone."""
    return moment.replace(tzinfo=timezone.utc) if moment and moment.tzinfo is None else moment


_ready = False


def ready(db: Session) -> bool:
    global _ready
    if not _ready:
        _ready = inspect(db.get_bind()).has_table("alert_action_executions")
    return _ready


# ============================================================
# RULE STATE
# ============================================================

def scope_for(rule: AlertRule, today: date) -> Scope:
    extra = (rule.conditions or {}).get("scope") or {}
    return Scope(campus_id=rule.campus_id, today=today, window_days=rule.window_days or 1, item_id=rule.item_id,
                 category_id=rule.category_id, staff_id=rule.staff_id, supplier_id=extra.get("supplier_id"),
                 meal_session_id=extra.get("meal_session_id"), rule_id=rule.id)


def snapshot(rule: AlertRule) -> dict:
    return {"name": rule.name, "description": rule.description, "data_source": rule.data_source,
            "conditions": rule.conditions, "window_days": rule.window_days, "schedule_minutes": rule.schedule_minutes,
            "cooldown_minutes": rule.cooldown_minutes, "actions": rule.actions, "severity": rule.severity,
            "notify_recovery": rule.notify_recovery, "is_enabled": rule.is_enabled, "item_id": rule.item_id,
            "category_id": rule.category_id, "staff_id": rule.staff_id}


def record_version(db: Session, rule: AlertRule, change: str, user_id: int | None) -> None:
    db.add(AlertRuleVersion(campus_id=rule.campus_id, rule_id=rule.id, version=rule.version, change=change,
                            snapshot=snapshot(rule), changed_by=user_id, changed_at=_now()))


# ============================================================
# COMPUTATION (no writes)
# ============================================================

@dataclass
class Computation:
    records: int
    subjects: list[Subject]
    matched: list[tuple[Subject, list[dict]]]


def compute(db: Session, rule: AlertRule, today: date) -> Computation:
    source = SOURCES[rule.data_source]
    records, subjects = source.fetch(db, scope_for(rule, today))
    matched = []
    for subject in subjects:
        hit, outcomes = cond.evaluate(rule.conditions, source.metrics, subject.values, today)
        if hit:
            matched.append((subject, outcomes))
    return Computation(records, subjects, matched)


def _explain(outcomes: list[dict]) -> str:
    met = [o for o in outcomes if o["met"]] or outcomes
    parts = [f"{o['label']} is {o['actual'] or 'not available'} "
             f"({cond.SYMBOLS[o['operator']]} {o['expected']})" for o in met]
    return "; ".join(parts)


def _blocked(db: Session, rule: AlertRule, key: str, now: datetime) -> str | None:
    """Why no new alert may be raised for this subject now, or None."""
    latest = (db.query(Alert).filter(Alert.rule_id == rule.id, Alert.subject_key == key)
              .order_by(Alert.id.desc()).first())
    if latest is None:
        return None
    if latest.status in ("OPEN", "ACKNOWLEDGED"):
        return "ALREADY_OPEN"
    if latest.status == "DISMISSED" and latest.recovered_at is None:
        return "DISMISSED"
    if rule.cooldown_minutes and aware(latest.triggered_at) > now - timedelta(minutes=rule.cooldown_minutes):
        return "COOLDOWN"
    return None


def preview(db: Session, rule: AlertRule) -> dict:
    """What the rule would do now, without doing any of it: the work runs in
    a savepoint that is always rolled back."""
    today, now = campus_today(), _now()
    source = SOURCES.get(rule.data_source)
    savepoint = db.begin_nested()
    try:
        # An OTHER source has no data to check: nothing matches, but the
        # actions and their recipients are still shown.
        result = compute(db, rule, today) if source else Computation(0, [], [])
        matches = []
        for subject, outcomes in result.matched[:100]:
            blocked = _blocked(db, rule, subject.key, now) if rule.id else None
            matches.append({"key": subject.key, "label": subject.label, "link": subject.link, "outcomes": outcomes,
                            "would_alert": blocked is None, "reason": blocked})
        plan = []
        for action in rule.actions or []:
            people = []
            for spec in ([lvl["recipients"] for lvl in action["levels"]] if action["type"] == "ESCALATE"
                         else [action.get("recipients")] if action.get("recipients") else []):
                people += action_service.resolve_recipients(db, rule.campus_id, spec)
            if action["type"] == "CREATE_TASK":
                from app.models.user import User

                person = db.get(User, action["assignee_id"])
                people += [person] if person else []
            unique = {p.id: p for p in people}
            plan.append({"type": action["type"], "label": action_service.ACTION_LABELS[action["type"]],
                         "recipients": [{"id": p.id, "name": p.full_name, "role": p.role.value,
                                         "has_email": bool(p.email)} for p in unique.values()],
                         "emails": action_service.external_addresses(list(unique.values()), action.get("emails"))
                         if action["type"] == "EMAIL" else [],
                         "config": action})
    finally:
        savepoint.rollback()
    expected = sum(1 for m in matches if m["would_alert"])
    if source is None:
        name = (rule.conditions or {}).get("other_source") or "Other"
        return {"source": f"Other: {name}", "subject": "record", "records_evaluated": 0, "subjects_evaluated": 0,
                "matches": 0, "matched": [], "expected_alerts": 0, "actions": plan, "manual_only": True,
                "conditions": "Not checked automatically: Kitchen Copilot has no data for this source.",
                "evaluated_for": today.isoformat()}
    return {"source": source.label, "subject": source.subject, "records_evaluated": result.records,
            "subjects_evaluated": len(result.subjects), "matches": len(result.matched), "matched": matches,
            "expected_alerts": expected, "actions": plan, "conditions": cond.describe(rule.conditions, source.metrics),
            "evaluated_for": today.isoformat()}


# ============================================================
# EVALUATION
# ============================================================

def _lock_rule(db: Session, rule_id: int) -> AlertRule | None:
    return (db.query(AlertRule).filter(AlertRule.id == rule_id).with_for_update(skip_locked=True)
            .populate_existing().one_or_none())


def close_pending(db: Session, alert: Alert, reason: str) -> int:
    """Skips the alert's escalations and reminders that have not run yet."""
    count = 0
    for ex in db.query(AlertActionExecution).filter(
            AlertActionExecution.alert_id == alert.id, AlertActionExecution.status == "PENDING",
            AlertActionExecution.action_type.in_(["ESCALATE", "ACK_REMINDER"])).with_for_update(skip_locked=True):
        ex.status, ex.result, ex.finished_at = "SKIPPED", {"reason": reason}, _now()
        count += 1
    return count


def evaluate_rule(db: Session, rule_id: int, trigger: str) -> dict | None:
    """Evaluates one rule and commits. Returns a summary with the executions
    due now, or None when there was nothing to do (busy, disabled, not due)."""
    now, today = _now(), campus_today()
    rule = _lock_rule(db, rule_id)
    if rule is None or not rule.is_enabled or rule.condition_type != "CUSTOM" or rule.data_source not in SOURCES:
        db.commit()
        return None
    if trigger == "SCHEDULE" and rule.next_evaluation_at and aware(rule.next_evaluation_at) > now:
        db.commit()
        return None
    evaluation = RuleEvaluation(campus_id=rule.campus_id, rule_id=rule.id, trigger=trigger, status="SUCCESS",
                                started_at=now)
    if trigger == "SCHEDULE" or rule.next_evaluation_at is None:
        rule.next_evaluation_at = now + timedelta(minutes=rule.schedule_minutes or DEFAULT_SCHEDULE_MINUTES)
    rule.last_evaluated_at = now
    try:
        with db.begin_nested():
            result = compute(db, rule, today)
    except Exception as exc:  # noqa: BLE001 - recorded on the rule; other rules are unaffected
        logger.exception("Automation rule %s could not be evaluated", rule.id)
        evaluation.status, evaluation.finished_at = "FAILED", _now()
        evaluation.error = f"The rule could not be evaluated ({type(exc).__name__})."[:300]
        rule.last_status, rule.last_error = "FAILED", evaluation.error
        db.add(evaluation)
        db.commit()
        return {"status": "FAILED", "executions": []}

    source = SOURCES[rule.data_source]
    due_now: list[int] = []
    created = []
    matched_keys = {s.key for s, _ in result.matched}
    for subject, outcomes in result.matched:
        if _blocked(db, rule, subject.key, now):
            continue
        context = {"source": rule.data_source, "subject": subject.label, "link": subject.link, "outcomes": outcomes,
                   "values": {k: cond.display(source.metrics[k], v) for k, v in subject.values.items()
                              if k in source.metrics},
                   "details": subject.details, "conditions": cond.describe(rule.conditions, source.metrics),
                   "window_days": rule.window_days if source.windowed else None, "rule_version": rule.version,
                   "trigger": trigger, "evaluated_for": today.isoformat()}
        alert = Alert(campus_id=rule.campus_id, rule_id=rule.id, subject_key=subject.key[:100],
                      title=f"{rule.name} — {subject.label}"[:200],
                      message=f"{subject.label}: {_explain(outcomes)}."[:2000],
                      severity=rule.severity, status="OPEN", context=context, triggered_at=now)
        try:
            with db.begin_nested():
                db.add(alert)
                db.flush()
                executions = action_service.plan(alert, rule, now)
                db.add_all(executions)
                db.flush()
        except IntegrityError:          # another evaluation raised it at the same moment
            continue
        created.append(alert.id)
        due_now += [e.id for e in executions if aware(e.scheduled_for) <= now]

    recovered = 0
    for alert in db.query(Alert).filter(Alert.rule_id == rule.id,
                                        Alert.status.in_(["OPEN", "ACKNOWLEDGED", "DISMISSED"]),
                                        Alert.recovered_at.is_(None)).with_for_update():
        if alert.subject_key in matched_keys:
            continue
        alert.recovered_at = now
        if alert.status == "DISMISSED":
            continue                    # stays dismissed; the subject may alert again
        alert.status, alert.resolved_at = "RESOLVED", now
        alert.resolution_note = "Resolved automatically: the condition is no longer met."
        close_pending(db, alert, "The alert recovered.")
        recovered += 1
        config = action_service.recovery_config(rule) if rule.notify_recovery else None
        if config:
            ex = AlertActionExecution(campus_id=rule.campus_id, alert_id=alert.id, rule_id=rule.id,
                                      rule_version=rule.version, action_index=-1, action_type="RECOVERY",
                                      config=config, idempotency_key=f"a{alert.id}:recovery", status="PENDING",
                                      attempts=0, max_attempts=settings.ACTION_MAX_ATTEMPTS, scheduled_for=now,
                                      created_at=now)
            try:
                with db.begin_nested():
                    db.add(ex)
                    db.flush()
                due_now.append(ex.id)
            except IntegrityError:
                pass

    evaluation.records_evaluated, evaluation.matches = result.records, len(result.matched)
    evaluation.alerts_created, evaluation.alerts_recovered = len(created), recovered
    evaluation.finished_at = _now()
    rule.last_status, rule.last_error = "SUCCESS", None
    db.add(evaluation)
    db.commit()
    return {"status": "SUCCESS", "evaluation_id": evaluation.id, "records_evaluated": result.records,
            "matches": len(result.matched), "alerts_created": created, "alerts_recovered": recovered,
            "executions": due_now}


def evaluate_rule_task(db: Session, rule_id: int, trigger: str) -> dict | None:
    """Evaluates, then hands the actions due now to the queue."""
    summary = evaluate_rule(db, rule_id, trigger)
    for execution_id in (summary or {}).get("executions", []):
        dispatch.run_execution(db, execution_id)
    return summary


# ============================================================
# ACTIONS
# ============================================================

def action_backoff_seconds(attempts: int) -> int:
    return min(30 * 2 ** max(attempts - 1, 0), 3600)


def run_execution(db: Session, execution_id: int) -> str | None:
    """Runs one due PENDING execution. Its effects (notifications, a task,
    email rows) commit together with SUCCEEDED, so a crash part-way leaves
    nothing half-done and the retry starts clean."""
    now = _now()
    ex = (db.query(AlertActionExecution).filter(AlertActionExecution.id == execution_id)
          .with_for_update(skip_locked=True).populate_existing().one_or_none())
    if ex is None or ex.status != "PENDING" or aware(ex.scheduled_for) > now:
        db.commit()
        return None
    ex.status, ex.started_at = "RUNNING", now
    ex.attempts += 1
    db.commit()

    error, retryable, deliveries = None, True, []
    try:
        ctx = action_service.Context(db, ex)
        status, result = action_service.HANDLERS[ex.action_type](ctx)
        ex.status, ex.result, ex.error, ex.finished_at = status, result, None, _now()
        deliveries = ctx.deliveries
        db.commit()
    except action_service.ActionFailed as exc:
        db.rollback()
        error, retryable = str(exc)[:300], exc.retryable
    except Exception as exc:  # noqa: BLE001 - recorded on the execution; nothing partial is kept
        db.rollback()
        logger.exception("Action execution %s failed", execution_id)
        error = f"The action failed unexpectedly ({type(exc).__name__}); it will be retried."[:300]
    if error is not None:
        ex = (db.query(AlertActionExecution).filter(AlertActionExecution.id == execution_id).with_for_update()
              .populate_existing().one())
        ex.error = error
        if retryable and ex.attempts < ex.max_attempts:
            ex.status, ex.scheduled_for = "PENDING", _now() + timedelta(seconds=action_backoff_seconds(ex.attempts))
        else:
            ex.status, ex.finished_at = "FAILED", _now()
        status = ex.status
        db.commit()
        return status
    for delivery_id in deliveries:
        dispatch.send_email(db, delivery_id)
    return ex.status


def retry_execution(db: Session, ex: AlertActionExecution, user_id: int) -> None:
    from app.models.audit_log import AuditLog

    ex.status, ex.scheduled_for, ex.finished_at = "PENDING", _now(), None
    ex.max_attempts = max(ex.max_attempts, ex.attempts + 1)
    db.add(AuditLog(campus_id=ex.campus_id, user_id=user_id, action="RETRY", entity_type="ALERT_ACTION_EXECUTION",
                    entity_id=ex.id, details={"attempts": ex.attempts, "previous_error": ex.error}))
    db.commit()


# ============================================================
# SCHEDULING
# ============================================================

def tick(db: Session) -> dict:
    """Finds due work and queues it; recovers work a stopped worker left
    behind. One tick at a time across all schedulers (advisory lock)."""
    if not settings.AUTOMATION_ENABLED or not ready(db):
        return {"skipped": True}
    if db.get_bind().dialect.name == "postgresql" and not db.execute(
            text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": TICK_LOCK}).scalar():
        db.rollback()
        return {"skipped": True}
    now = _now()
    grace = now - timedelta(seconds=GRACE_SECONDS)
    cutoff = now - timedelta(seconds=settings.AUTOMATION_STALE_SECONDS)
    rules = [r for (r,) in db.query(AlertRule.id).filter(
        AlertRule.condition_type == "CUSTOM", AlertRule.is_enabled.is_(True),
        (AlertRule.next_evaluation_at.is_(None)) | (AlertRule.next_evaluation_at <= now))
        .order_by(AlertRule.next_evaluation_at.nullsfirst(), AlertRule.id).limit(BATCH)]
    stale_runs = 0
    for ex in db.query(AlertActionExecution).filter(AlertActionExecution.status == "RUNNING",
                                                    AlertActionExecution.started_at < cutoff).with_for_update(
            skip_locked=True):
        # Nothing of a RUNNING execution is committed until it succeeds, so
        # running it again is safe.
        ex.error = "The worker stopped while running this action."
        ex.status = "PENDING" if ex.attempts < ex.max_attempts else "FAILED"
        ex.scheduled_for = now
        stale_runs += 1
    stale_emails = mailer.fail_stale(db, now)
    executions = [e for (e,) in db.query(AlertActionExecution.id).filter(
        AlertActionExecution.status == "PENDING", AlertActionExecution.scheduled_for <= grace)
        .order_by(AlertActionExecution.scheduled_for).limit(BATCH)]
    emails = [d for (d,) in db.query(EmailDelivery.id).filter(
        EmailDelivery.status == "PENDING",
        ((EmailDelivery.next_attempt_at.is_(None)) & (EmailDelivery.created_at <= grace))
        | (EmailDelivery.next_attempt_at <= now)).order_by(EmailDelivery.id).limit(BATCH)]
    db.commit()
    for rule_id in rules:
        dispatch.evaluate_rule(db, rule_id, "SCHEDULE")
    for execution_id in executions:
        dispatch.run_execution(db, execution_id)
    for delivery_id in emails:
        dispatch.send_email(db, delivery_id)
    return {"rules": len(rules), "executions": len(executions), "emails": len(emails), "stale_runs": stale_runs,
            "stale_emails": stale_emails}


def on_change(db: Session, campus_id: int, kind: str) -> None:
    """After a committed write of `kind`: re-evaluates the campus's enabled
    automation rules whose data source that change can affect."""
    if not settings.AUTOMATION_ENABLED or not ready(db):
        return
    rules = db.query(AlertRule.id, AlertRule.data_source).filter(
        AlertRule.campus_id == campus_id, AlertRule.condition_type == "CUSTOM", AlertRule.is_enabled.is_(True)).all()
    db.commit()
    for rule_id, source in rules:
        if source in SOURCES and kind in SOURCES[source].events:
            dispatch.evaluate_rule(db, rule_id, "EVENT")
