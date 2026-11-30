"""Dated menus (simplified Menu page, migration c3e8a5f1b7d9): what is
served at a meal on a day, as the kitchen writes it. Independent of the
named menus used by meal planning, which are unchanged."""

from datetime import date, datetime, timezone

from sqlalchemy import JSON, CheckConstraint, Date, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.master_data import CampusScoped

MEAL_TYPES = ("BREAKFAST", "LUNCH", "DINNER")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DailyMenu(CampusScoped, Base):
    __tablename__ = "daily_menus"
    __table_args__ = (
        CheckConstraint("meal_type IN ('BREAKFAST','LUNCH','DINNER')", name="ck_daily_menu_meal_type"),
        Index("ix_daily_menus_campus_date", "campus_id", "menu_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    meal_type: Mapped[str] = mapped_column(String(20), nullable=False)
    menu_date: Mapped[date] = mapped_column(Date, nullable=False)
    items: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
