from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.factories import agent_settings, analytics_settings, api_settings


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


def test_agent_requires_key_for_selected_provider() -> None:
    with pytest.raises(ValidationError, match="GROQ_API_KEY"):
        agent_settings(groq_api_key=None)
    # Google key is not needed while Groq is the selected LLM.
    assert agent_settings(google_api_key=None).llm_provider == "groq"


def test_agent_rejects_unknown_provider() -> None:
    with pytest.raises(ValidationError):
        agent_settings(llm_provider="unknown")


def test_agent_model_has_no_default() -> None:
    with pytest.raises(ValidationError):
        agent_settings(llm_model="")


def test_agent_tools_parsing_and_timezone_rules() -> None:
    with pytest.raises(ValidationError, match="AGENT_TIMEZONE"):
        agent_settings(agent_tools="end_call,current_time")
    with pytest.raises(ValidationError, match="Unknown AGENT_TIMEZONE"):
        agent_settings(agent_tools="current_time", agent_timezone="Mars/Olympus")
    s = agent_settings(agent_tools="end_call, current_time", agent_timezone="Asia/Kolkata")
    assert s.agent_tools == ["end_call", "current_time"]


def test_agent_rejects_missing_prompt_file() -> None:
    with pytest.raises(ValidationError, match="AGENT_PROMPT_FILE"):
        agent_settings(agent_prompt_file="/nonexistent/prompt.md")


def test_analytics_requires_its_llm_key() -> None:
    with pytest.raises(ValidationError, match="GOOGLE_API_KEY"):
        analytics_settings(analytics_llm_provider="google")


def test_llm_thinking_options_are_gemini_only_and_exclusive() -> None:
    with pytest.raises(ValidationError, match="only supported for Gemini"):
        agent_settings(llm_thinking_level="minimal")  # provider is groq
    with pytest.raises(ValidationError, match="not both"):
        agent_settings(
            llm_provider="google",
            google_api_key="g",
            llm_thinking_level="low",
            llm_thinking_budget=0,
        )
    s = agent_settings(llm_provider="google", google_api_key="g", llm_thinking_level="minimal")
    assert s.llm_spec.thinking_level == "minimal"


def test_llm_fallbacks_parse_from_json_and_require_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    # Read from the environment exactly as in production (.env values are JSON-decoded there).
    chain = '[{"provider": "google", "model": "gemini-2.5-flash", "thinking_budget": 0}]'
    monkeypatch.setenv("LLM_FALLBACKS", chain)
    with pytest.raises(ValidationError, match="GOOGLE_API_KEY"):
        agent_settings()
    s = agent_settings(google_api_key="g")
    assert [(spec.provider, spec.model) for spec in s.llm_chain] == [
        ("groq", "test-model"),
        ("google", "gemini-2.5-flash"),
    ]
    monkeypatch.setenv(
        "LLM_FALLBACKS", '[{"provider": "groq", "model": "m", "thinking_level": "low"}]'
    )
    with pytest.raises(ValidationError, match="only supported for Gemini"):
        agent_settings()
