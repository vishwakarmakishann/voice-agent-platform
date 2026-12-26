from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from livekit.agents.voice.events import CloseReason

from tests.factories import agent_settings
from voice_platform.agent.call import _CLOSE_REASON_OUTCOME, CallController, parse_job_metadata
from voice_platform.enums import CallChannel


def test_every_close_reason_has_an_outcome() -> None:
    assert set(_CLOSE_REASON_OUTCOME) == set(CloseReason)


def test_job_metadata_parsing() -> None:
    call_id = uuid.uuid4()
    parsed = parse_job_metadata(json.dumps({"call_id": str(call_id), "channel": "web"}))
    assert parsed == (call_id, CallChannel.WEB)
    for raw in (None, "", "not json", json.dumps({"channel": "web"})):
        new_id, channel = parse_job_metadata(raw)
        assert isinstance(new_id, uuid.UUID) and channel is CallChannel.OTHER


def _turn_kwargs(**overrides: Any) -> dict[str, Any]:
    controller = CallController.__new__(CallController)
    controller.settings = agent_settings(**overrides)
    return controller._turn_handling_kwargs()


def test_turn_handling_uses_sdk_defaults_when_unset() -> None:
    assert _turn_kwargs() == {}


def test_turn_handling_passes_only_configured_values() -> None:
    kwargs = _turn_kwargs(
        turn_detection="vad",
        endpointing_min_delay=0.3,
        interruption_mode="vad",
        preemptive_generation=True,
    )
    assert kwargs == {
        "turn_handling": {
            "turn_detection": "vad",
            "endpointing": {"min_delay": 0.3},
            "interruption": {"mode": "vad"},
            "preemptive_generation": {"enabled": True},
        }
    }


def test_providers_registry_builds_pipeline() -> None:
    from voice_platform.providers import build_pipeline, plugin_modules

    settings = agent_settings()
    pipeline = build_pipeline(settings)
    assert (pipeline.llm_ref.provider, pipeline.llm_ref.model) == ("groq", "test-model")
    assert plugin_modules(settings) == ["livekit.plugins.deepgram", "livekit.plugins.groq"]


def test_fallback_chain_uses_livekit_fallback_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    from livekit.agents import llm

    from voice_platform.providers import build_pipeline, plugin_modules

    monkeypatch.setenv(
        "LLM_FALLBACKS",
        '[{"provider": "google", "model": "gemini-2.5-flash", "thinking_budget": 0}]',
    )
    settings = agent_settings(google_api_key="g")
    pipeline = build_pipeline(settings)
    assert isinstance(pipeline.llm, llm.FallbackAdapter)
    assert (
        pipeline.llm_ref.model == "test-model"
    )  # the primary; the answering model is recorded later
    assert "livekit.plugins.google" in plugin_modules(settings)


def test_current_time_tool_speaks_a_12_hour_clock() -> None:
    import re

    from voice_platform.agent.tools import build_tools

    settings = agent_settings(agent_tools="current_time", agent_timezone="Asia/Kolkata")
    (tool,) = build_tools(settings)
    import asyncio

    text = asyncio.run(tool())  # type: ignore[operator]
    assert re.search(r", (1[0-2]|[1-9]):[0-5]\d (AM|PM) \(Asia/Kolkata\)$", text), text
