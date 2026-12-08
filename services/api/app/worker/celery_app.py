"""Celery application for the automation engine.

Redis carries messages only; PostgreSQL holds every piece of work, so the
queue can be flushed or Redis restarted without losing anything (the next
tick re-queues whatever is due).

Queues: `rules` (rule evaluations), `actions` (alert actions), `email`
(SMTP deliveries) and `default` (the tick, system tasks, heartbeat), so a
slow mail server never delays rule evaluation.

    worker: celery -A app.worker.celery_app worker -Q default,rules,actions,email --concurrency 2
    beat:   celery -A app.worker.celery_app beat --schedule /tmp/celerybeat-schedule

Run exactly one Beat. A second Beat would only queue duplicate ticks: the
tick takes a PostgreSQL advisory lock, and every task re-checks its row's
status under a row lock, so duplicates do nothing.
"""

from celery import Celery
from kombu import Exchange, Queue

from app.core.config import settings

celery_app = Celery("kitchen_copilot", broker=settings.CELERY_BROKER_URL or "memory://",
                    backend=settings.CELERY_RESULT_BACKEND or None, include=["app.worker.tasks"])

celery_app.conf.update(
    # Each queue has its own exchange and routing key, so a message lands in
    # exactly one queue.
    task_queues=[Queue(name, Exchange(name, type="direct"), routing_key=name)
                 for name in ("default", "rules", "actions", "email")],
    task_default_queue="default",
    task_default_exchange="default",
    task_default_routing_key="default",
    task_routes={"automation.evaluate_rule": {"queue": "rules", "routing_key": "rules"},
                 "automation.run_execution": {"queue": "actions", "routing_key": "actions"},
                 "automation.send_email": {"queue": "email", "routing_key": "email"}},
    # A task is acknowledged after it finishes; a worker killed mid-task
    # has it redelivered (each task is idempotent).
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    task_time_limit=300,
    task_soft_time_limit=240,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 3600},
    timezone=settings.APP_TIMEZONE,
    enable_utc=True,
    worker_hijack_root_logger=False,
    beat_schedule={
        "automation-tick": {"task": "automation.tick", "schedule": float(max(settings.AUTOMATION_TICK_SECONDS, 15)),
                            "options": {"queue": "default", "expires": max(settings.AUTOMATION_TICK_SECONDS, 15)}},
        "automation-heartbeat": {"task": "automation.heartbeat", "schedule": 30.0,
                                 "options": {"queue": "default", "expires": 30}},
        **({"system-tasks": {"task": "automation.system_tasks",
                             "schedule": float(settings.SYSTEM_TASK_INTERVAL_SECONDS),
                             "options": {"queue": "default", "expires": settings.SYSTEM_TASK_INTERVAL_SECONDS}}}
           if settings.SYSTEM_TASKS_ENABLED and settings.SYSTEM_TASK_INTERVAL_SECONDS > 0 else {}),
    },
)
