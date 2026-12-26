from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.factories import agent_settings, analytics_settings, api_settings, seed_settings
from voice_platform.config import LlmSpec


def test_database_url_is_normalized_to_asyncpg() -> None:
    assert api_settings().sqlalchemy_url.startswith("postgresql+asyncpg://")
    assert api_settings(database_url="postgres://a:b@h/db").sqlalchemy_url == (
        "postgresql+asyncpg://a:b@h/db"
    )


def test_non_postgres_url_is_rejected() -> None:
    with pytest.raises(ValueError):
        _ = api_settings(database_url="mysql://a:b@h/db").sqlalchemy_url


def test_web_origins_accept_comma_separated_values() -> None:
    s = api_settings(web_origins="http://a.test, https://b.test")
    assert s.web_origins == ["http://a.test", "https://b.test"]


def test_production_rejects_dev_livekit_credentials() -> None:
    with pytest.raises(ValidationError, match="real LiveKit credentials"):
        api_settings(app_env="production", livekit_api_key="devkey", livekit_api_secret="secret")
    with pytest.raises(ValidationError, match="real LiveKit credentials"):
        api_settings(app_env="production", livekit_api_key="prod", livekit_api_secret="short")
    ok = api_settings(app_env="production", livekit_api_key="prod", livekit_api_secret="x" * 32)
    assert ok.cookie_secure is True


def test_cookie_secure_defaults_off_in_development() -> None:
    assert api_settings().cookie_secure is False
    assert api_settings(session_cookie_secure=True).cookie_secure is True


def test_agent_worker_settings_hold_only_infrastructure() -> None:
    settings = agent_settings(google_api_key=None)
    assert settings.configured_providers == {"deepgram", "groq"}
    assert agent_settings(groq_api_key=None).configured_providers == {"deepgram"}


def test_seed_settings_require_models_and_a_prompt_file() -> None:
    with pytest.raises(ValidationError):
        seed_settings(llm_provider="unknown")
    with pytest.raises(ValidationError):
        seed_settings(llm_model="")
    with pytest.raises(ValidationError, match="AGENT_PROMPT_FILE"):
        seed_settings(agent_prompt_file="/nonexistent/prompt.md")
    tools = seed_settings(agent_tools="end_call, current_time").agent_tools
    assert tools == ["end_call", "current_time"]


def test_analytics_requires_its_llm_key() -> None:
    with pytest.raises(ValidationError, match="GOOGLE_API_KEY"):
        analytics_settings(analytics_llm_provider="google")


def test_llm_thinking_options_are_gemini_only_and_exclusive() -> None:
    with pytest.raises(ValidationError, match="only supported for Gemini"):
        LlmSpec(provider="groq", model="m", thinking_level="minimal")
    with pytest.raises(ValidationError, match="not both"):
        LlmSpec(provider="google", model="m", thinking_level="low", thinking_budget=0)
    assert (
        LlmSpec(provider="google", model="m", thinking_level="minimal").thinking_level == "minimal"
    )


def test_seed_llm_fallbacks_parse_from_json(monkeypatch: pytest.MonkeyPatch) -> None:
    # Read from the environment exactly as in production (.env values are JSON-decoded there).
    chain = '[{"provider": "google", "model": "gemini-2.5-flash", "thinking_budget": 0}]'
    monkeypatch.setenv("LLM_FALLBACKS", chain)
    assert [(spec.provider, spec.model) for spec in seed_settings().llm_chain] == [
        ("groq", "test-model"),
        ("google", "gemini-2.5-flash"),
    ]
    monkeypatch.setenv(
        "LLM_FALLBACKS", '[{"provider": "groq", "model": "m", "thinking_level": "low"}]'
    )
    with pytest.raises(ValidationError, match="only supported for Gemini"):
        seed_settings()
