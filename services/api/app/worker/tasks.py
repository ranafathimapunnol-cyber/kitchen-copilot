"""Celery tasks: thin wrappers that open a session and call the engine.

Retries: a database that is briefly unreachable (OperationalError) is
retried with exponential backoff, at most 5 times. Everything else is
handled inside the engine, which records failures and schedules its own
retries on the row (attempts, next attempt), so the database stays the
single record of what happened.
"""

import logging
import time

from sqlalchemy.exc import OperationalError

from app.db.session import SessionLocal
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)
HEARTBEAT_KEY = "kc:automation:heartbeat"
RETRY = {"autoretry_for": (OperationalError,), "retry_backoff": True, "retry_backoff_max": 300,
         "retry_jitter": True, "max_retries": 5}


def _run(fn, *args):
    db = SessionLocal()
    try:
        return fn(db, *args)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@celery_app.task(name="automation.evaluate_rule", **RETRY)
def evaluate_rule(rule_id: int, trigger: str = "SCHEDULE"):
    from app.services.automation.engine import evaluate_rule_task

    summary = _run(evaluate_rule_task, rule_id, trigger)
    return {k: v for k, v in (summary or {}).items() if k != "executions"}


@celery_app.task(name="automation.run_execution", **RETRY)
def run_execution(execution_id: int):
    from app.services.automation.engine import run_execution as run

    return _run(run, execution_id)


@celery_app.task(name="automation.send_email", **RETRY)
def send_email(delivery_id: int):
    from app.services.automation.mailer import deliver

    return _run(deliver, delivery_id)


@celery_app.task(name="automation.tick", **RETRY)
def tick():
    from app.services.automation.engine import tick as run

    return _run(run)


@celery_app.task(name="automation.system_tasks")
def system_tasks():
    """The system-task check (M8) that the API runs itself when there is no
    broker. sync_safely takes its own per-campus advisory lock."""
    from app.services.operations import sync_all_campuses

    sync_all_campuses(SessionLocal)


@celery_app.task(name="automation.heartbeat")
def heartbeat():
    """Written by a worker on Beat's schedule: a recent value proves both
    that Beat is scheduling and that a worker is consuming."""
    import redis

    from app.core.config import settings

    client = redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_timeout=5)
    client.set(HEARTBEAT_KEY, str(int(time.time())), ex=600)
