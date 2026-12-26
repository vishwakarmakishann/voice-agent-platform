"""Model provider registry: provider name -> builder. Adding a provider means adding one builder.

Plugins are imported lazily so a process only loads the providers it actually uses.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from livekit.agents import llm, stt, tts

from voice_platform.agent_definitions.definition import AgentDefinition
from voice_platform.config import AgentSettings, LlmSpec


@dataclass(frozen=True, slots=True)
class ModelRef:
    provider: str
    model: str


def _deepgram_stt(model: str, language: str, api_key: str) -> stt.STT:
    from livekit.plugins import deepgram

    return deepgram.STT(model=model, language=language, api_key=api_key)


def _deepgram_tts(model: str, api_key: str) -> tts.TTS:
    from livekit.plugins import deepgram

    return deepgram.TTS(model=model, api_key=api_key)


def _groq_llm(spec: LlmSpec, api_key: str) -> llm.LLM:
    from livekit.plugins import groq

    options: dict[str, Any] = {}
    if spec.temperature is not None:
        options["temperature"] = spec.temperature
    return groq.LLM(model=spec.model, api_key=api_key, **options)


def _google_llm(spec: LlmSpec, api_key: str) -> llm.LLM:
    from livekit.plugins import google

    options: dict[str, Any] = {}
    if spec.temperature is not None:
        options["temperature"] = spec.temperature
    if spec.thinking_level is not None:
        options["thinking_config"] = {"thinking_level": spec.thinking_level}
    elif spec.thinking_budget is not None:
        options["thinking_config"] = {"thinking_budget": spec.thinking_budget}
    return google.LLM(model=spec.model, api_key=api_key, **options)


STT_BUILDERS: dict[str, Callable[[str, str, str], stt.STT]] = {"deepgram": _deepgram_stt}
TTS_BUILDERS: dict[str, Callable[[str, str], tts.TTS]] = {"deepgram": _deepgram_tts}
LLM_BUILDERS: dict[str, Callable[[LlmSpec, str], llm.LLM]] = {
    "groq": _groq_llm,
    "google": _google_llm,
}

PLUGIN_MODULES = {
    "deepgram": "livekit.plugins.deepgram",
    "groq": "livekit.plugins.groq",
    "google": "livekit.plugins.google",
}


def build_llm(spec: LlmSpec, api_key: str) -> llm.LLM:
    try:
        builder = LLM_BUILDERS[spec.provider]
    except KeyError:
        raise ValueError(f"Unsupported LLM provider '{spec.provider}'") from None
    return builder(spec, api_key)


@dataclass(frozen=True, slots=True)
class Pipeline:
    stt: stt.STT
    llm: llm.LLM
    tts: tts.TTS
    stt_ref: ModelRef
    llm_ref: ModelRef
    tts_ref: ModelRef


def _build_llm_chain(definition: AgentDefinition, settings: AgentSettings) -> llm.LLM:
    models = [build_llm(spec, settings.key_for(spec.provider)) for spec in definition.llm]
    if len(models) == 1:
        return models[0]
    options: dict[str, Any] = {}
    if definition.llm_attempt_timeout_seconds is not None:
        options["attempt_timeout"] = definition.llm_attempt_timeout_seconds
    return llm.FallbackAdapter(models, **options)


def build_pipeline(definition: AgentDefinition, settings: AgentSettings) -> Pipeline:
    """The agent's models, authenticated with the worker's provider keys."""
    missing = sorted(definition.providers - settings.configured_providers)
    if missing:
        raise ValueError(f"No API key configured for provider(s): {', '.join(missing)}")
    stt_choice, tts_choice, primary = definition.stt, definition.tts, definition.llm[0]
    return Pipeline(
        stt=STT_BUILDERS[stt_choice.provider](
            stt_choice.model, stt_choice.language, settings.key_for(stt_choice.provider)
        ),
        llm=_build_llm_chain(definition, settings),
        tts=TTS_BUILDERS[tts_choice.provider](
            tts_choice.model, settings.key_for(tts_choice.provider)
        ),
        stt_ref=ModelRef(stt_choice.provider, stt_choice.model),
        # The primary model. The model that actually answered is recorded when the call ends,
        # from LiveKit's usage report (it differs when a fallback model was used).
        llm_ref=ModelRef(primary.provider, primary.model),
        tts_ref=ModelRef(tts_choice.provider, tts_choice.model),
    )


def plugin_modules(settings: AgentSettings) -> list[str]:
    """Plugins to preload in the worker: those of every provider with a configured key, since
    any agent version may use any of them."""
    return sorted(PLUGIN_MODULES[p] for p in settings.configured_providers)
