"""Kitchen operations (migration d9f1b3a7c5e2, M5): the kitchen staff roster,
hygiene inspections, alert rules, triggered alerts, the
history of alert actions and in-app notifications. (Student feedback was
removed by migration a1f5c7e3b9d2, M7.)

The staff roster lists the people who work in the kitchen (cooks, helpers,
cleaners). It is separate from user accounts: adding or removing someone
here never changes a login, a role or a permission grant. A roster entry is
"deleted" by hiding it (is_deleted), so inspections and alerts that name the
person keep their history.
"""

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, SmallInteger, String, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.master_data import CampusScoped

STAFF_STATUSES = ("ACTIVE", "INACTIVE")
INSPECTION_RESULTS = ("PASS", "FAIL")
# INFO, DISMISSED, CUSTOM and the automation columns: migration
# d4a7e1c9b2f5 (M10, automation engine, Dec 2026).
SEVERITIES = ("INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL")
# OPEN is shown as "New".
ALERT_STATUSES = ("OPEN", "ACKNOWLEDGED", "RESOLVED", "DISMISSED")
# CUSTOM: an automation rule (data source + conditions + actions).
CONDITIONS = ("HYGIENE_FAIL", "LOW_STOCK", "OUT_OF_STOCK", "NEAR_EXPIRY", "TASK_OVERDUE", "WASTE_LIMIT", "CUSTOM")
DATA_SOURCES = ("INVENTORY", "STOCK_MOVEMENTS", "WASTE", "CONSUMPTION", "HEADCOUNT", "INSPECTIONS", "TASKS",
                "PURCHASE_ORDERS", "DELIVERIES", "SUPPLIER_BILLS", "OTHER")  # OTHER: migration e5f7a9c1b3d6 (M11)
WASTE_MEASURES = ("COST", "QUANTITY")
ACTION_TYPES = ("EMAIL", "NOTIFY_MANAGER", "IN_APP")
RUN_STATUSES = ("PENDING", "SENT", "FAILED", "DELIVERED")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


