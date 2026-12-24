"""Model provider registry: provider name -> builder. Adding a provider means adding one builder.

Plugins are imported lazily so a process only loads the providers it actually uses.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from livekit.agents import llm, stt, tts

from voice_platform.config import AgentSettings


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


def _groq_llm(model: str, api_key: str, temperature: float | None) -> llm.LLM:
    from livekit.plugins import groq

    if temperature is None:
        return groq.LLM(model=model, api_key=api_key)
    return groq.LLM(model=model, api_key=api_key, temperature=temperature)


def _google_llm(model: str, api_key: str, temperature: float | None) -> llm.LLM:
    from livekit.plugins import google

    if temperature is None:
        return google.LLM(model=model, api_key=api_key)
    return google.LLM(model=model, api_key=api_key, temperature=temperature)


STT_BUILDERS: dict[str, Callable[[str, str, str], stt.STT]] = {"deepgram": _deepgram_stt}
TTS_BUILDERS: dict[str, Callable[[str, str], tts.TTS]] = {"deepgram": _deepgram_tts}
LLM_BUILDERS: dict[str, Callable[[str, str, float | None], llm.LLM]] = {
    "groq": _groq_llm,
    "google": _google_llm,
}

PLUGIN_MODULES = {
    "deepgram": "livekit.plugins.deepgram",
    "groq": "livekit.plugins.groq",
    "google": "livekit.plugins.google",
}


def build_llm(provider: str, model: str, api_key: str, temperature: float | None = None) -> llm.LLM:
    try:
        builder = LLM_BUILDERS[provider]
    except KeyError:
        raise ValueError(f"Unsupported LLM provider '{provider}'") from None
    return builder(model, api_key, temperature)


@dataclass(frozen=True, slots=True)
class Pipeline:
    stt: stt.STT
    llm: llm.LLM
    tts: tts.TTS
    stt_ref: ModelRef
    llm_ref: ModelRef
    tts_ref: ModelRef


def build_pipeline(settings: AgentSettings) -> Pipeline:
    return Pipeline(
        stt=STT_BUILDERS[settings.stt_provider](
            settings.stt_model, settings.stt_language, settings.key_for(settings.stt_provider)
        ),
        llm=build_llm(
            settings.llm_provider,
            settings.llm_model,
            settings.key_for(settings.llm_provider),
            settings.llm_temperature,
        ),
        tts=TTS_BUILDERS[settings.tts_provider](
            settings.tts_model, settings.key_for(settings.tts_provider)
        ),
        stt_ref=ModelRef(settings.stt_provider, settings.stt_model),
        llm_ref=ModelRef(settings.llm_provider, settings.llm_model),
        tts_ref=ModelRef(settings.tts_provider, settings.tts_model),
    )


def plugin_modules(settings: AgentSettings) -> list[str]:
    """Modules to preload in the worker for the configured providers only."""
    providers = {settings.stt_provider, settings.llm_provider, settings.tts_provider}
    return sorted(PLUGIN_MODULES[p] for p in providers)
