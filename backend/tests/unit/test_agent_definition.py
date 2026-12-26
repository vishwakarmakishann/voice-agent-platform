from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.factories import PROMPT_FILE, agent_definition, seed_settings
from voice_platform.agent_definitions.definition import AgentDefinition


def test_current_time_needs_a_known_timezone() -> None:
    with pytest.raises(ValidationError, match="needs a timezone"):
        agent_definition(tools=["current_time"])
    with pytest.raises(ValidationError, match="Unknown timezone"):
        agent_definition(tools=["current_time"], timezone="Mars/Olympus")
    assert agent_definition(tools=["current_time"], timezone="Asia/Kolkata").tools == [
        "current_time"
    ]


def test_rejects_duplicate_tools_unknown_fields_and_empty_prompt() -> None:
    with pytest.raises(ValidationError, match="only once"):
        agent_definition(tools=["end_call", "end_call"])
    with pytest.raises(ValidationError):
        agent_definition(voice_speed=1.2)  # not a setting: refused rather than silently stored
    with pytest.raises(ValidationError):
        agent_definition(prompt="   ")
    with pytest.raises(ValidationError):
        agent_definition(llm=[])


def test_surrounding_whitespace_is_dropped_and_empty_texts_mean_none() -> None:
    definition = agent_definition(
        prompt="  Be brief.\n", greeting="   ", stt_failure_message=" Sorry "
    )
    assert definition.prompt == "Be brief."
    assert definition.greeting is None
    assert definition.stt_failure_message == "Sorry"


def test_providers_lists_every_model_provider() -> None:
    definition = agent_definition(
        llm=[{"provider": "groq", "model": "a"}, {"provider": "google", "model": "b"}]
    )
    assert definition.providers == {"deepgram", "groq", "google"}


def test_definition_from_seed_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_FALLBACKS", '[{"provider": "google", "model": "gemini-2.5-flash"}]')
    seed = seed_settings(
        agent_greeting="Hello",
        agent_tools="end_call,current_time",
        agent_timezone="Asia/Kolkata",
        turn_detection="vad",
        recording_enabled=False,
    )
    definition = AgentDefinition.from_seed(seed)
    assert definition.prompt == PROMPT_FILE.read_text(encoding="utf-8").strip()
    assert definition.greeting == "Hello"
    assert [m.model for m in definition.llm] == ["test-model", "gemini-2.5-flash"]
    assert definition.tools == ["end_call", "current_time"]
    assert definition.turn_handling.turn_detection == "vad"
    assert definition.recording_enabled is False
