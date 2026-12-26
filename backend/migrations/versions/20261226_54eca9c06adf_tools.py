"""tools

An organization's tool library (HTTP tools with encrypted credentials), the tools a published
agent version froze, and the duration and HTTP status of each HTTP tool call.

Revision ID: 54eca9c06adf
Revises: af3afe27df87
Create Date: 2026-12-26 17:57:36.761808
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "54eca9c06adf"
down_revision: str | None = "af3afe27df87"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tools",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("secret_ciphertext", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_tools_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_tools_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tools")),
    )
    op.create_index(op.f("ix_tools_organization_id"), "tools", ["organization_id"], unique=False)
    op.create_index(
        "uq_tools_organization_id_name",
        "tools",
        ["organization_id", "name"],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.add_column(
        "agent_versions",
        sa.Column("tool_snapshots", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("call_tool_calls", sa.Column("duration_ms", sa.Float(), nullable=True))
    op.add_column("call_tool_calls", sa.Column("http_status", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("call_tool_calls", "http_status")
    op.drop_column("call_tool_calls", "duration_ms")
    op.drop_column("agent_versions", "tool_snapshots")
    op.drop_index(
        "uq_tools_organization_id_name",
        table_name="tools",
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.drop_index(op.f("ix_tools_organization_id"), table_name="tools")
    op.drop_table("tools")
