"""Request and response models. These define the public API (and the generated OpenAPI schema)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from voice_platform.agent_definitions.definition import AgentDefinition, ToolName
from voice_platform.auth.passwords import MIN_PASSWORD_LENGTH
from voice_platform.calls.config_snapshot import CallConfig
from voice_platform.config import LlmProvider, SttProvider, TtsProvider
from voice_platform.db.models import SLUG_PATTERN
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
from voice_platform.tools.builtins import BuiltinToolSettings
from voice_platform.tools.spec import TOOL_NAME_PATTERN, ToolSecret, ToolSpec


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# -- auth & accounts -----------------------------------------------------------


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=1000)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=1000)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=1000)


class UserOut(_Out):
    id: uuid.UUID
    email: str
    display_name: str | None
    is_platform_admin: bool
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None


class UserUpdate(BaseModel):
    """Platform admins only: account-level changes that affect every organization."""

    display_name: str | None = Field(default=None, max_length=200)
    is_active: bool | None = None
    is_platform_admin: bool | None = None
    password: str | None = Field(default=None, min_length=MIN_PASSWORD_LENGTH, max_length=1000)


# -- organizations ------------------------------------------------------------


class OrganizationOut(_Out):
    id: uuid.UUID
    name: str
    slug: str
    created_at: datetime


class OrganizationSummary(OrganizationOut):
    member_count: int


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(min_length=1, max_length=63, pattern=SLUG_PATTERN)


class OrganizationUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class MembershipOut(_Out):
    organization: OrganizationOut
    role: MemberRole


class MeOut(UserOut):
    organizations: list[MembershipOut]
    active_organization_id: uuid.UUID | None


class ActiveOrganizationRequest(BaseModel):
    organization_id: uuid.UUID


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str | None
    role: MemberRole
    is_active: bool
    last_login_at: datetime | None
    joined_at: datetime


class MemberAdd(BaseModel):
    """Adds an existing account by email, or creates one (then `password` is required)."""

    email: EmailStr
    role: MemberRole = MemberRole.VIEWER
    display_name: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, min_length=MIN_PASSWORD_LENGTH, max_length=1000)


class MemberUpdate(BaseModel):
    role: MemberRole


# -- calls --------------------------------------------------------------------


class StartCallRequest(BaseModel):
    agent_id: uuid.UUID
    # Call the agent's current draft instead of its published version (owners and admins).
    draft: bool = False


class StartCallResponse(BaseModel):
    call_id: uuid.UUID
    room_name: str
    livekit_url: str
    token: str


class CallSummary(_Out):
    id: uuid.UUID
    agent_id: uuid.UUID | None
    agent_name: str | None
    channel: CallChannel
    status: CallStatus
    end_reason: EndReason | None
    participant_identity: str | None
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    duration_ms: int | None
    turn_count: int
    error_count: int
    avg_e2e_latency_ms: float | None
    stt_provider: str | None
    stt_model: str | None
    llm_provider: str | None
    llm_model: str | None
    tts_provider: str | None
    tts_model: str | None
    analysis_status: AnalysisStatus
    summary: str | None
    sentiment: Sentiment | None
    satisfaction: Satisfaction | None
    resolution: Resolution | None
    has_recording: bool
    deleted_at: datetime | None


class CallPage(BaseModel):
    items: list[CallSummary]
    next_cursor: str | None


class TurnOut(_Out):
    position: int
    role: TurnRole
    text: str
    interrupted: bool
    offset_ms: int | None
    transcription_delay_ms: float | None
    end_of_turn_delay_ms: float | None
    llm_ttft_ms: float | None
    tts_ttfb_ms: float | None
    e2e_latency_ms: float | None


class ToolCallOut(_Out):
    id: int
    after_position: int
    name: str
    arguments: Any
    output: str | None
    is_error: bool
    # HTTP tools only: how long the request took and the status it returned.
    duration_ms: float | None
    http_status: int | None
    created_at: datetime


class CallErrorOut(_Out):
    id: int
    source: str
    message: str
    recoverable: bool
    created_at: datetime


class CallDetail(CallSummary):
    room_name: str
    llm_input_tokens: int | None
    llm_output_tokens: int | None
    tts_characters: int | None
    stt_audio_seconds: float | None
    analysis_attempts: int
    analysis_error: str | None
    analyzed_at: datetime | None
    resolution_notes: str | None
    turns: list[TurnOut]
    tool_calls: list[ToolCallOut]
    errors: list[CallErrorOut]
    # The agent version that took the call: its number once published, None for a discarded draft.
    agent_version_number: int | None
    agent_version_status: AgentVersionStatus | None
    # The agent configuration the call ran with; None for calls recorded before it was captured.
    config: CallConfig | None


# -- stats --------------------------------------------------------------------


class LatencyStat(BaseModel):
    avg: float | None
    p50: float | None
    p95: float | None
    samples: int


class DayCount(BaseModel):
    day: date  # a UTC calendar day
    count: int


class StatsOut(BaseModel):
    created_from: datetime
    created_to: datetime
    calls_by_status: dict[str, int]
    avg_duration_ms: float | None
    sentiment: dict[str, int]
    resolution: dict[str, int]
    satisfaction: dict[str, int]
    latency: dict[str, LatencyStat]
    calls_per_day: list[DayCount]


class HealthOut(BaseModel):
    status: str


# -- agents -------------------------------------------------------------------------


def _strip(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


class ProvidersOut(BaseModel):
    """Providers an agent may use: supported and with an API key configured."""

    stt: list[SttProvider]
    llm: list[LlmProvider]
    tts: list[TtsProvider]
    # Without it, unset turn handling means local models, and adaptive interruptions are refused.
    livekit_cloud_inference: bool


class AgentVersionSummary(BaseModel):
    version_number: int
    notes: str | None
    published_at: datetime
    published_by: str | None


class AgentVersionOut(AgentVersionSummary):
    definition: AgentDefinition


class AgentDraftOut(BaseModel):
    # Send back when saving, publishing or discarding: a stale revision means someone else saved.
    revision: int
    definition: AgentDefinition
    updated_at: datetime


class AgentSummary(BaseModel):
    id: uuid.UUID
    name: str
    archived: bool
    published_version_number: int | None
    published_at: datetime | None
    has_draft: bool
    updated_at: datetime


class AgentDetail(AgentSummary):
    draft: AgentDraftOut | None
    published: AgentVersionOut | None
    # Tools of the published version that changed (or were archived) since it was published:
    # publish again to use their current definitions.
    outdated_tools: list[uuid.UUID]
    # Built-in tools whose organization settings changed since it was published.
    outdated_builtins: list[ToolName]


class AgentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    definition: AgentDefinition

    _strip_name = field_validator("name", mode="before")(_strip)


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    archived: bool | None = None

    _strip_name = field_validator("name", mode="before")(_strip)


class DraftSave(BaseModel):
    definition: AgentDefinition
    # The draft revision the editor started from; None when the agent had no draft.
    revision: int | None


class PublishRequest(BaseModel):
    revision: int
    notes: str | None = Field(default=None, max_length=1000)


class RestoreRequest(BaseModel):
    """Make a published version the draft. `revision`: the current draft's, if there is one."""

    revision: int | None


