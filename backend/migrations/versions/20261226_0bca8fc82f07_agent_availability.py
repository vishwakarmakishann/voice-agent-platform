"""agent availability

Agent workers record a heartbeat (agent_workers), so calls start only while an agent is running.
Calls record when the agent joined their room, and a call whose room closed before any agent
joined ends as failed with the end reason "no_agent".

Revision ID: 0bca8fc82f07
Revises: 4e7688eb203f
Create Date: 2026-12-26 21:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0bca8fc82f07"
down_revision: str | None = "4e7688eb203f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_workers",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("agent_name", sa.String(length=128), nullable=False),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_workers")),
    )
    op.create_index(
        op.f("ix_agent_workers_last_seen_at"), "agent_workers", ["last_seen_at"], unique=False
    )
    op.add_column("calls", sa.Column("agent_joined_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_constraint(op.f("ck_calls_call_end_reason"), "calls", type_="check")
    op.create_check_constraint(
        op.f("ck_calls_call_end_reason"),
        "calls",
        "end_reason IN ('caller_hangup', 'agent_hangup', 'error', 'system_shutdown', 'abandoned',"
        " 'no_agent')",
    )


def downgrade() -> None:
    # Calls that ended without an agent count as abandoned in the earlier schema.
    op.execute("UPDATE calls SET end_reason = 'abandoned' WHERE end_reason = 'no_agent'")
    op.drop_constraint(op.f("ck_calls_call_end_reason"), "calls", type_="check")
    op.create_check_constraint(
        op.f("ck_calls_call_end_reason"),
        "calls",
        "end_reason IN ('caller_hangup', 'agent_hangup', 'error', 'system_shutdown', 'abandoned')",
    )
    op.drop_column("calls", "agent_joined_at")
    op.drop_index(op.f("ix_agent_workers_last_seen_at"), table_name="agent_workers")
    op.drop_table("agent_workers")
