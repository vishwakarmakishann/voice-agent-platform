from __future__ import annotations

import hashlib
import json

import pytest

from tests.factories import agent_settings, call_config
from voice_platform.calls.config_snapshot import CallConfig


def test_config_records_the_pipeline_but_never_secrets() -> None:
    settings = agent_settings(
        deepgram_api_key="dg-secret-value",
        groq_api_key="gq-secret-value",
        agent_greeting="Hello there",
        agent_tools="end_call,current_time",
        agent_timezone="Asia/Kolkata",
        turn_detection="vad",
    )
    config = CallConfig.from_settings(settings, "Be brief.")
    stored = json.dumps(config.model_dump(mode="json"))
    secrets = (
        "dg-secret-value",
        "gq-secret-value",
        settings.livekit_api_secret.get_secret_value(),
        settings.database_url.get_secret_value(),
    )
    assert not [secret for secret in secrets if secret in stored]
    assert config.prompt_sha256 == hashlib.sha256(b"Be brief.").hexdigest()
    assert config.greeting == "Hello there"
    assert (config.stt.provider, config.tts.model) == ("deepgram", "aura-2-test")
    assert [(m.provider, m.model) for m in config.llm] == [("groq", "test-model")]
    assert config.tools == ["end_call", "current_time"]
    assert config.turn_handling.turn_detection == "vad"


def test_fingerprint_is_stable_and_follows_every_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    base = call_config()
    assert call_config().content_hash() == base.content_hash()
    assert call_config(prompt="Something else").content_hash() != base.content_hash()
    assert call_config(tts_model="aura-2-other").content_hash() != base.content_hash()
    assert call_config(endpointing_min_delay=0.3).content_hash() != base.content_hash()

    monkeypatch.setenv("LLM_FALLBACKS", '[{"provider": "google", "model": "gemini-2.5-flash"}]')
    with_fallback = call_config(google_api_key="g")
    assert [m.model for m in with_fallback.llm] == ["test-model", "gemini-2.5-flash"]
    assert with_fallback.content_hash() != base.content_hash()


def test_stored_config_reads_back_identically() -> None:
    config = call_config(agent_greeting="Hi")
    assert CallConfig.model_validate(config.model_dump(mode="json")) == config
