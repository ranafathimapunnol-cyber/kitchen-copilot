"""alert, rule and automation engine (M10)

Revision ID: d4a7e1c9b2f5
Revises: c8d4f2a6e1b3

Owner request 5 Dec 2026 ("Complete Alert, Rule & Automation Engine").
Applied only after the owner has approved this schema change and a verified
backup exists.

Changed (widened; every existing value stays valid):
1. alert_rules.condition_type also allows CUSTOM (an automation rule);
   alert_rules.severity and alerts.severity also allow INFO;
   alerts.status also allows DISMISSED.
2. uq_alerts_rule_subject_unresolved is rebuilt to cover OPEN and
   ACKNOWLEDGED only (was: everything except RESOLVED). Today no row is
   DISMISSED, so the set of rows it covers is the same.

Added (nullable columns or columns with a server default; no existing row
changes value):
3. alert_rules: data_source, conditions, window_days, schedule_minutes,
   cooldown_minutes, actions, notify_recovery (false), version (1),
   next_evaluation_at, last_status, last_error; checks for each; index
   ix_alert_rules_due.
4. alerts: dismissed_by, dismissed_at, recovered_at, escalation_level (0),
   requires_ack (false), task_id.
5. notifications: requires_ack (false), acknowledged_at.
6. New tables: alert_rule_versions, rule_evaluations,
   alert_action_executions, email_deliveries.

No row is deleted, no permission or user is changed.

Needs KC_AUTHORIZE_MIGRATION=d4a7e1c9b2f5.
"""

import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4a7e1c9b2f5"
down_revision: Union[str, None] = "c8d4f2a6e1b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AUTHORIZATION_ENV = "KC_AUTHORIZE_MIGRATION"

OLD_CONDITIONS = ("HYGIENE_FAIL", "LOW_STOCK", "OUT_OF_STOCK", "NEAR_EXPIRY", "TASK_OVERDUE", "WASTE_LIMIT")
OLD_SEVERITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
OLD_STATUSES = ("OPEN", "ACKNOWLEDGED", "RESOLVED")
SOURCES = ("INVENTORY", "STOCK_MOVEMENTS", "WASTE", "CONSUMPTION", "HEADCOUNT", "INSPECTIONS", "TASKS",
           "PURCHASE_ORDERS", "DELIVERIES", "SUPPLIER_BILLS")


def _in(column: str, values) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _now():
    return sa.text("now()")


