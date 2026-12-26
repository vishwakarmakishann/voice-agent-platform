"""add calls.room_finished_at

Revision ID: 7da9b83de8fc
Revises: 78646b5618ee
Create Date: 2026-12-26 09:07:47.312133
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7da9b83de8fc"
down_revision: str | None = "78646b5618ee"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("calls", sa.Column("room_finished_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("calls", "room_finished_at")
