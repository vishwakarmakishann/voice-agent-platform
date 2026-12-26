"""The agent configuration a call ran with, recorded so any call can be explained or reproduced.

Built by the agent at call start from its settings and the exact prompt text it used. Secrets
(API keys, URLs, credentials) are never part of it. Identical configurations share one stored
row per organization, identified by `content_hash`.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict

from voice_platform.config import (
    AgentSettings,
    LlmSpec,
    SttProvider,
    TtsProvider,
)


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


class TurnHandlingConfig(_Frozen):
    """Unset values mean the LiveKit Agents defaults of the agent's pinned SDK version."""

    turn_detection: Literal["vad", "stt"] | None
    endpointing_min_delay: float | None
    endpointing_max_delay: float | None
    interruption_mode: Literal["vad", "adaptive"] | None
    interruption_min_duration: float | None
    preemptive_generation: bool | None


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
    turn_handling: TurnHandlingConfig
    tools: list[str]
    timezone: str | None
    recording_enabled: bool

    @classmethod
    def from_settings(cls, settings: AgentSettings, prompt: str) -> CallConfig:
        s = settings
        return cls(
            prompt=prompt,
            prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
            greeting=s.agent_greeting,
            stt_failure_message=s.agent_stt_failure_message,
            stt=SttConfig(
                provider=s.stt_provider,
                model=s.stt_model,
                language=s.stt_language,
                connect_timeout_seconds=s.stt_connect_timeout_seconds,
                max_retries=s.stt_max_retries,
            ),
            llm=s.llm_chain,
            llm_attempt_timeout_seconds=s.llm_attempt_timeout_seconds,
            tts=TtsConfig(provider=s.tts_provider, model=s.tts_model),
            turn_handling=TurnHandlingConfig(
                turn_detection=s.turn_detection,
                endpointing_min_delay=s.endpointing_min_delay,
                endpointing_max_delay=s.endpointing_max_delay,
                interruption_mode=s.interruption_mode,
                interruption_min_duration=s.interruption_min_duration,
                preemptive_generation=s.preemptive_generation,
            ),
            tools=list(s.agent_tools),
            timezone=s.agent_timezone,
            recording_enabled=s.recording_enabled,
        )

    def content_hash(self) -> str:
        """Stable across processes: SHA-256 of the canonical JSON form."""
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(canonical.encode()).hexdigest()