def upgrade() -> None:
    if os.environ.get(AUTHORIZATION_ENV) != revision:
        raise RuntimeError(f"Migration {revision} is not authorized for this database. After explicit approval and "
                           f"a verified backup, run it with {AUTHORIZATION_ENV}={revision}.")

    # 1. Widened checks.
    op.drop_constraint("ck_alert_rule_condition", "alert_rules", type_="check")
    op.create_check_constraint("ck_alert_rule_condition", "alert_rules",
                               _in("condition_type", OLD_CONDITIONS + ("CUSTOM",)))
    op.drop_constraint("ck_alert_rule_severity", "alert_rules", type_="check")
    op.create_check_constraint("ck_alert_rule_severity", "alert_rules", _in("severity", ("INFO",) + OLD_SEVERITIES))
    op.drop_constraint("ck_alert_severity", "alerts", type_="check")
    op.create_check_constraint("ck_alert_severity", "alerts", _in("severity", ("INFO",) + OLD_SEVERITIES))
    op.drop_constraint("ck_alert_status", "alerts", type_="check")
    op.create_check_constraint("ck_alert_status", "alerts", _in("status", OLD_STATUSES + ("DISMISSED",)))

    # 2. The unresolved-alert index.
    op.drop_index("uq_alerts_rule_subject_unresolved", table_name="alerts")
    op.create_index("uq_alerts_rule_subject_unresolved", "alerts", ["rule_id", "subject_key"], unique=True,
                    postgresql_where=sa.text("status NOT IN ('RESOLVED', 'DISMISSED')"))

    # 3. Automation rules.
    op.add_column("alert_rules", sa.Column("data_source", sa.String(30)))
    op.add_column("alert_rules", sa.Column("conditions", sa.JSON()))
    op.add_column("alert_rules", sa.Column("window_days", sa.Integer()))
    op.add_column("alert_rules", sa.Column("schedule_minutes", sa.Integer()))
    op.add_column("alert_rules", sa.Column("cooldown_minutes", sa.Integer()))
    op.add_column("alert_rules", sa.Column("actions", sa.JSON()))
    op.add_column("alert_rules", sa.Column("notify_recovery", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("alert_rules", sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")))
    op.add_column("alert_rules", sa.Column("next_evaluation_at", sa.DateTime(timezone=True)))
    op.add_column("alert_rules", sa.Column("last_status", sa.String(10)))
    op.add_column("alert_rules", sa.Column("last_error", sa.String(300)))
    op.create_check_constraint("ck_alert_rule_source", "alert_rules",
                               "data_source IS NULL OR " + _in("data_source", SOURCES))
    op.create_check_constraint("ck_alert_rule_custom", "alert_rules",
                               "(condition_type = 'CUSTOM') = (data_source IS NOT NULL)")
    op.create_check_constraint("ck_alert_rule_window", "alert_rules",
                               "window_days IS NULL OR (window_days >= 1 AND window_days <= 90)")
    op.create_check_constraint("ck_alert_rule_schedule", "alert_rules",
                               "schedule_minutes IS NULL OR (schedule_minutes >= 5 AND schedule_minutes <= 10080)")
    op.create_check_constraint("ck_alert_rule_cooldown", "alert_rules",
                               "cooldown_minutes IS NULL OR (cooldown_minutes >= 0 AND cooldown_minutes <= 43200)")
    op.create_index("ix_alert_rules_due", "alert_rules", ["is_enabled", "next_evaluation_at"])

    # 4. Alerts.
    op.add_column("alerts", sa.Column("dismissed_by", sa.Integer(), sa.ForeignKey("users.id")))
    op.add_column("alerts", sa.Column("dismissed_at", sa.DateTime(timezone=True)))
    op.add_column("alerts", sa.Column("recovered_at", sa.DateTime(timezone=True)))
    op.add_column("alerts", sa.Column("escalation_level", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.add_column("alerts", sa.Column("requires_ack", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("alerts", sa.Column("task_id", sa.Integer(), sa.ForeignKey("staff_tasks.id")))

    # 5. Notifications.
    op.add_column("notifications", sa.Column("requires_ack", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("notifications", sa.Column("acknowledged_at", sa.DateTime(timezone=True)))

    # 6. New tables.
    op.create_table(
        "alert_rule_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campus_id", sa.Integer(), sa.ForeignKey("campuses.id"), nullable=False, index=True),
        sa.Column("rule_id", sa.Integer(), sa.ForeignKey("alert_rules.id"), nullable=False, index=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("change", sa.String(12), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("changed_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False, server_default=_now()),
        sa.UniqueConstraint("rule_id", "version", name="uq_alert_rule_version"),
        sa.CheckConstraint(_in("change", ("CREATE", "UPDATE", "ACTIVATE", "DEACTIVATE", "DUPLICATE")),
                           name="ck_alert_rule_version_change"),
    )
    op.create_table(
        "rule_evaluations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campus_id", sa.Integer(), sa.ForeignKey("campuses.id"), nullable=False, index=True),
        sa.Column("rule_id", sa.Integer(), sa.ForeignKey("alert_rules.id"), nullable=False),
        sa.Column("trigger", sa.String(12), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("records_evaluated", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("matches", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("alerts_created", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("alerts_recovered", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error", sa.String(300)),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=_now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(_in("trigger", ("SCHEDULE", "EVENT", "MANUAL", "ACTIVATION")),
                           name="ck_rule_evaluation_trigger"),
        sa.CheckConstraint(_in("status", ("SUCCESS", "FAILED", "SKIPPED")), name="ck_rule_evaluation_status"),
    )
    op.create_index("ix_rule_evaluations_rule", "rule_evaluations", ["rule_id", "started_at"])
    op.create_index("ix_rule_evaluations_campus", "rule_evaluations", ["campus_id", "started_at"])
    op.create_table(
        "alert_action_executions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campus_id", sa.Integer(), sa.ForeignKey("campuses.id"), nullable=False, index=True),
        sa.Column("alert_id", sa.Integer(), sa.ForeignKey("alerts.id"), nullable=False),
        sa.Column("rule_id", sa.Integer(), sa.ForeignKey("alert_rules.id"), nullable=False),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column("action_index", sa.Integer(), nullable=False),
        sa.Column("action_type", sa.String(20), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default=sa.text("3")),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False, server_default=_now()),
        sa.Column("result", sa.JSON()),
        sa.Column("error", sa.String(300)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_now()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("idempotency_key", name="uq_alert_action_execution_key"),
        sa.CheckConstraint(_in("action_type", ("EMAIL", "IN_APP", "CREATE_TASK", "ESCALATE", "REQUIRE_ACK",
                                               "ACK_REMINDER", "GENERATE_REPORT", "RECOVERY")),
                           name="ck_alert_action_execution_type"),
        sa.CheckConstraint(_in("status", ("PENDING", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED")),
                           name="ck_alert_action_execution_status"),
    )
    op.create_index("ix_alert_action_executions_due", "alert_action_executions", ["status", "scheduled_for"])
    op.create_index("ix_alert_action_executions_alert", "alert_action_executions", ["alert_id", "id"])
    op.create_index("ix_alert_action_executions_campus", "alert_action_executions", ["campus_id", "created_at"])
    op.create_table(
        "email_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campus_id", sa.Integer(), sa.ForeignKey("campuses.id"), nullable=False, index=True),
        sa.Column("alert_id", sa.Integer(), sa.ForeignKey("alerts.id")),
        sa.Column("rule_id", sa.Integer(), sa.ForeignKey("alert_rules.id")),
        sa.Column("execution_id", sa.Integer(), sa.ForeignKey("alert_action_executions.id")),
        sa.Column("recipient_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("recipient_email", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("template", sa.String(40), nullable=False),
        sa.Column("text_body", sa.String(20000), nullable=False),
        sa.Column("html_body", sa.String(100000)),
        sa.Column("attachment", sa.JSON()),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default=sa.text("5")),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(300)),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_now()),
        sa.Column("sending_started_at", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("idempotency_key", name="uq_email_delivery_key"),
        sa.CheckConstraint(_in("status", ("PENDING", "SENDING", "SENT", "FAILED")), name="ck_email_delivery_status"),
    )
    op.create_index("ix_email_deliveries_due", "email_deliveries", ["status", "next_attempt_at"])
    op.create_index("ix_email_deliveries_campus", "email_deliveries", ["campus_id", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    used = bind.execute(sa.text(
        "SELECT (SELECT count(*) FROM alert_rules WHERE condition_type = 'CUSTOM' OR severity = 'INFO') "
        "+ (SELECT count(*) FROM alerts WHERE status = 'DISMISSED' OR severity = 'INFO' OR task_id IS NOT NULL) "
        "+ (SELECT count(*) FROM rule_evaluations) + (SELECT count(*) FROM alert_action_executions) "
        "+ (SELECT count(*) FROM email_deliveries) + (SELECT count(*) FROM alert_rule_versions) "
        "+ (SELECT count(*) FROM notifications WHERE requires_ack)"
    )).scalar()
    if used:
        raise RuntimeError(f"Refusing to downgrade M10: {used} rows use the automation engine. "
                           "Restore the pre-migration backup instead.")
    for table in ("email_deliveries", "alert_action_executions", "rule_evaluations", "alert_rule_versions"):
        op.drop_table(table)
    op.drop_column("notifications", "acknowledged_at")
    op.drop_column("notifications", "requires_ack")
    for column in ("task_id", "requires_ack", "escalation_level", "recovered_at", "dismissed_at", "dismissed_by"):
        op.drop_column("alerts", column)
    op.drop_index("ix_alert_rules_due", table_name="alert_rules")
    for name in ("ck_alert_rule_cooldown", "ck_alert_rule_schedule", "ck_alert_rule_window", "ck_alert_rule_custom",
                 "ck_alert_rule_source"):
        op.drop_constraint(name, "alert_rules", type_="check")
    for column in ("last_error", "last_status", "next_evaluation_at", "version", "notify_recovery", "actions",
                   "cooldown_minutes", "schedule_minutes", "window_days", "conditions", "data_source"):
        op.drop_column("alert_rules", column)
    op.drop_index("uq_alerts_rule_subject_unresolved", table_name="alerts")
    op.create_index("uq_alerts_rule_subject_unresolved", "alerts", ["rule_id", "subject_key"], unique=True,
                    postgresql_where=sa.text("status <> 'RESOLVED'"))
    op.drop_constraint("ck_alert_status", "alerts", type_="check")
    op.create_check_constraint("ck_alert_status", "alerts", _in("status", OLD_STATUSES))
    op.drop_constraint("ck_alert_severity", "alerts", type_="check")
    op.create_check_constraint("ck_alert_severity", "alerts", _in("severity", OLD_SEVERITIES))
    op.drop_constraint("ck_alert_rule_severity", "alert_rules", type_="check")
    op.create_check_constraint("ck_alert_rule_severity", "alert_rules", _in("severity", OLD_SEVERITIES))
    op.drop_constraint("ck_alert_rule_condition", "alert_rules", type_="check")
    op.create_check_constraint("ck_alert_rule_condition", "alert_rules", _in("condition_type", OLD_CONDITIONS))