class KitchenStaff(CampusScoped, Base):
    __tablename__ = "kitchen_staff"
    __table_args__ = (
        CheckConstraint(_in("status", STAFF_STATUSES), name="ck_kitchen_staff_status"),
        Index("ix_kitchen_staff_campus_name", "campus_id", "full_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    position: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="ACTIVE")
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class HygieneInspection(CampusScoped, Base):
    __tablename__ = "hygiene_inspections"
    __table_args__ = (
        CheckConstraint(_in("result", INSPECTION_RESULTS), name="ck_hygiene_inspection_result"),
        CheckConstraint("score IS NULL OR (score >= 0 AND score <= 100)", name="ck_hygiene_inspection_score"),
        Index("ix_hygiene_inspections_campus_date", "campus_id", "inspection_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("kitchen_staff.id"), nullable=False, index=True)
    inspection_date: Mapped[date] = mapped_column(Date, nullable=False)
    result: Mapped[str] = mapped_column(String(10), nullable=False)
    score: Mapped[int | None] = mapped_column(SmallInteger)
    notes: Mapped[str | None] = mapped_column(String(1000))
    inspected_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class AlertRule(CampusScoped, Base):
    """A condition on real campus data, its threshold and scope, and what to
    do when it holds. Actions: email the chosen recipients, notify the
    campus Kitchen Managers (in-app and email), in-app notification to the
    chosen recipients."""

    __tablename__ = "alert_rules"
    __table_args__ = (
        CheckConstraint(_in("condition_type", CONDITIONS), name="ck_alert_rule_condition"),
        CheckConstraint(_in("severity", SEVERITIES), name="ck_alert_rule_severity"),
        CheckConstraint("waste_measure IS NULL OR " + _in("waste_measure", WASTE_MEASURES),
                        name="ck_alert_rule_waste_measure"),
        CheckConstraint("threshold IS NULL OR threshold >= 0", name="ck_alert_rule_threshold"),
        CheckConstraint("period_days IS NULL OR (period_days >= 1 AND period_days <= 90)",
                        name="ck_alert_rule_period"),
        CheckConstraint("data_source IS NULL OR " + _in("data_source", DATA_SOURCES), name="ck_alert_rule_source"),
        CheckConstraint("(condition_type = 'CUSTOM') = (data_source IS NOT NULL)", name="ck_alert_rule_custom"),
        CheckConstraint("window_days IS NULL OR (window_days >= 1 AND window_days <= 90)",
                        name="ck_alert_rule_window"),
        CheckConstraint("schedule_minutes IS NULL OR (schedule_minutes >= 5 AND schedule_minutes <= 10080)",
                        name="ck_alert_rule_schedule"),
        CheckConstraint("cooldown_minutes IS NULL OR (cooldown_minutes >= 0 AND cooldown_minutes <= 43200)",
                        name="ck_alert_rule_cooldown"),
        Index("ix_alert_rules_due", "is_enabled", "next_evaluation_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    condition_type: Mapped[str] = mapped_column(String(30), nullable=False)
    threshold: Mapped[Decimal | None] = mapped_column(Numeric(18, 3))
    period_days: Mapped[int | None] = mapped_column(Integer)
    waste_measure: Mapped[str | None] = mapped_column(String(10))
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"))
    staff_id: Mapped[int | None] = mapped_column(ForeignKey("kitchen_staff.id"))
    severity: Mapped[str] = mapped_column(String(10), nullable=False, default="MEDIUM")
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    send_email: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notify_managers: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_in_app: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    recipient_user_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Automation rules (M10). NULL on the six classic condition rules.
    data_source: Mapped[str | None] = mapped_column(String(30))
    # {"logic": "AND"|"OR", "groups": [{"logic": ..., "conditions": [{metric, operator, value}]}]}
    conditions: Mapped[dict | None] = mapped_column(JSON)
    window_days: Mapped[int | None] = mapped_column(Integer)
    schedule_minutes: Mapped[int | None] = mapped_column(Integer)
    cooldown_minutes: Mapped[int | None] = mapped_column(Integer)
    # [{"type": "EMAIL"|"IN_APP"|"CREATE_TASK"|"ESCALATE"|"REQUIRE_ACK"|"GENERATE_REPORT", ...}]
    actions: Mapped[list | None] = mapped_column(JSON)
    notify_recovery: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    next_evaluation_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(10))       # SUCCESS / FAILED
    last_error: Mapped[str | None] = mapped_column(String(300))


class Alert(CampusScoped, Base):
    """One triggered alert. `subject_key` names what it is about (an item,
    an inspection, a task, a day of waste); a rule never has two unresolved
    alerts for the same subject."""

    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(_in("status", ALERT_STATUSES), name="ck_alert_status"),
        CheckConstraint(_in("severity", SEVERITIES), name="ck_alert_severity"),
        Index("ix_alerts_campus_status", "campus_id", "status", "triggered_at"),
        Index("ix_alerts_rule_subject", "rule_id", "subject_key"),
        # M10: a dismissed alert no longer blocks its subject (the engine
        # waits until the dismissed subject has recovered).
        Index("uq_alerts_rule_subject_unresolved", "rule_id", "subject_key", unique=True,
              postgresql_where=text("status NOT IN ('RESOLVED', 'DISMISSED')"),
              sqlite_where=text("status NOT IN ('RESOLVED', 'DISMISSED')")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("alert_rules.id"), nullable=False)
    subject_key: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(String(2000), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(15), nullable=False, default="OPEN")
    context: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_note: Mapped[str | None] = mapped_column(String(1000))
    # M10: dismissal, automatic recovery, escalation and acknowledgement.
    dismissed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    escalation_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    requires_ack: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    task_id: Mapped[int | None] = mapped_column(ForeignKey("staff_tasks.id"))


class AlertActionRun(CampusScoped, Base):
    """One action carried out for an alert, to one recipient. An email is
    SENT only when the mail server accepted it; FAILED keeps a safe error.
    An in-app notification is DELIVERED once stored."""

    __tablename__ = "alert_action_runs"
    __table_args__ = (
        CheckConstraint(_in("action_type", ACTION_TYPES), name="ck_alert_action_type"),
        CheckConstraint(_in("status", RUN_STATUSES), name="ck_alert_action_status"),
        Index("ix_alert_action_runs_campus", "campus_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id"), nullable=False, index=True)
    action_type: Mapped[str] = mapped_column(String(20), nullable=False)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)  # EMAIL or IN_APP
    recipient_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    recipient_email: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="PENDING")
    error: Mapped[str | None] = mapped_column(String(300))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(CampusScoped, Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_unread", "user_id", "read_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(String(2000), nullable=False)
    link: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # M10: "Require acknowledgement": the recipient confirms receipt.
    requires_ack: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
