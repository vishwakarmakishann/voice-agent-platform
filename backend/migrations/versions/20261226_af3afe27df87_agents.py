"""agents

Agents per organization with versions: one editable draft and immutable, numbered published
versions. Calls record the agent and version that took them. Existing calls have none.

Revision ID: af3afe27df87
Revises: 85942c101e66
Create Date: 2026-12-26 11:55:04.122201
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "af3afe27df87"
down_revision: str | None = "85942c101e66"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agents",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("published_version_id", sa.UUID(), nullable=True),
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
            name=op.f("fk_agents_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_agents_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agents")),
    )
    op.create_index(op.f("ix_agents_organization_id"), "agents", ["organization_id"], unique=False)
    op.create_index(
        "uq_agents_organization_id_name",
        "agents",
        ["organization_id", sa.literal_column("lower(name)")],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.create_table(
        "agent_versions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "published",
                name="agent_version_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=True),
        sa.Column("definition", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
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
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by_user_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "(status = 'published') = (version_number IS NOT NULL AND published_at IS NOT NULL)",
            name=op.f("ck_agent_versions_published_fields"),
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agents.id"],
            name=op.f("fk_agent_versions_agent_id_agents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_agent_versions_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["published_by_user_id"],
            ["users.id"],
            name=op.f("fk_agent_versions_published_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_versions")),
        sa.UniqueConstraint(
            "agent_id", "version_number", name=op.f("uq_agent_versions_agent_id_version_number")
        ),
    )
    op.create_index(
        "uq_agent_versions_one_draft",
        "agent_versions",
        ["agent_id"],
        unique=True,
        postgresql_where=sa.text("status = 'draft'"),
    )
    # agents and agent_versions reference each other: this key is added once both exist.
    op.create_foreign_key(
        op.f("fk_agents_published_version_id_agent_versions"),
        "agents",
        "agent_versions",
        ["published_version_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.add_column("calls", sa.Column("agent_id", sa.UUID(), nullable=True))
    op.add_column("calls", sa.Column("agent_version_id", sa.UUID(), nullable=True))
    op.create_index(op.f("ix_calls_agent_id"), "calls", ["agent_id"], unique=False)
    op.create_index(op.f("ix_calls_agent_version_id"), "calls", ["agent_version_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_calls_agent_id_agents"),
        "calls",
        "agents",
        ["agent_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_calls_agent_version_id_agent_versions"),
        "calls",
        "agent_versions",
        ["agent_version_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_calls_agent_version_id_agent_versions"), "calls", type_="foreignkey"
    )
    op.drop_constraint(op.f("fk_calls_agent_id_agents"), "calls", type_="foreignkey")
    op.drop_index(op.f("ix_calls_agent_version_id"), table_name="calls")
    op.drop_index(op.f("ix_calls_agent_id"), table_name="calls")
    op.drop_column("calls", "agent_version_id")
    op.drop_column("calls", "agent_id")
    op.drop_constraint(
        op.f("fk_agents_published_version_id_agent_versions"), "agents", type_="foreignkey"
    )
    op.drop_index(
        "uq_agent_versions_one_draft",
        table_name="agent_versions",
        postgresql_where=sa.text("status = 'draft'"),
    )
    op.drop_table("agent_versions")
    op.drop_index(
        "uq_agents_organization_id_name",
        table_name="agents",
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.drop_index(op.f("ix_agents_organization_id"), table_name="agents")
    op.drop_table("agents")
