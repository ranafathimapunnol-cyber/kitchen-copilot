"""kitchen staff, hygiene, feedback, alerts and notifications (M5)

Revision ID: d9f1b3a7c5e2
Revises: c3e8a5f1b7d9

Additive. No existing row is changed:

1. daily_menus.meal_type also accepts SNACK (the check is widened; every
   existing value stays valid).
2. New tables: kitchen_staff, hygiene_inspections, student_feedback,
   alert_rules, alerts, alert_action_runs, notifications.

Needs KC_AUTHORIZE_MIGRATION=d9f1b3a7c5e2 (the API container runs
"alembic upgrade head" at start).
"""

import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d9f1b3a7c5e2"
down_revision: Union[str, None] = "c3e8a5f1b7d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AUTHORIZATION_ENV = "KC_AUTHORIZE_MIGRATION"
NEW_TABLES = ("notifications", "alert_action_runs", "alerts", "alert_rules", "student_feedback",
              "hygiene_inspections", "kitchen_staff")


def _in(column, values):
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _campus():
    return sa.Column("campus_id", sa.Integer(), sa.ForeignKey("campuses.id"), nullable=False, index=True)


def _stamp(name="created_at"):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False)


def upgrade() -> None:
    if os.environ.get(AUTHORIZATION_ENV) != revision:
        raise RuntimeError(f"Migration {revision} is not authorized for this database. After explicit approval and "
                           f"a verified backup, run it with {AUTHORIZATION_ENV}={revision}.")

    op.drop_constraint("ck_daily_menu_meal_type", "daily_menus", type_="check")
    op.create_check_constraint("ck_daily_menu_meal_type", "daily_menus",
                               "meal_type IN ('BREAKFAST','LUNCH','SNACK','DINNER')")

    op.create_table(
        "kitchen_staff",
        sa.Column("id", sa.Integer(), primary_key=True), _campus(),
        sa.Column("full_name", sa.String(150), nullable=False),
        sa.Column("position", sa.String(100), nullable=False),
        sa.Column("phone", sa.String(30)), sa.Column("email", sa.String(255)),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        _stamp(), _stamp("updated_at"),
        sa.CheckConstraint(_in("status", ("ACTIVE", "INACTIVE")), name="ck_kitchen_staff_status"),
    )
    op.create_index("ix_kitchen_staff_campus_name", "kitchen_staff", ["campus_id", "full_name"])

    op.create_table(
        "hygiene_inspections",
        sa.Column("id", sa.Integer(), primary_key=True), _campus(),
        sa.Column("staff_id", sa.Integer(), sa.ForeignKey("kitchen_staff.id"), nullable=False, index=True),
        sa.Column("inspection_date", sa.Date(), nullable=False),
        sa.Column("result", sa.String(10), nullable=False),
        sa.Column("score", sa.SmallInteger()), sa.Column("notes", sa.String(1000)),
        sa.Column("inspected_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        _stamp(),
        sa.CheckConstraint(_in("result", ("PASS", "FAIL")), name="ck_hygiene_inspection_result"),
        sa.CheckConstraint("score IS NULL OR (score >= 0 AND score <= 100)", name="ck_hygiene_inspection_score"),
    )
    op.create_index("ix_hygiene_inspections_campus_date", "hygiene_inspections", ["campus_id", "inspection_date"])

    op.create_table(
        "student_feedback",
        sa.Column("id", sa.Integer(), primary_key=True), _campus(),
        sa.Column("feedback_date", sa.Date(), nullable=False),
        sa.Column("meal_type", sa.String(20)),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("comment", sa.String(1000)), sa.Column("student_name", sa.String(150)),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        _stamp(),
        sa.CheckConstraint("rating >= 1 AND rating <= 5", name="ck_student_feedback_rating"),
        sa.CheckConstraint("meal_type IS NULL OR meal_type IN ('BREAKFAST','LUNCH','SNACK','DINNER')",
                           name="ck_student_feedback_meal_type"),
    )
    op.create_index("ix_student_feedback_campus_date", "student_feedback", ["campus_id", "feedback_date"])

    op.create_table(
        "alert_rules",
        sa.Column("id", sa.Integer(), primary_key=True), _campus(),
        sa.Column("name", sa.String(150), nullable=False), sa.Column("description", sa.String(1000)),
        sa.Column("condition_type", sa.String(30), nullable=False),
        sa.Column("threshold", sa.Numeric(18, 3)), sa.Column("period_days", sa.Integer()),
        sa.Column("waste_measure", sa.String(10)),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("items.id")),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id")),
        sa.Column("staff_id", sa.Integer(), sa.ForeignKey("kitchen_staff.id")),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("send_email", sa.Boolean(), nullable=False),
        sa.Column("notify_managers", sa.Boolean(), nullable=False),
        sa.Column("notify_in_app", sa.Boolean(), nullable=False),
        sa.Column("recipient_user_ids", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id")),
        _stamp(), _stamp("updated_at"),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(_in("condition_type", ("HYGIENE_FAIL", "LOW_STOCK", "OUT_OF_STOCK", "NEAR_EXPIRY",
                                                  "TASK_OVERDUE", "WASTE_LIMIT")), name="ck_alert_rule_condition"),
        sa.CheckConstraint(_in("severity", ("LOW", "MEDIUM", "HIGH", "CRITICAL")), name="ck_alert_rule_severity"),
        sa.CheckConstraint("waste_measure IS NULL OR " + _in("waste_measure", ("COST", "QUANTITY")),
                           name="ck_alert_rule_waste_measure"),
        sa.CheckConstraint("threshold IS NULL OR threshold >= 0", name="ck_alert_rule_threshold"),
        sa.CheckConstraint("period_days IS NULL OR (period_days >= 1 AND period_days <= 90)",
                           name="ck_alert_rule_period"),
    )

    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer(), primary_key=True), _campus(),
        sa.Column("rule_id", sa.Integer(), sa.ForeignKey("alert_rules.id"), nullable=False),
        sa.Column("subject_key", sa.String(100), nullable=False),
        sa.Column("title", sa.String(200), nullable=False), sa.Column("message", sa.String(2000), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False), sa.Column("status", sa.String(15), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False),
        _stamp("triggered_at"),
        sa.Column("acknowledged_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("resolution_note", sa.String(1000)),
        sa.CheckConstraint(_in("status", ("OPEN", "ACKNOWLEDGED", "RESOLVED")), name="ck_alert_status"),
        sa.CheckConstraint(_in("severity", ("LOW", "MEDIUM", "HIGH", "CRITICAL")), name="ck_alert_severity"),
    )
    op.create_index("ix_alerts_campus_status", "alerts", ["campus_id", "status", "triggered_at"])
    op.create_index("ix_alerts_rule_subject", "alerts", ["rule_id", "subject_key"])
    # At most one unresolved alert per rule and subject, even under concurrent evaluation.
    op.create_index("uq_alerts_rule_subject_unresolved", "alerts", ["rule_id", "subject_key"], unique=True,
                    postgresql_where=sa.text("status <> 'RESOLVED'"), sqlite_where=sa.text("status <> 'RESOLVED'"))

    op.create_table(
        "alert_action_runs",
        sa.Column("id", sa.Integer(), primary_key=True), _campus(),
        sa.Column("alert_id", sa.Integer(), sa.ForeignKey("alerts.id"), nullable=False, index=True),
        sa.Column("action_type", sa.String(20), nullable=False), sa.Column("channel", sa.String(10), nullable=False),
        sa.Column("recipient_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("recipient_email", sa.String(255)),
        sa.Column("status", sa.String(10), nullable=False), sa.Column("error", sa.String(300)),
        sa.Column("attempts", sa.Integer(), nullable=False),
        _stamp(), sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(_in("action_type", ("EMAIL", "NOTIFY_MANAGER", "IN_APP")), name="ck_alert_action_type"),
        sa.CheckConstraint(_in("status", ("PENDING", "SENT", "FAILED", "DELIVERED")), name="ck_alert_action_status"),
    )
    op.create_index("ix_alert_action_runs_campus", "alert_action_runs", ["campus_id", "created_at"])

    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True), _campus(),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("alert_id", sa.Integer(), sa.ForeignKey("alerts.id")),
        sa.Column("title", sa.String(200), nullable=False), sa.Column("body", sa.String(2000), nullable=False),
        sa.Column("link", sa.String(200)),
        _stamp(), sa.Column("read_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_notifications_user_unread", "notifications", ["user_id", "read_at"])


def downgrade() -> None:
    bind = op.get_bind()
    found = {t: bind.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar() for t in NEW_TABLES}
    found["snack menus"] = bind.execute(sa.text("SELECT count(*) FROM daily_menus WHERE meal_type = 'SNACK'")).scalar()
    found["snack consumption"] = bind.execute(
        sa.text("SELECT count(*) FROM kitchen_issues WHERE consumption_type = 'SNACK'")).scalar()
    blocking = {k: n for k, n in found.items() if n}
    if blocking:
        raise RuntimeError(f"Refusing to downgrade M5 while its data exists: {blocking}")
    for table in NEW_TABLES:
        op.drop_table(table)
    op.drop_constraint("ck_daily_menu_meal_type", "daily_menus", type_="check")
    op.create_check_constraint("ck_daily_menu_meal_type", "daily_menus", "meal_type IN ('BREAKFAST','LUNCH','DINNER')")
