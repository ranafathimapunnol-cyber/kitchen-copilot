"""Dated menus (simplified Menu page, migration c3e8a5f1b7d9): what is
served at a meal on a day, as the kitchen writes it. Independent of the
named menus used by meal planning, which are unchanged.

Since migration a1f5c7e3b9d2 (M7): one menu per campus, date and meal
session, and the simple daily meal log (DailyMealRecord)."""

from datetime import date, datetime, timezone

from sqlalchemy import JSON, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.master_data import CampusScoped

MEAL_TYPES = ("BREAKFAST", "LUNCH", "SNACK", "DINNER")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DailyMenu(CampusScoped, Base):
    __tablename__ = "daily_menus"
    __table_args__ = (
        # SNACK since migration d9f1b3a7c5e2 (M5).
        CheckConstraint("meal_type IN ('BREAKFAST','LUNCH','SNACK','DINNER')", name="ck_daily_menu_meal_type"),
        Index("ix_daily_menus_campus_date", "campus_id", "menu_date"),
        # M7: one menu per campus, date and meal session.
        Index("uq_daily_menus_campus_date_meal", "campus_id", "menu_date", "meal_type", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    meal_type: Mapped[str] = mapped_column(String(20), nullable=False)
    menu_date: Mapped[date] = mapped_column(Date, nullable=False)
    items: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class DailyMealRecord(CampusScoped, Base):
    """What was served at a meal and to how many people (M7): date, session,
    menu item and headcount. One row per campus, date, session and item."""
    __tablename__ = "daily_meal_records"
    __table_args__ = (
        CheckConstraint("meal_type IN ('BREAKFAST','LUNCH','SNACK','DINNER')", name="ck_daily_meal_record_meal_type"),
        CheckConstraint("headcount >= 0 AND headcount <= 100000", name="ck_daily_meal_record_headcount"),
        Index("ix_daily_meal_records_campus_date", "campus_id", "meal_date"),
        Index("uq_daily_meal_record_item", "campus_id", "meal_date", "meal_type", text("lower(menu_item)"), unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    meal_date: Mapped[date] = mapped_column(Date, nullable=False)
    meal_type: Mapped[str] = mapped_column(String(20), nullable=False)
    menu_item: Mapped[str] = mapped_column(String(150), nullable=False)
    headcount: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
