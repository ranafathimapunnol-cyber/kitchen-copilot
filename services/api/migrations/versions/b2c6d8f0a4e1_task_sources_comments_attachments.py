"""system-generated tasks, task comments and task attachments (M8)

Revision ID: b2c6d8f0a4e1
Revises: a1f5c7e3b9d2

Owner request 4 Dec 2026 (Task section: Admin-assigned and system-generated
operational tasks). Additive only:

1. staff_tasks gains:
   - source       ADMIN or SYSTEM (every existing task becomes ADMIN)
   - issue_type   what a system task is about (LOW_STOCK, EXPIRING, ...)
   - issue_key    one active system task per issue (partial unique index)
   - issue_details JSON snapshot of the item, supplier, quantity, dates
   - resolution   how a finished task ended (MANUAL or SYSTEM_VERIFIED)
   - last_checked_at  when the detector last confirmed the issue
   created_by becomes nullable: system tasks have no human creator.
2. New tables task_comments and task_attachments (files in the same private
   storage as bill attachments).

No existing row, value, permission or user is changed or deleted.

Needs KC_AUTHORIZE_MIGRATION=b2c6d8f0a4e1.
"""

import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b2c6d8f0a4e1"
down_revision: Union[str, None] = "a1f5c7e3b9d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AUTHORIZATION_ENV = "KC_AUTHORIZE_MIGRATION"


def upgrade() -> None:
    if os.environ.get(AUTHORIZATION_ENV) != revision:
        raise RuntimeError(f"Migration {revision} is not authorized for this database. After explicit approval and "
                           f"a verified backup, run it with {AUTHORIZATION_ENV}={revision}.")
    op.add_column("staff_tasks", sa.Column("source", sa.String(10), nullable=False, server_default="ADMIN"))
    op.add_column("staff_tasks", sa.Column("issue_type", sa.String(30)))
    op.add_column("staff_tasks", sa.Column("issue_key", sa.String(200)))
    op.add_column("staff_tasks", sa.Column("issue_details", sa.JSON()))
    op.add_column("staff_tasks", sa.Column("resolution", sa.String(20)))
    op.add_column("staff_tasks", sa.Column("last_checked_at", sa.DateTime(timezone=True)))
    op.alter_column("staff_tasks", "created_by", existing_type=sa.Integer(), nullable=True)
    op.create_check_constraint("ck_staff_task_source", "staff_tasks", "source IN ('ADMIN', 'SYSTEM')")
    op.create_check_constraint("ck_staff_task_system_key", "staff_tasks",
                               "source = 'ADMIN' OR (issue_key IS NOT NULL AND issue_type IS NOT NULL)")
    op.create_check_constraint("ck_staff_task_creator", "staff_tasks", "source = 'SYSTEM' OR created_by IS NOT NULL")
    op.create_check_constraint("ck_staff_task_resolution", "staff_tasks",
                               "resolution IS NULL OR resolution IN ('MANUAL', 'SYSTEM_VERIFIED')")
    op.create_index("uq_staff_task_open_issue", "staff_tasks", ["campus_id", "issue_key"], unique=True,
                    postgresql_where=sa.text("source = 'SYSTEM' AND status IN ('OPEN', 'IN_PROGRESS')"),
                    sqlite_where=sa.text("source = 'SYSTEM' AND status IN ('OPEN', 'IN_PROGRESS')"))
    op.create_index("ix_staff_tasks_campus_source_status", "staff_tasks", ["campus_id", "source", "status"])

    op.create_table(
        "task_comments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campus_id", sa.Integer(), sa.ForeignKey("campuses.id"), nullable=False),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("staff_tasks.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("body", sa.String(2000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_task_comments_task", "task_comments", ["task_id", "id"])
    op.create_index("ix_task_comments_campus_id", "task_comments", ["campus_id"])

    op.create_table(
        "task_attachments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campus_id", sa.Integer(), sa.ForeignKey("campuses.id"), nullable=False),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("staff_tasks.id"), nullable=False),
        sa.Column("object_key", sa.String(255), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("checksum_sha256", sa.String(64), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("size_bytes > 0", name="ck_task_attachment_size"),
        sa.UniqueConstraint("object_key", name="uq_task_attachment_object_key"),
        sa.UniqueConstraint("task_id", "checksum_sha256", name="uq_task_attachment_file"),
    )
    op.create_index("ix_task_attachments_task", "task_attachments", ["task_id"])
    op.create_index("ix_task_attachments_campus_id", "task_attachments", ["campus_id"])


def downgrade() -> None:
    bind = op.get_bind()
    system = bind.execute(sa.text("SELECT count(*) FROM staff_tasks WHERE source = 'SYSTEM'")).scalar()
    if system:
        raise RuntimeError(f"Refusing to downgrade M8: {system} system-generated tasks exist (created_by is empty). "
                           "Restore the pre-migration backup instead.")
    op.drop_index("ix_task_attachments_campus_id", table_name="task_attachments")
    op.drop_index("ix_task_attachments_task", table_name="task_attachments")
    op.drop_table("task_attachments")
    op.drop_index("ix_task_comments_campus_id", table_name="task_comments")
    op.drop_index("ix_task_comments_task", table_name="task_comments")
    op.drop_table("task_comments")
    op.drop_index("ix_staff_tasks_campus_source_status", table_name="staff_tasks")
    op.drop_index("uq_staff_task_open_issue", table_name="staff_tasks")
    for name in ("ck_staff_task_resolution", "ck_staff_task_creator", "ck_staff_task_system_key", "ck_staff_task_source"):
        op.drop_constraint(name, "staff_tasks", type_="check")
    op.alter_column("staff_tasks", "created_by", existing_type=sa.Integer(), nullable=False)
    for column in ("last_checked_at", "resolution", "issue_details", "issue_key", "issue_type", "source"):
        op.drop_column("staff_tasks", column)
