from __future__ import annotations

import hashlib
import json

from tests.factories import agent_definition, agent_settings, call_config
from voice_platform.calls.config_snapshot import CallConfig


def test_config_records_the_pipeline_but_never_secrets() -> None:
    settings = agent_settings(
        deepgram_api_key="dg-secret-value", groq_api_key="gq-secret-value", stt_max_retries=1
    )
    definition = agent_definition(
        prompt="Be brief.",
        greeting="Hello there",
        tools=["end_call", "current_time"],
        timezone="Asia/Kolkata",
        turn_handling={"turn_detection": "vad"},
    )
    config = CallConfig.from_definition(definition, settings)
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
    assert config.stt.max_retries == 1  # the worker's connection policy is recorded too


def test_fingerprint_is_stable_and_follows_every_setting() -> None:
    base = call_config()
    assert call_config().content_hash() == base.content_hash()
    assert call_config(prompt="Something else").content_hash() != base.content_hash()
    tts = {"provider": "deepgram", "model": "aura-2-other"}
    assert call_config(tts=tts).content_hash() != base.content_hash()
    turn = {"endpointing_min_delay": 0.3}
    assert call_config(turn_handling=turn).content_hash() != base.content_hash()
    llm = [{"provider": "groq", "model": "test-model"}, {"provider": "google", "model": "b"}]
    with_fallback = call_config(llm=llm)
    assert [m.model for m in with_fallback.llm] == ["test-model", "b"]
    assert with_fallback.content_hash() != base.content_hash()


def test_stored_config_reads_back_identically() -> None:
    config = call_config(greeting="Hi")
    assert CallConfig.model_validate(config.model_dump(mode="json")) == config
