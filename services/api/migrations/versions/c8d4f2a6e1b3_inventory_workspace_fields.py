"""purchase-order prices, bill due date / tax / verification, outsourced item defaults (M9)

Revision ID: c8d4f2a6e1b3
Revises: b2c6d8f0a4e1

Owner request 5 Dec 2026 (Inventory workspace: Purchase Orders and Supplier
Bills tabs, Outsourced Food item management). Approved by the owner the same
day as "one additive migration, new nullable columns only". Additive only:

1. purchase_order_items.unit_rate   expected price per unit (an estimate; the
   supplier bill stays the cost of record)
2. purchases gains
   - due_date              when the bill must be paid (overdue = unpaid after it)
   - tax_amount            tax on the bill (NULL = none)
   - verification_status   DRAFT / PENDING / VERIFIED / REJECTED, separate from
                           payment status (NULL = recorded before M9, shown as
                           "Not reviewed")
   - verified_by / verified_at / verification_note  who decided, when, why
3. items gains default_supplier_id and default_unit_price, used to pre-fill
   outsourced food order lines.

No existing row, value, permission or user is changed or deleted.

Needs KC_AUTHORIZE_MIGRATION=c8d4f2a6e1b3.
"""

import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c8d4f2a6e1b3"
down_revision: Union[str, None] = "b2c6d8f0a4e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AUTHORIZATION_ENV = "KC_AUTHORIZE_MIGRATION"


def upgrade() -> None:
    if os.environ.get(AUTHORIZATION_ENV) != revision:
        raise RuntimeError(f"Migration {revision} is not authorized for this database. After explicit approval and "
                           f"a verified backup, run it with {AUTHORIZATION_ENV}={revision}.")
    op.add_column("purchase_order_items", sa.Column("unit_rate", sa.Numeric(18, 4)))
    op.create_check_constraint("ck_purchase_order_item_rate", "purchase_order_items",
                               "unit_rate IS NULL OR unit_rate >= 0")

    op.add_column("purchases", sa.Column("due_date", sa.Date()))
    op.add_column("purchases", sa.Column("tax_amount", sa.Numeric(18, 2)))
    op.add_column("purchases", sa.Column("verification_status", sa.String(20)))
    op.add_column("purchases", sa.Column("verified_by", sa.Integer(), sa.ForeignKey("users.id")))
    op.add_column("purchases", sa.Column("verified_at", sa.DateTime(timezone=True)))
    op.add_column("purchases", sa.Column("verification_note", sa.String(500)))
    op.create_check_constraint("ck_purchase_due_date", "purchases", "due_date IS NULL OR due_date >= purchase_date")
    op.create_check_constraint("ck_purchase_tax", "purchases", "tax_amount IS NULL OR tax_amount >= 0")
    op.create_check_constraint("ck_purchase_verification_status", "purchases",
                               "verification_status IS NULL OR verification_status IN "
                               "('DRAFT', 'PENDING', 'VERIFIED', 'REJECTED')")
    op.create_check_constraint("ck_purchase_verified_pair", "purchases",
                               "(verified_at IS NULL) = (verified_by IS NULL)")

    op.add_column("items", sa.Column("default_supplier_id", sa.Integer(), sa.ForeignKey("suppliers.id")))
    op.add_column("items", sa.Column("default_unit_price", sa.Numeric(18, 4)))
    op.create_check_constraint("ck_item_default_price", "items",
                               "default_unit_price IS NULL OR default_unit_price >= 0")


def downgrade() -> None:
    bind = op.get_bind()
    used = bind.execute(sa.text(
        "SELECT (SELECT count(*) FROM purchases WHERE verification_status IS NOT NULL OR due_date IS NOT NULL "
        "OR tax_amount IS NOT NULL) + (SELECT count(*) FROM purchase_order_items WHERE unit_rate IS NOT NULL) "
        "+ (SELECT count(*) FROM items WHERE default_supplier_id IS NOT NULL OR default_unit_price IS NOT NULL)"
    )).scalar()
    if used:
        raise RuntimeError(f"Refusing to downgrade M9: {used} rows use the new columns. "
                           "Restore the pre-migration backup instead.")
    op.drop_constraint("ck_item_default_price", "items", type_="check")
    op.drop_column("items", "default_unit_price")
    op.drop_column("items", "default_supplier_id")
    for name in ("ck_purchase_verified_pair", "ck_purchase_verification_status", "ck_purchase_tax",
                 "ck_purchase_due_date"):
        op.drop_constraint(name, "purchases", type_="check")
    for column in ("verification_note", "verified_at", "verified_by", "verification_status", "tax_amount", "due_date"):
        op.drop_column("purchases", column)
    op.drop_constraint("ck_purchase_order_item_rate", "purchase_order_items", type_="check")
    op.drop_column("purchase_order_items", "unit_rate")