class ModelOut(BaseModel):
    id: str
    label: str
    group: str | None
    languages: list[str]
    thinking: bool | None


class ModelListOut(BaseModel):
    """A provider's models of one kind, as the provider currently lists them."""

    models: list[ModelOut]
    # Names of language codes (speech recognition), e.g. {"hi": "Hindi"}.
    language_names: dict[str, str]


# -- tools --------------------------------------------------------------------------


class BuiltinToolOut(BaseModel):
    key: ToolName  # what an agent definition lists in `tools`
    function_name: str
    title: str
    summary: str
    # What the model is told; the organization's instructions are added after it.
    description: str
    # End call: what the agent does before hanging up when settings say nothing.
    default_end_instructions: str | None
    settings: BuiltinToolSettings
    # 0 until the organization changes the settings.
    revision: int


class ToolOut(BaseModel):
    id: uuid.UUID
    name: str
    spec: ToolSpec
    revision: int
    archived: bool
    # Whether credentials are stored; their values are never returned.
    has_secret: bool
    created_at: datetime
    updated_at: datetime


class ToolCreate(BaseModel):
    name: str = Field(pattern=TOOL_NAME_PATTERN)
    spec: ToolSpec
    # Required when the spec's authentication needs credentials; write-only.
    secret: ToolSecret | None = None


class ToolUpdate(BaseModel):
    """Change the name or spec (a new revision), archive, or replace the credentials."""

    name: str | None = Field(default=None, pattern=TOOL_NAME_PATTERN)
    spec: ToolSpec | None = None
    secret: ToolSecret | None = None
    archived: bool | None = None


class ToolTestRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolTestOut(BaseModel):
    """What happened, and exactly what the model would receive."""

    ok: bool
    output: str
    http_status: int | None
    duration_ms: float
