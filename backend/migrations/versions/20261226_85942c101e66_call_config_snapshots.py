"""call config snapshots

The agent configuration each call ran with, stored once per distinct configuration and
organization. Calls recorded before this revision have none.

Revision ID: 85942c101e66
Revises: 1bb9dc33f69d
Create Date: 2026-12-26 11:16:23.802117
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "85942c101e66"
down_revision: str | None = "1bb9dc33f69d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "call_config_snapshots",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_call_config_snapshots_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_call_config_snapshots")),
        sa.UniqueConstraint(
            "organization_id",
            "content_hash",
            name=op.f("uq_call_config_snapshots_organization_id_content_hash"),
        ),
    )
    op.add_column("calls", sa.Column("config_snapshot_id", sa.UUID(), nullable=True))
    op.create_index(
        op.f("ix_calls_config_snapshot_id"), "calls", ["config_snapshot_id"], unique=False
    )
    op.create_foreign_key(
        op.f("fk_calls_config_snapshot_id_call_config_snapshots"),
        "calls",
        "call_config_snapshots",
        ["config_snapshot_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_calls_config_snapshot_id_call_config_snapshots"), "calls", type_="foreignkey"
    )
    op.drop_index(op.f("ix_calls_config_snapshot_id"), table_name="calls")
    op.drop_column("calls", "config_snapshot_id")
    op.drop_table("call_config_snapshots")
