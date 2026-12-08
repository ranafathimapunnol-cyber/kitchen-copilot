"""alert rules: Other data source (M11)

Revision ID: e5f7a9c1b3d6
Revises: d4a7e1c9b2f5

Owner request 7 Dec 2026 (Alert Rules -> Data Source gains "Other").
Applied only after the owner has approved this schema change and a verified
backup exists.

Changed (widened; every existing value stays valid):
1. alert_rules.ck_alert_rule_source also allows OTHER. The name the user
   gives the source is kept in the existing conditions JSON column.

No column or table is added or removed, no row changes, no permission or
user is changed. Downgrade refuses while any rule uses OTHER.

Needs KC_AUTHORIZE_MIGRATION=e5f7a9c1b3d6.
"""

import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5f7a9c1b3d6"
down_revision: Union[str, None] = "d4a7e1c9b2f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AUTHORIZATION_ENV = "KC_AUTHORIZE_MIGRATION"
SOURCES = ("INVENTORY", "STOCK_MOVEMENTS", "WASTE", "CONSUMPTION", "HEADCOUNT", "INSPECTIONS", "TASKS",
           "PURCHASE_ORDERS", "DELIVERIES", "SUPPLIER_BILLS")


def _check(values) -> str:
    return "data_source IS NULL OR data_source IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    if os.environ.get(AUTHORIZATION_ENV) != revision:
        raise RuntimeError(f"Migration {revision} is not authorized for this database. After explicit approval and "
                           f"a verified backup, run it with {AUTHORIZATION_ENV}={revision}.")
    op.drop_constraint("ck_alert_rule_source", "alert_rules", type_="check")
    op.create_check_constraint("ck_alert_rule_source", "alert_rules", _check(SOURCES + ("OTHER",)))


def downgrade() -> None:
    used = op.get_bind().execute(sa.text("SELECT count(*) FROM alert_rules WHERE data_source = 'OTHER'")).scalar()
    if used:
        raise RuntimeError(f"{used} alert rule(s) use the Other data source; change them before downgrading.")
    op.drop_constraint("ck_alert_rule_source", "alert_rules", type_="check")
    op.create_check_constraint("ck_alert_rule_source", "alert_rules", _check(SOURCES))
