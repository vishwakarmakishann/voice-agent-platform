"""builtin tool settings

An organization's settings of the built-in tools, and the settings a published agent version
froze. Versions published before this froze the defaults (and, before tools existed, no custom
tools), which is recorded explicitly so every published version is fully frozen.

Revision ID: e1f911a42a71
Revises: 54eca9c06adf
Create Date: 2026-12-26 18:28:48.735891
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e1f911a42a71"
down_revision: str | None = "54eca9c06adf"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "builtin_tool_settings",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_by_user_id", sa.UUID(), nullable=True),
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
        sa.CheckConstraint(
            "key IN ('end_call', 'current_time')", name=op.f("ck_builtin_tool_settings_key_known")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_builtin_tool_settings_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name=op.f("fk_builtin_tool_settings_updated_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_builtin_tool_settings")),
        sa.UniqueConstraint(
            "organization_id", "key", name=op.f("uq_builtin_tool_settings_organization_id")
        ),
    )
    op.add_column(
        "agent_versions",
        sa.Column("builtin_tool_settings", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.execute(
        "UPDATE agent_versions SET tool_snapshots = '[]'::jsonb"
        " WHERE status = 'published' AND tool_snapshots IS NULL"
    )
    op.execute(
        """
        UPDATE agent_versions SET builtin_tool_settings = COALESCE(
            (SELECT jsonb_object_agg(key, '{"revision": 0, "settings":'
                ' {"instructions": null, "end_instructions": null}}'::jsonb)
             FROM jsonb_array_elements_text(definition -> 'tools') AS key),
            '{}'::jsonb)
        WHERE status = 'published'
        """
    )


def downgrade() -> None:
    op.drop_column("agent_versions", "builtin_tool_settings")
    op.drop_table("builtin_tool_settings")
