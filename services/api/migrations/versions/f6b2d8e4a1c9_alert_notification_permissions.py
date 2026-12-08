"""alert, alert-rule and notification permissions (M6)

Revision ID: f6b2d8e4a1c9
Revises: d9f1b3a7c5e2

1. permissions.action also accepts ACKNOWLEDGE, RESOLVE and DELETE: the
   column widens from VARCHAR(10) to VARCHAR(20) (ACKNOWLEDGE has 11
   letters) and the check is widened; every existing row stays valid.
2. New modules and permission rows (no grant to anyone):
     alert:        alert.read, alert.acknowledge, alert.resolve
     alert_rule:   alert_rule.read, alert_rule.create, alert_rule.update, alert_rule.delete
     notification: notification.read, notification.update
   Which are STAFF-assignable is decided in app/api/dependencies.py
   (alert_rule.create/update/delete are not).

No existing permission, assignment or user is changed.

Needs KC_AUTHORIZE_MIGRATION=f6b2d8e4a1c9.
"""

import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f6b2d8e4a1c9"
down_revision: Union[str, None] = "d9f1b3a7c5e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AUTHORIZATION_ENV = "KC_AUTHORIZE_MIGRATION"
OLD_ACTIONS = "action IN ('CREATE', 'READ', 'UPDATE')"
NEW_ACTIONS = "action IN ('CREATE', 'READ', 'UPDATE', 'ACKNOWLEDGE', 'RESOLVE', 'DELETE')"
NEW_MODULES = {
    "alert": ("Alerts", ["READ", "ACKNOWLEDGE", "RESOLVE"]),
    "alert_rule": ("Alert Rules", ["READ", "CREATE", "UPDATE", "DELETE"]),
    "notification": ("Notifications", ["READ", "UPDATE"]),
}
CODES = tuple(NEW_MODULES)


def upgrade() -> None:
    if os.environ.get(AUTHORIZATION_ENV) != revision:
        raise RuntimeError(f"Migration {revision} is not authorized for this database. After explicit approval and "
                           f"a verified backup, run it with {AUTHORIZATION_ENV}={revision}.")
    bind = op.get_bind()
    op.alter_column("permissions", "action", existing_type=sa.String(10), type_=sa.String(20), existing_nullable=False)
    op.drop_constraint("ck_permission_allowed_actions", "permissions", type_="check")
    op.create_check_constraint("ck_permission_allowed_actions", "permissions", NEW_ACTIONS)
    for code, (name, actions) in NEW_MODULES.items():
        if bind.execute(sa.text("SELECT 1 FROM modules WHERE code = :c"), {"c": code}).first():
            raise RuntimeError(f"Module {code} already exists.")
        module_id = bind.execute(sa.text("INSERT INTO modules (name, code) VALUES (:n, :c) RETURNING id"),
                                 {"n": name, "c": code}).scalar()
        for action in actions:
            bind.execute(sa.text("INSERT INTO permissions (module_id, action, permission_code) VALUES (:m, :a, :p)"),
                         {"m": module_id, "a": action, "p": f"{code}.{action.lower()}"})


def downgrade() -> None:
    bind = op.get_bind()
    in_use = bind.execute(sa.text(
        "SELECT count(*) FROM staff_access_assignments a JOIN permissions p ON p.id = a.permission_id "
        "JOIN modules m ON m.id = p.module_id WHERE m.code IN :codes").bindparams(sa.bindparam("codes", expanding=True)),
        {"codes": list(CODES)}).scalar()
    if in_use:
        raise RuntimeError(f"Refusing to downgrade M6: {in_use} staff assignments use its permissions.")
    others = bind.execute(sa.text(
        "SELECT count(*) FROM permissions p JOIN modules m ON m.id = p.module_id "
        "WHERE p.action IN ('ACKNOWLEDGE', 'RESOLVE', 'DELETE') AND m.code NOT IN :codes")
        .bindparams(sa.bindparam("codes", expanding=True)), {"codes": list(CODES)}).scalar()
    if others:
        raise RuntimeError("Refusing to downgrade M6: other permissions use the widened actions.")
    bind.execute(sa.text("DELETE FROM permissions WHERE module_id IN (SELECT id FROM modules WHERE code IN :codes)")
                 .bindparams(sa.bindparam("codes", expanding=True)), {"codes": list(CODES)})
    bind.execute(sa.text("DELETE FROM modules WHERE code IN :codes").bindparams(sa.bindparam("codes", expanding=True)),
                 {"codes": list(CODES)})
    op.drop_constraint("ck_permission_allowed_actions", "permissions", type_="check")
    op.create_check_constraint("ck_permission_allowed_actions", "permissions", OLD_ACTIONS)
    op.alter_column("permissions", "action", existing_type=sa.String(20), type_=sa.String(10), existing_nullable=False)
