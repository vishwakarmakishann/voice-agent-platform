"""ORM models. The schema itself is owned by Alembic migrations (backend/migrations)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, get_args

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from voice_platform.agent_definitions.definition import ToolName
from voice_platform.db.base import Base, TimestampMixin, str_enum, utcnow
from voice_platform.enums import (
    AgentVersionStatus,
    AnalysisStatus,
    CallChannel,
    CallStatus,
    EndReason,
    MemberRole,
    Resolution,
    Satisfaction,
    Sentiment,
    TurnRole,
)


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    display_name: Mapped[str | None] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    # Operates the platform: creates organizations and manages user accounts. Seeing an
    # organization's calls still requires a membership in it.
    is_platform_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The organization a new login opens in (the last one the user switched to).
    last_organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        # use_alter: users and organizations reference each other.
        ForeignKey("organizations.id", ondelete="SET NULL", use_alter=True),
    )


# Lowercase letters, digits and inner hyphens; 1-63 characters (a DNS label).
SLUG_PATTERN = r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$"


class Organization(TimestampMixin, Base):
    """A tenant: every call belongs to exactly one organization."""

    __tablename__ = "organizations"
    __table_args__ = (CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(63), nullable=False, unique=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class OrganizationMember(TimestampMixin, Base):
    __tablename__ = "organization_members"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    role: Mapped[MemberRole] = mapped_column(str_enum(MemberRole, "member_role"), nullable=False)

    organization: Mapped[Organization] = relationship(lazy="joined")
    user: Mapped[User] = relationship(lazy="joined")


class UserSession(Base):
    """Server-side login session. Only a SHA-256 hash of the cookie token is stored."""

    __tablename__ = "user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    user_agent: Mapped[str | None] = mapped_column(String(500))
    # The organization this session is working in; membership is re-checked on every request.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="SET NULL")
    )

    user: Mapped[User] = relationship(lazy="joined")


class Agent(TimestampMixin, Base):
    """A voice agent of an organization. What it says and which models it uses live in its
    versions: one editable draft, and immutable published versions."""

    __tablename__ = "agents"
    __table_args__ = (
        # Names are unique among an organization's active agents (case-insensitive).
        Index(
            "uq_agents_organization_id_name",
            "organization_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # What calls use. None until the first version is published.
    published_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        # use_alter: agents and agent_versions reference each other.
        ForeignKey("agent_versions.id", ondelete="RESTRICT", use_alter=True),
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Archived agents keep their history but cannot take calls.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentVersion(Base):
    __tablename__ = "agent_versions"
    __table_args__ = (
        UniqueConstraint(
            "agent_id", "version_number", name="uq_agent_versions_agent_id_version_number"
        ),
        # At most one draft per agent.
        Index(
            "uq_agent_versions_one_draft",
            "agent_id",
            unique=True,
            postgresql_where=text("status = 'draft'"),
        ),
        # A version has a number and a publication time exactly when it is published.
        CheckConstraint(
            "(status = 'published') = (version_number IS NOT NULL AND published_at IS NOT NULL)",
            name="published_fields",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[AgentVersionStatus] = mapped_column(
        str_enum(AgentVersionStatus, "agent_version_status"), nullable=False
    )
    version_number: Mapped[int | None] = mapped_column(Integer)
    # An AgentDefinition (agent_definitions/definition.py), validated before it is stored.
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # Incremented on every draft save; a stale save (someone else saved first) is refused.
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        server_default=func.now(),
        onupdate=utcnow,
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Published versions: the HTTP tools they use, frozen at publication ([{id, name, revision,
    # spec}]). Drafts have none: they use the tools' current definitions.
    tool_snapshots: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # Published versions: the organization's settings of the built-in tools they enable, frozen
    # at publication ({key: {revision, settings}}). Drafts use the current settings.
    builtin_tool_settings: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class Tool(TimestampMixin, Base):
    """A tool of an organization that agents can use: an HTTP request the model can make."""

    __tablename__ = "tools"
    __table_args__ = (
        # The model calls a tool by name: unique among an organization's active tools.
        Index(
            "uq_tools_organization_id_name",
            "organization_id",
            "name",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    # An HttpToolSpec (tools/spec.py): never contains secret values.
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # Incremented when the name or spec changes; agent versions record the revision they froze.
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Encrypted ToolSecret (tools/secrets.py); never returned by the API.
    secret_ciphertext: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Archived tools cannot be added to agents; published versions that froze them still work.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BuiltinToolSetting(TimestampMixin, Base):
    """An organization's settings for one built-in tool (tools/builtins.py). No row: defaults."""

    __tablename__ = "builtin_tool_settings"
    __table_args__ = (
        UniqueConstraint("organization_id", "key"),
        CheckConstraint(
            "key IN (" + ", ".join(f"'{key}'" for key in get_args(ToolName)) + ")",
            name="key_known",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(32), nullable=False)
    # A BuiltinToolSettings.
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # Incremented on every change; agent versions record the revision they froze (0: defaults).
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class AgentWorker(Base):
    """A running agent worker, registered with LiveKit, and when it last said it is alive."""

    __tablename__ = "agent_workers"

    # LiveKit's worker id.
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_name: Mapped[str] = mapped_column(String(128), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class CallConfigSnapshot(Base):
    """One distinct agent configuration (see calls/config_snapshot.py), stored once per
    organization and shared by every call that ran with it."""

    __tablename__ = "call_config_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "content_hash",
            name="uq_call_config_snapshots_organization_id_content_hash",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class Call(TimestampMixin, Base):
    __tablename__ = "calls"
    __table_args__ = (
        Index("ix_calls_org_listing", "organization_id", "deleted_at", text("created_at DESC")),
        Index(
            "ix_calls_analysis_queue",
            "analysis_available_at",
            postgresql_where=text("analysis_status = 'pending'"),
        ),
        Index("ix_calls_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # RESTRICT: deleting an organization must be an explicit purge, never a cascade side effect.
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    room_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    channel: Mapped[CallChannel] = mapped_column(
        str_enum(CallChannel, "call_channel"), nullable=False
    )
    participant_identity: Mapped[str | None] = mapped_column(String(255))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # The agent and version that took the call; None for calls made before agents existed.
    # A discarded draft leaves agent_version_id empty; the config snapshot still has its content.
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="RESTRICT"), index=True
    )
    agent_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_versions.id", ondelete="SET NULL"), index=True
    )
    agent: Mapped[Agent | None] = relationship(lazy="raise")
    agent_version: Mapped[AgentVersion | None] = relationship(lazy="raise")
    # The configuration the agent ran with; None for calls recorded before snapshots existed.
    config_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("call_config_snapshots.id", ondelete="RESTRICT"),
        index=True,
    )

    status: Mapped[CallStatus] = mapped_column(str_enum(CallStatus, "call_status"), nullable=False)
    end_reason: Mapped[EndReason | None] = mapped_column(str_enum(EndReason, "call_end_reason"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set by LiveKit's room_finished webhook; the housekeeping sweep abandons calls the agent
    # still has not finalized a grace period after this.
    room_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the agent joined the call's room (LiveKit webhook); none: it never did.
    agent_joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)

    stt_provider: Mapped[str | None] = mapped_column(String(64))
    stt_model: Mapped[str | None] = mapped_column(String(128))
    llm_provider: Mapped[str | None] = mapped_column(String(64))
    llm_model: Mapped[str | None] = mapped_column(String(128))
    tts_provider: Mapped[str | None] = mapped_column(String(64))
    tts_model: Mapped[str | None] = mapped_column(String(128))

    turn_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_e2e_latency_ms: Mapped[float | None] = mapped_column(Float)
    llm_input_tokens: Mapped[int | None] = mapped_column(Integer)
    llm_output_tokens: Mapped[int | None] = mapped_column(Integer)
    tts_characters: Mapped[int | None] = mapped_column(Integer)
    stt_audio_seconds: Mapped[float | None] = mapped_column(Float)

    recording_key: Mapped[str | None] = mapped_column(String(512))
    recording_content_type: Mapped[str | None] = mapped_column(String(100))
    recording_size_bytes: Mapped[int | None] = mapped_column(BigInteger)

    analysis_status: Mapped[AnalysisStatus] = mapped_column(
        str_enum(AnalysisStatus, "call_analysis_status"), nullable=False
    )
    analysis_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    analysis_available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    analysis_error: Mapped[str | None] = mapped_column(Text)
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str | None] = mapped_column(Text)
    sentiment: Mapped[Sentiment | None] = mapped_column(str_enum(Sentiment, "call_sentiment"))
    satisfaction: Mapped[Satisfaction | None] = mapped_column(
        str_enum(Satisfaction, "call_satisfaction")
    )
    resolution: Mapped[Resolution | None] = mapped_column(str_enum(Resolution, "call_resolution"))
    resolution_notes: Mapped[str | None] = mapped_column(Text)

    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CallTurn(Base):
    """One message in the conversation, with the latency metrics LiveKit reports for it."""

    __tablename__ = "call_turns"
    __table_args__ = (UniqueConstraint("call_id", "position", name="uq_call_turns_position"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    call_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[TurnRole] = mapped_column(str_enum(TurnRole, "turn_role"), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    interrupted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    offset_ms: Mapped[int | None] = mapped_column(Integer)
    transcription_delay_ms: Mapped[float | None] = mapped_column(Float)
    end_of_turn_delay_ms: Mapped[float | None] = mapped_column(Float)
    llm_ttft_ms: Mapped[float | None] = mapped_column(Float)
    tts_ttfb_ms: Mapped[float | None] = mapped_column(Float)
    e2e_latency_ms: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class CallToolCall(Base):
    __tablename__ = "call_tool_calls"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    call_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    after_position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    arguments: Mapped[Any] = mapped_column(JSONB)
    output: Mapped[str | None] = mapped_column(Text)
    is_error: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # HTTP tools only: how long the request took and the status it returned.
    duration_ms: Mapped[float | None] = mapped_column(Float)
    http_status: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class CallError(Base):
    __tablename__ = "call_errors"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    call_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    recoverable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
