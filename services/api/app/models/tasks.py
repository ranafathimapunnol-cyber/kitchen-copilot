"""Staff tasks (migration a7d3e9b1c4f2). A campus ADMIN creates, assigns,
edits and cancels tasks for the campus's STAFF; the assignee updates the
status of their own task (task.update); task.read lets STAFF see their own
tasks. Every change is in the campus audit log."""

from datetime import date, datetime, timezone

from sqlalchemy import JSON, BigInteger, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

CATEGORIES = ("PURCHASE", "INVENTORY", "STOCK_COUNT", "GOODS_RECEIPT", "MEAL_PREPARATION", "CLEANING", "WASTE",
              "GENERAL")
PRIORITIES = ("LOW", "NORMAL", "HIGH")
STATUSES = ("OPEN", "IN_PROGRESS", "DONE", "CANCELLED")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class StaffTask(Base):
    __tablename__ = "staff_tasks"
    __table_args__ = (
        CheckConstraint("category IN ('" + "','".join(CATEGORIES) + "')", name="ck_staff_task_category"),
        CheckConstraint("priority IN ('" + "','".join(PRIORITIES) + "')", name="ck_staff_task_priority"),
        CheckConstraint("status IN ('" + "','".join(STATUSES) + "')", name="ck_staff_task_status"),
        # M8 (b2c6d8f0a4e1): Admin-assigned or system-generated tasks.
        CheckConstraint("source IN ('ADMIN', 'SYSTEM')", name="ck_staff_task_source"),
        CheckConstraint("source = 'ADMIN' OR (issue_key IS NOT NULL AND issue_type IS NOT NULL)",
                        name="ck_staff_task_system_key"),
        CheckConstraint("source = 'SYSTEM' OR created_by IS NOT NULL", name="ck_staff_task_creator"),
        CheckConstraint("resolution IS NULL OR resolution IN ('MANUAL', 'SYSTEM_VERIFIED')",
                        name="ck_staff_task_resolution"),
        Index("uq_staff_task_open_issue", "campus_id", "issue_key", unique=True,
              postgresql_where=text("source = 'SYSTEM' AND status IN ('OPEN', 'IN_PROGRESS')"),
              sqlite_where=text("source = 'SYSTEM' AND status IN ('OPEN', 'IN_PROGRESS')")),
        Index("ix_staff_tasks_campus_source_status", "campus_id", "source", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    campus_id: Mapped[int] = mapped_column(ForeignKey("campuses.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="NORMAL")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="OPEN")
    assigned_to: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    staff_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # Empty for system-generated tasks (M8).
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # M7 (a1f5c7e3b9d2): when the assignee acknowledged the task.
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # M8: where the task came from and, for system tasks, the issue it tracks.
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="ADMIN", server_default="ADMIN")
    issue_type: Mapped[str | None] = mapped_column(String(30))
    issue_key: Mapped[str | None] = mapped_column(String(200))
    issue_details: Mapped[dict | None] = mapped_column(JSON)
    resolution: Mapped[str | None] = mapped_column(String(20))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class TaskComment(Base):
    """A comment on a task (M8). Comments are permanent."""
    __tablename__ = "task_comments"
    __table_args__ = (Index("ix_task_comments_task", "task_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    campus_id: Mapped[int] = mapped_column(ForeignKey("campuses.id"), nullable=False, index=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("staff_tasks.id"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    body: Mapped[str] = mapped_column(String(2000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class TaskAttachment(Base):
    """A file attached to a task (M8), kept in private attachment storage."""
    __tablename__ = "task_attachments"
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="ck_task_attachment_size"),
        UniqueConstraint("object_key", name="uq_task_attachment_object_key"),
        UniqueConstraint("task_id", "checksum_sha256", name="uq_task_attachment_file"),
        Index("ix_task_attachments_task", "task_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    campus_id: Mapped[int] = mapped_column(ForeignKey("campuses.id"), nullable=False, index=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("staff_tasks.id"), nullable=False)
    object_key: Mapped[str] = mapped_column(String(255), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
