"""Request and response models. These define the public API (and the generated OpenAPI schema)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from voice_platform.auth.passwords import MIN_PASSWORD_LENGTH
from voice_platform.enums import (
    AnalysisStatus,
    CallChannel,
    CallStatus,
    EndReason,
    Resolution,
    Satisfaction,
    Sentiment,
    TurnRole,
    UserRole,
)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# -- auth & users -----------------------------------------------------------


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=1000)


class UserOut(_Out):
    id: uuid.UUID
    email: str
    display_name: str | None
    role: UserRole
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=1000)
    display_name: str | None = Field(default=None, max_length=200)
    role: UserRole = UserRole.VIEWER


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)
    role: UserRole | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=MIN_PASSWORD_LENGTH, max_length=1000)


# -- calls --------------------------------------------------------------------


class StartCallResponse(BaseModel):
    call_id: uuid.UUID
    room_name: str
    livekit_url: str
    token: str


class CallSummary(_Out):
    id: uuid.UUID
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
    llm_provider: str | None
    llm_model: str | None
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
    created_at: datetime


class CallErrorOut(_Out):
    id: int
    source: str
    message: str
    recoverable: bool
    created_at: datetime


class CallDetail(CallSummary):
    room_name: str
    stt_provider: str | None
    stt_model: str | None
    tts_provider: str | None
    tts_model: str | None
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


# -- stats --------------------------------------------------------------------


class LatencyStat(BaseModel):
    avg: float | None
    p50: float | None
    p95: float | None
    samples: int


class DayCount(BaseModel):
    day: datetime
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
