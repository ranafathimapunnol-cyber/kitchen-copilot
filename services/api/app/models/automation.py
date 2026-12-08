"""Alert and automation engine (migration d4a7e1c9b2f5, M10, Dec 2026).

PostgreSQL is the source of truth; Celery and Redis only carry work.

- AlertRuleVersion   every saved state of an automation rule (version history).
- RuleEvaluation     one evaluation of one rule: when, why (schedule, event,
                     manual), how many records were looked at, how many
                     matched, the alerts created and recovered, and any error.
- AlertActionExecution  one configured action for one alert (or one
                     escalation level, reminder or recovery notice). Its own
                     status, attempts and result, so one failed action never
                     hides the others. `idempotency_key` is unique: the same
                     action for the same alert can never run twice.
- EmailDelivery      one email to one recipient. SENT means the SMTP server
                     accepted it (not that it reached or was read in the
                     inbox). `idempotency_key` is unique; SENDING is the
                     short window while the server is being contacted.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.master_data import CampusScoped

EVALUATION_TRIGGERS = ("SCHEDULE", "EVENT", "MANUAL", "ACTIVATION")
EVALUATION_STATUSES = ("SUCCESS", "FAILED", "SKIPPED")
ACTION_KINDS = ("EMAIL", "IN_APP", "CREATE_TASK", "ESCALATE", "REQUIRE_ACK", "ACK_REMINDER", "GENERATE_REPORT",
                "RECOVERY")
EXECUTION_STATUSES = ("PENDING", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED")
DELIVERY_STATUSES = ("PENDING", "SENDING", "SENT", "FAILED")
VERSION_CHANGES = ("CREATE", "UPDATE", "ACTIVATE", "DEACTIVATE", "DUPLICATE")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class AlertRuleVersion(CampusScoped, Base):
    __tablename__ = "alert_rule_versions"
    __table_args__ = (
        UniqueConstraint("rule_id", "version", name="uq_alert_rule_version"),
        CheckConstraint(_in("change", VERSION_CHANGES), name="ck_alert_rule_version_change"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("alert_rules.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    change: Mapped[str] = mapped_column(String(12), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    changed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class RuleEvaluation(CampusScoped, Base):
    __tablename__ = "rule_evaluations"
    __table_args__ = (
        CheckConstraint(_in("trigger", EVALUATION_TRIGGERS), name="ck_rule_evaluation_trigger"),
        CheckConstraint(_in("status", EVALUATION_STATUSES), name="ck_rule_evaluation_status"),
        Index("ix_rule_evaluations_rule", "rule_id", "started_at"),
        Index("ix_rule_evaluations_campus", "campus_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("alert_rules.id"), nullable=False)
    trigger: Mapped[str] = mapped_column(String(12), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    records_evaluated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matches: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    alerts_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    alerts_recovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(300))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AlertActionExecution(CampusScoped, Base):
    __tablename__ = "alert_action_executions"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_alert_action_execution_key"),
        CheckConstraint(_in("action_type", ACTION_KINDS), name="ck_alert_action_execution_type"),
        CheckConstraint(_in("status", EXECUTION_STATUSES), name="ck_alert_action_execution_status"),
        Index("ix_alert_action_executions_due", "status", "scheduled_for"),
        Index("ix_alert_action_executions_alert", "alert_id", "id"),
        Index("ix_alert_action_executions_campus", "campus_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id"), nullable=False)
    rule_id: Mapped[int] = mapped_column(ForeignKey("alert_rules.id"), nullable=False)
    rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    action_index: Mapped[int] = mapped_column(Integer, nullable=False)
    action_type: Mapped[str] = mapped_column(String(20), nullable=False)
    # The action's configuration as it was when the alert was raised.
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailDelivery(CampusScoped, Base):
    __tablename__ = "email_deliveries"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_email_delivery_key"),
        CheckConstraint(_in("status", DELIVERY_STATUSES), name="ck_email_delivery_status"),
        Index("ix_email_deliveries_due", "status", "next_attempt_at"),
        Index("ix_email_deliveries_campus", "campus_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id"))
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("alert_rules.id"))
    execution_id: Mapped[int | None] = mapped_column(ForeignKey("alert_action_executions.id"))
    recipient_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    recipient_email: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    template: Mapped[str] = mapped_column(String(40), nullable=False)
    # Rendered bodies are kept so a retry sends exactly the same message.
    text_body: Mapped[str] = mapped_column(String(20000), nullable=False)
    html_body: Mapped[str | None] = mapped_column(String(100000))
    # {"report_execution_id": id} to attach a generated report.
    attachment: Mapped[dict | None] = mapped_column(JSON)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    sending_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
