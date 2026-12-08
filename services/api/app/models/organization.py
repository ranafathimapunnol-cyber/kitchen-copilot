"""Organisations (Stage 11). An organisation groups campuses. SUPER_ADMIN
accounts manage the organisation and its campuses and never take part in
campus operations."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, FetchedValue, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Organization(Base):
    __tablename__ = "organizations"
    # The media columns below are marked FetchedValue with eager_defaults
    # off, so an INSERT never names or returns them: creating an organisation
    # works on a database where migration b8e2d4f6a1c3 is not applied yet.
    __mapper_args__ = {"eager_defaults": False}

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    # Organisation logo and cover photo (migration b8e2d4f6a1c3): storage keys
    # of the current re-encoded files. Deferred, so nothing reads them until
    # the migration is applied (app/services/campus_media.org_media_ready).
    logo_key: Mapped[str | None] = mapped_column(String(200), nullable=True, deferred=True, server_default=FetchedValue())
    photo_key: Mapped[str | None] = mapped_column(String(200), nullable=True, deferred=True, server_default=FetchedValue())
    media_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, deferred=True,
                                                              server_default=FetchedValue())


Index("uq_organizations_name_ci", func.lower(Organization.name), unique=True)
Index("uq_organizations_code_ci", func.lower(Organization.code), unique=True)
