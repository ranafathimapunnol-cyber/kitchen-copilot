"""Hands automation work to Celery, or runs it at once when there is no broker.

PostgreSQL holds every piece of work (a rule's next evaluation, a PENDING
action execution, a PENDING email), so a message on the queue is only a
nudge: losing one never loses work, because the next tick finds anything
due and queues it again, and running one twice is harmless because every
handler locks its row and re-checks its status.

Without CELERY_BROKER_URL (automated tests, a machine without Redis) the
work runs immediately in a fresh session on the caller's database. Call
only after the caller's own transaction is committed.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.core.config import settings

logger = logging.getLogger(__name__)

EVALUATE_RULE = "automation.evaluate_rule"
RUN_EXECUTION = "automation.run_execution"
SEND_EMAIL = "automation.send_email"
QUEUES = {EVALUATE_RULE: "rules", RUN_EXECUTION: "actions", SEND_EMAIL: "email"}


def broker_enabled() -> bool:
    return bool(settings.CELERY_BROKER_URL)


def _inline(bind, name: str, args: tuple) -> None:
    from app.services.automation import engine, mailer

    runner = {EVALUATE_RULE: engine.evaluate_rule_task, RUN_EXECUTION: engine.run_execution,
              SEND_EMAIL: mailer.deliver}[name]
    session = Session(bind=bind, autoflush=False)
    try:
        runner(session, *args)
    except Exception:  # noqa: BLE001 - the work stays in the database for the next tick
        session.rollback()
        logger.exception("Automation work %s%s failed", name, args)
    finally:
        session.close()


def send(db: Session, name: str, *args) -> None:
    """Work due now. Work due later (an escalation level, an email retry)
    is not queued with a countdown: the tick queues it once it is due, so
    nothing waits in Redis where a restart or a visibility timeout could
    lose or repeat it."""
    if not broker_enabled():
        _inline(db.get_bind(), name, args)
        return
    try:
        from app.worker.celery_app import celery_app

        celery_app.send_task(name, args=list(args), queue=QUEUES[name])
    except Exception:  # noqa: BLE001 - broker down: the tick re-queues it from the database
        logger.warning("Could not queue %s%s; it will be picked up by the next tick", name, args)


def evaluate_rule(db: Session, rule_id: int, trigger: str) -> None:
    send(db, EVALUATE_RULE, rule_id, trigger)


def run_execution(db: Session, execution_id: int) -> None:
    send(db, RUN_EXECUTION, execution_id)


def send_email(db: Session, delivery_id: int) -> None:
    send(db, SEND_EMAIL, delivery_id)
