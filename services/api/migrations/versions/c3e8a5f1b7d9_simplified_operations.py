"""simplified inventory, purchasing, menus and consumption (M4)

Revision ID: c3e8a5f1b7d9
Revises: a7d3e9b1c4f2

Additive. No existing row is changed:

1. items.emoji, items.photo_key (nullable).
2. suppliers.contact_person, city, state (nullable).
3. purchase_items.expiry_date (nullable).
4. kitchen_issues: meal_session_id and menu_id become nullable (existing
   rows all keep theirs); consumption_type and reference added (nullable).
5. Table daily_menus (dated menus of the simplified Menu page).

Needs KC_AUTHORIZE_MIGRATION=c3e8a5f1b7d9 (the API container runs
"alembic upgrade head" at start).
"""

import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3e8a5f1b7d9"
down_revision: Union[str, None] = "a7d3e9b1c4f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AUTHORIZATION_ENV = "KC_AUTHORIZE_MIGRATION"


def upgrade() -> None:
    if os.environ.get(AUTHORIZATION_ENV) != revision:
        raise RuntimeError(f"Migration {revision} is not authorized for this database. After explicit approval and "
                           f"a verified backup, run it with {AUTHORIZATION_ENV}={revision}.")
    op.add_column("items", sa.Column("emoji", sa.String(16), nullable=True))
    op.add_column("items", sa.Column("photo_key", sa.String(200), nullable=True))
    for name, length in (("contact_person", 150), ("city", 100), ("state", 100)):
        op.add_column("suppliers", sa.Column(name, sa.String(length), nullable=True))
    op.add_column("purchase_items", sa.Column("expiry_date", sa.Date(), nullable=True))
    op.alter_column("kitchen_issues", "meal_session_id", existing_type=sa.Integer(), nullable=True)
    op.alter_column("kitchen_issues", "menu_id", existing_type=sa.Integer(), nullable=True)
    op.add_column("kitchen_issues", sa.Column("consumption_type", sa.String(20), nullable=True))
    op.add_column("kitchen_issues", sa.Column("reference", sa.String(100), nullable=True))
    op.create_table(
        "daily_menus",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campus_id", sa.Integer(), sa.ForeignKey("campuses.id"), nullable=False, index=True),
        sa.Column("meal_type", sa.String(20), nullable=False),
        sa.Column("menu_date", sa.Date(), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("description", sa.String(1000), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("meal_type IN ('BREAKFAST','LUNCH','DINNER')", name="ck_daily_menu_meal_type"),
    )
    op.create_index("ix_daily_menus_campus_date", "daily_menus", ["campus_id", "menu_date"])


def downgrade() -> None:
    bind = op.get_bind()
    checks = {
        "dated menus": "SELECT count(*) FROM daily_menus",
        "consumption without a session or menu":
            "SELECT count(*) FROM kitchen_issues WHERE meal_session_id IS NULL OR menu_id IS NULL",
        "items with an emoji or photo": "SELECT count(*) FROM items WHERE emoji IS NOT NULL OR photo_key IS NOT NULL",
        "suppliers with contact, city or state":
            "SELECT count(*) FROM suppliers WHERE contact_person IS NOT NULL OR city IS NOT NULL OR state IS NOT NULL",
        "purchase lines with an expiry date": "SELECT count(*) FROM purchase_items WHERE expiry_date IS NOT NULL",
    }
    found = {label: bind.execute(sa.text(sql)).scalar() for label, sql in checks.items()}
    blocking = {label: n for label, n in found.items() if n}
    if blocking:
        raise RuntimeError(f"Refusing to downgrade M4 while its data exists: {blocking}")
    op.drop_index("ix_daily_menus_campus_date", table_name="daily_menus")
    op.drop_table("daily_menus")
    op.drop_column("kitchen_issues", "reference")
    op.drop_column("kitchen_issues", "consumption_type")
    op.alter_column("kitchen_issues", "menu_id", existing_type=sa.Integer(), nullable=False)
    op.alter_column("kitchen_issues", "meal_session_id", existing_type=sa.Integer(), nullable=False)
    op.drop_column("purchase_items", "expiry_date")
    for name in ("state", "city", "contact_person"):
        op.drop_column("suppliers", name)
    op.drop_column("items", "photo_key")
    op.drop_column("items", "emoji")
