"""daily meal records, task acknowledgement, one menu per day and session, feedback removed (M7)

Revision ID: a1f5c7e3b9d2
Revises: f6b2d8e4a1c9

Owner request 3 Dec 2026:
1. New table daily_meal_records: the simple daily meal log (date, session,
   menu item, headcount). One row per campus, date, session and menu item.
2. staff_tasks.acknowledged_at: when the assignee acknowledged the task.
   Tasks already started, done or cancelled count as acknowledged (their
   updated_at); OPEN tasks stay unacknowledged.
3. daily_menus: one menu per campus, date and meal session (unique index).
   Refused, before any change, if the database already holds duplicates.
4. The student feedback feature is removed: the student_feedback table and
   every row in it are dropped. Audit-log entries that recorded feedback
   (entity STUDENT_FEEDBACK) stay: the audit log is append-only history.
   A downgrade recreates the empty table only; restore feedback rows from
   the pre-migration backup if they are ever needed.

No permission, module, assignment or user is changed.

Needs KC_AUTHORIZE_MIGRATION=a1f5c7e3b9d2.
"""

import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1f5c7e3b9d2"
down_revision: Union[str, None] = "f6b2d8e4a1c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AUTHORIZATION_ENV = "KC_AUTHORIZE_MIGRATION"
MEAL_TYPES = "meal_type IN ('BREAKFAST','LUNCH','SNACK','DINNER')"


def upgrade() -> None:
    if os.environ.get(AUTHORIZATION_ENV) != revision:
        raise RuntimeError(f"Migration {revision} is not authorized for this database. After explicit approval and "
                           f"a verified backup, run it with {AUTHORIZATION_ENV}={revision}.")
    bind = op.get_bind()
    duplicates = bind.execute(sa.text(
        "SELECT count(*) FROM (SELECT 1 FROM daily_menus GROUP BY campus_id, menu_date, meal_type "
        "HAVING count(*) > 1) d")).scalar()
    if duplicates:
        raise RuntimeError(f"Refusing M7: {duplicates} date and session pairs have more than one menu. "
                           "Merge them on the Menu page first.")

    op.create_table(
        "daily_meal_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campus_id", sa.Integer(), sa.ForeignKey("campuses.id"), nullable=False),
        sa.Column("meal_date", sa.Date(), nullable=False),
        sa.Column("meal_type", sa.String(20), nullable=False),
        sa.Column("menu_item", sa.String(150), nullable=False),
        sa.Column("headcount", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(MEAL_TYPES, name="ck_daily_meal_record_meal_type"),
        sa.CheckConstraint("headcount >= 0 AND headcount <= 100000", name="ck_daily_meal_record_headcount"),
    )
    op.create_index("ix_daily_meal_records_campus_id", "daily_meal_records", ["campus_id"])
    op.create_index("ix_daily_meal_records_campus_date", "daily_meal_records", ["campus_id", "meal_date"])
    op.create_index("uq_daily_meal_record_item", "daily_meal_records",
                    ["campus_id", "meal_date", "meal_type", sa.text("lower(menu_item)")], unique=True)

    op.add_column("staff_tasks", sa.Column("acknowledged_at", sa.DateTime(timezone=True)))
    bind.execute(sa.text("UPDATE staff_tasks SET acknowledged_at = updated_at WHERE status <> 'OPEN'"))

    op.create_index("uq_daily_menus_campus_date_meal", "daily_menus", ["campus_id", "menu_date", "meal_type"],
                    unique=True)

    op.drop_index("ix_student_feedback_campus_date", table_name="student_feedback")
    op.drop_table("student_feedback")


def downgrade() -> None:
    op.create_table(
        "student_feedback",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campus_id", sa.Integer(), sa.ForeignKey("campuses.id"), nullable=False, index=True),
        sa.Column("feedback_date", sa.Date(), nullable=False),
        sa.Column("meal_type", sa.String(20)),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("comment", sa.String(1000)), sa.Column("student_name", sa.String(150)),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rating >= 1 AND rating <= 5", name="ck_student_feedback_rating"),
        sa.CheckConstraint("meal_type IS NULL OR meal_type IN ('BREAKFAST','LUNCH','SNACK','DINNER')",
                           name="ck_student_feedback_meal_type"),
    )
    op.create_index("ix_student_feedback_campus_date", "student_feedback", ["campus_id", "feedback_date"])
    op.drop_index("uq_daily_menus_campus_date_meal", table_name="daily_menus")
    op.drop_column("staff_tasks", "acknowledged_at")
    op.drop_index("uq_daily_meal_record_item", table_name="daily_meal_records")
    op.drop_index("ix_daily_meal_records_campus_date", table_name="daily_meal_records")
    op.drop_index("ix_daily_meal_records_campus_id", table_name="daily_meal_records")
    op.drop_table("daily_meal_records")
