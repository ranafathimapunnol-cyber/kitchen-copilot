"""organisation logo and cover photo (M12)

Revision ID: b8e2d4f6a1c3
Revises: e5f7a9c1b3d6

Additive: three nullable columns on organizations (current logo and cover
photo storage keys, last change time), the same shape as the campus logo
and photo (e2b7c4d9a5f1). No existing row is changed. The files live in the
private attachment storage, never in the database.

Needs explicit authorization for any database with real records: the API
container runs "alembic upgrade head" at start, so this upgrade refuses
unless KC_AUTHORIZE_MIGRATION=b8e2d4f6a1c3 is set.
"""

import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b8e2d4f6a1c3"
down_revision: Union[str, None] = "e5f7a9c1b3d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

AUTHORIZATION_ENV = "KC_AUTHORIZE_MIGRATION"


def upgrade() -> None:
    if os.environ.get(AUTHORIZATION_ENV) != revision:
        raise RuntimeError(
            f"Migration {revision} (organisation logo and cover photo) is not authorized for this database. "
            f"After explicit approval and a verified backup, run it with {AUTHORIZATION_ENV}={revision}.")
    op.add_column("organizations", sa.Column("logo_key", sa.String(200), nullable=True))
    op.add_column("organizations", sa.Column("photo_key", sa.String(200), nullable=True))
    op.add_column("organizations", sa.Column("media_updated_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    in_use = op.get_bind().execute(sa.text(
        "SELECT count(*) FROM organizations WHERE logo_key IS NOT NULL OR photo_key IS NOT NULL")).scalar()
    if in_use:
        raise RuntimeError(f"Refusing to downgrade: {in_use} organisation(s) have a logo or cover photo.")
    op.drop_column("organizations", "media_updated_at")
    op.drop_column("organizations", "photo_key")
    op.drop_column("organizations", "logo_key")
