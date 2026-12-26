"""organizations

Multi-tenancy: organizations, memberships with a per-organization role, the organization of every
call, and the active organization of each login session. The global user role is replaced by the
membership role plus a platform-admin flag.

Existing data (if any) moves into one organization named "Default organization" (slug
`default`; rename it from the dashboard): every user becomes a member (admins as owners, viewers
as viewers), admins also become platform admins, and every call belongs to it.

Downgrade restores the global role (admin for platform admins and organization owners/admins,
viewer otherwise) and drops all organization data.

Revision ID: 1bb9dc33f69d
Revises: 7da9b83de8fc
Create Date: 2026-12-26 10:21:51.480299
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "1bb9dc33f69d"
down_revision: str | None = "7da9b83de8fc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=63), nullable=False),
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
        sa.CheckConstraint(
            "slug ~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$'",
            name=op.f("ck_organizations_slug_format"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_organizations_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
        sa.UniqueConstraint("slug", name=op.f("uq_organizations_slug")),
    )
    op.create_table(
        "organization_members",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "owner",
                "admin",
                "viewer",
                name="member_role",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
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
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_organization_members_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_organization_members_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "user_id", name=op.f("pk_organization_members")),
    )
    op.create_index(
        op.f("ix_organization_members_user_id"), "organization_members", ["user_id"], unique=False
    )

    op.add_column(
        "users",
        sa.Column(
            "is_platform_admin", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column("users", sa.Column("last_organization_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_users_last_organization_id_organizations"),
        "users",
        "organizations",
        ["last_organization_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("user_sessions", sa.Column("organization_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_user_sessions_organization_id_organizations"),
        "user_sessions",
        "organizations",
        ["organization_id"],
        ["id"],
        ondelete="SET NULL",
    )
    # Nullable until existing calls have an organization.
    op.add_column("calls", sa.Column("organization_id", sa.UUID(), nullable=True))

    op.execute(
        """
        INSERT INTO organizations (id, name, slug, created_by_user_id)
        SELECT gen_random_uuid(), 'Default organization', 'default',
               (SELECT id FROM users WHERE role = 'admin' ORDER BY created_at LIMIT 1)
        WHERE EXISTS (SELECT 1 FROM users) OR EXISTS (SELECT 1 FROM calls)
        """
    )
    op.execute(
        """
        INSERT INTO organization_members (organization_id, user_id, role)
        SELECT o.id, u.id, CASE u.role WHEN 'admin' THEN 'owner' ELSE 'viewer' END
        FROM users u CROSS JOIN organizations o
        WHERE o.slug = 'default'
        """
    )
    op.execute(
        """
        UPDATE users SET
            is_platform_admin = (role = 'admin'),
            last_organization_id = (SELECT id FROM organizations WHERE slug = 'default')
        """
    )
    op.execute(
        "UPDATE user_sessions"
        " SET organization_id = (SELECT id FROM organizations WHERE slug = 'default')"
    )
    op.execute(
        "UPDATE calls SET organization_id = (SELECT id FROM organizations WHERE slug = 'default')"
    )

    op.alter_column("calls", "organization_id", nullable=False)
    op.create_foreign_key(
        op.f("fk_calls_organization_id_organizations"),
        "calls",
        "organizations",
        ["organization_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.drop_index(op.f("ix_calls_listing"), table_name="calls")
    op.create_index(
        "ix_calls_org_listing",
        "calls",
        ["organization_id", "deleted_at", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.drop_column("users", "role")  # also drops its CHECK constraint


def downgrade() -> None:
    op.add_column("users", sa.Column("role", sa.VARCHAR(length=32), nullable=True))
    op.execute(
        """
        UPDATE users u SET role = CASE
            WHEN u.is_platform_admin OR EXISTS (
                SELECT 1 FROM organization_members m
                WHERE m.user_id = u.id AND m.role IN ('owner', 'admin')
            ) THEN 'admin'
            ELSE 'viewer'
        END
        """
    )
    op.alter_column("users", "role", nullable=False)
    op.create_check_constraint("user_role", "users", "role IN ('admin', 'viewer')")

    op.drop_index("ix_calls_org_listing", table_name="calls")
    op.create_index(
        op.f("ix_calls_listing"),
        "calls",
        ["deleted_at", sa.literal_column("created_at DESC")],
        unique=False,
    )
    op.drop_constraint(op.f("fk_calls_organization_id_organizations"), "calls", type_="foreignkey")
    op.drop_column("calls", "organization_id")
    op.drop_constraint(
        op.f("fk_user_sessions_organization_id_organizations"), "user_sessions", type_="foreignkey"
    )
    op.drop_column("user_sessions", "organization_id")
    op.drop_constraint(
        op.f("fk_users_last_organization_id_organizations"), "users", type_="foreignkey"
    )
    op.drop_column("users", "last_organization_id")
    op.drop_column("users", "is_platform_admin")
    op.drop_index(op.f("ix_organization_members_user_id"), table_name="organization_members")
    op.drop_table("organization_members")
    op.drop_table("organizations")
