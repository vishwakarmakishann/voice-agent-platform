"""The agent configuration a call ran with, recorded so any call can be explained or reproduced.

Built by the agent at call start from the agent version's definition plus the worker's
connection policy. Secrets (API keys, URLs, credentials) are never part of it. Identical
configurations share one stored row per organization, identified by `content_hash`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict

from voice_platform.agent_definitions.definition import AgentDefinition, ToolName, TurnHandling
from voice_platform.config import AgentSettings, LlmSpec, SttProvider, TtsProvider
from voice_platform.tools.builtins import BuiltinToolSettings
from voice_platform.tools.spec import ToolSpec


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SttConfig(_Frozen):
    provider: SttProvider
    model: str
    language: str
    connect_timeout_seconds: float | None
    max_retries: int | None


class TtsConfig(_Frozen):
    provider: TtsProvider
    model: str


class CustomToolConfig(_Frozen):
    """One of the organization's tools as the call used it (secrets are never part of it)."""

    id: uuid.UUID
    name: str
    revision: int
    spec: ToolSpec


class CallConfig(_Frozen):
    format_version: Literal[1] = 1
    prompt: str
    prompt_sha256: str
    greeting: str | None
    stt_failure_message: str | None
    stt: SttConfig
    llm: list[LlmSpec]  # the primary model first, then its fallbacks in order
    llm_attempt_timeout_seconds: float | None
    tts: TtsConfig
    turn_handling: TurnHandling
    # Decides what unset turn handling meant; None in snapshots recorded before it was captured.
    livekit_cloud_inference: bool | None = None
    tools: list[str]
    custom_tools: list[CustomToolConfig] = []  # empty in snapshots recorded before tools existed
    # The organization's settings of the enabled built-in tools (empty: recorded before them).
    builtin_tool_settings: dict[ToolName, BuiltinToolSettings] = {}
    # When a tool's "say while waiting" line is spoken; None: recorded before it was configurable
    # (then it was spoken at once).
    tool_filler_delay_seconds: float | None = None
    timezone: str | None
    recording_enabled: bool

    @classmethod
    def from_definition(
        cls,
        definition: AgentDefinition,
        settings: AgentSettings,
        custom_tools: list[CustomToolConfig] | None = None,
        builtin_tool_settings: dict[ToolName, BuiltinToolSettings] | None = None,
    ) -> CallConfig:
        d = definition
        return cls(
            prompt=d.prompt,
            prompt_sha256=hashlib.sha256(d.prompt.encode()).hexdigest(),
            greeting=d.greeting,
            stt_failure_message=d.stt_failure_message,
            stt=SttConfig(
                provider=d.stt.provider,
                model=d.stt.model,
                language=d.stt.language,
                connect_timeout_seconds=settings.stt_connect_timeout_seconds,
                max_retries=settings.stt_max_retries,
            ),
            llm=d.llm,
            llm_attempt_timeout_seconds=d.llm_attempt_timeout_seconds,
            tts=TtsConfig(provider=d.tts.provider, model=d.tts.model),
            turn_handling=d.turn_handling,
            livekit_cloud_inference=settings.livekit_cloud_inference,
            tools=list(d.tools),
            custom_tools=custom_tools or [],
            builtin_tool_settings=builtin_tool_settings or {},
            tool_filler_delay_seconds=settings.tool_filler_delay_seconds,
            timezone=d.timezone,
            recording_enabled=d.recording_enabled,
        )

    def content_hash(self) -> str:
        """Stable across processes: SHA-256 of the canonical JSON form."""
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(canonical.encode()).hexdigest()
