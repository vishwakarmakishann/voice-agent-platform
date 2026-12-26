"""What an agent is: everything that decides how it talks, stored per version in the database.

Provider API keys and other infrastructure stay in the environment (see config.py); a definition
only names providers and models, and is checked against the providers whose key is configured.
"""

from __future__ import annotations

import uuid
from typing import Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from voice_platform.config import AgentSeedSettings, LlmSpec, SttProvider, TtsProvider

ToolName = Literal["end_call", "current_time"]


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SpeechToText(_Strict):
    provider: SttProvider
    model: str = Field(min_length=1, max_length=128)
    language: str = Field(min_length=1, max_length=32)


class TextToSpeech(_Strict):
    provider: TtsProvider
    model: str = Field(min_length=1, max_length=128)


class TurnHandling(_Strict):
    """Unset values mean the defaults of the agent worker's pinned LiveKit Agents version."""

    turn_detection: Literal["vad", "stt"] | None = None
    endpointing_min_delay: float | None = Field(default=None, ge=0, le=10)
    endpointing_max_delay: float | None = Field(default=None, ge=0, le=30)
    interruption_mode: Literal["vad", "adaptive"] | None = None
    interruption_min_duration: float | None = Field(default=None, ge=0, le=10)
    preemptive_generation: bool | None = None


class AgentDefinition(_Strict):
    prompt: str = Field(min_length=1, max_length=20_000)
    # Spoken when the call starts; none: the agent waits for the caller to speak first.
    greeting: str | None = Field(default=None, max_length=500)
    # Spoken before the agent ends a call because speech recognition is unavailable.
    stt_failure_message: str | None = Field(default=None, max_length=500)
    stt: SpeechToText
    # The primary model first, then fallbacks tried in order when it errors or times out.
    llm: list[LlmSpec] = Field(min_length=1, max_length=5)
    llm_attempt_timeout_seconds: float | None = Field(default=None, gt=0, le=60)
    tts: TextToSpeech
    turn_handling: TurnHandling = TurnHandling()
    tools: list[ToolName] = Field(default_factory=list)
    # The organization's own tools (HTTP or database, see tools/) the agent may use. Publishing
    # freezes them.
    custom_tools: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    timezone: str | None = Field(default=None, max_length=64)
    recording_enabled: bool = True

    @field_validator("prompt", mode="before")
    @classmethod
    def _strip_prompt(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("greeting", "stt_failure_message", mode="before")
    @classmethod
    def _strip_optional(cls, value: object) -> object:
        """Surrounding whitespace is not meaningful; an empty optional text means none."""
        return (value.strip() or None) if isinstance(value, str) else value

    @model_validator(mode="after")
    def _check(self) -> Self:
        if len(set(self.tools)) != len(self.tools) or len(set(self.custom_tools)) != len(
            self.custom_tools
        ):
            raise ValueError("Each tool can be enabled only once")
        if self.timezone is not None:
            try:
                ZoneInfo(self.timezone)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ValueError(f"Unknown timezone '{self.timezone}'") from exc
        if "current_time" in self.tools and self.timezone is None:
            raise ValueError("The current_time tool needs a timezone")
        return self

    @property
    def providers(self) -> frozenset[str]:
        return frozenset({self.stt.provider, self.tts.provider, *(m.provider for m in self.llm)})

    @classmethod
    def from_seed(cls, seed: AgentSeedSettings) -> AgentDefinition:
        """The definition described by the seed variables in the environment."""
        return cls(
            prompt=seed.agent_prompt_file.read_text(encoding="utf-8"),
            greeting=seed.agent_greeting,
            stt_failure_message=seed.agent_stt_failure_message,
            stt=SpeechToText(
                provider=seed.stt_provider, model=seed.stt_model, language=seed.stt_language
            ),
            llm=seed.llm_chain,
            llm_attempt_timeout_seconds=seed.llm_attempt_timeout_seconds,
            tts=TextToSpeech(provider=seed.tts_provider, model=seed.tts_model),
            turn_handling=TurnHandling(
                turn_detection=seed.turn_detection,
                endpointing_min_delay=seed.endpointing_min_delay,
                endpointing_max_delay=seed.endpointing_max_delay,
                interruption_mode=seed.interruption_mode,
                interruption_min_duration=seed.interruption_min_duration,
                preemptive_generation=seed.preemptive_generation,
            ),
            tools=list(seed.agent_tools),
            timezone=seed.agent_timezone,
            recording_enabled=seed.recording_enabled,
        )
