"""Settings and agent builders for tests.

`_env_file=None` keeps a developer's .env out of the tests.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from voice_platform.agent_definitions.definition import AgentDefinition
from voice_platform.calls.config_snapshot import CallConfig
from voice_platform.config import AgentSeedSettings, AgentSettings, AnalyticsSettings, ApiSettings

PROMPT_FILE = Path(__file__).resolve().parents[1] / "src/voice_platform/agent/prompts/default.md"

COMMON: dict[str, Any] = {
    "database_url": "postgresql://u:p@localhost:5432/db",
    "livekit_url": "ws://localhost:7880",
    "livekit_api_key": "devkey",
    "livekit_api_secret": "test-livekit-secret-0123456789abcdef",
    "agent_name": "test-agent",
    "storage_local_dir": str(Path(__file__).resolve().parent / ".storage"),
    # A Fernet key for tests only (tool credentials are encrypted with it).
    "secret_encryption_key": "uXQjqm_3l_XSjqUXi8M0lV6v1JX2bPcqRtz5wE9Ckhg=",
}


def api_settings(**overrides: Any) -> ApiSettings:
    values = {
        **COMMON,
        "livekit_public_url": "ws://localhost:7880",
        "web_origins": "http://localhost:3000",
        # Agents may use only providers with a key: deepgram and groq here, not google.
        "deepgram_api_key": "dg",
        "groq_api_key": "gq",
        **overrides,
    }
    return ApiSettings(_env_file=None, **values)


def agent_settings(**overrides: Any) -> AgentSettings:
    values = {**COMMON, "deepgram_api_key": "dg", "groq_api_key": "gq", **overrides}
    return AgentSettings(_env_file=None, **values)


def seed_settings(**overrides: Any) -> AgentSeedSettings:
    values = {
        "stt_provider": "deepgram",
        "stt_model": "nova-3",
        "stt_language": "en",
        "llm_provider": "groq",
        "llm_model": "test-model",
        "tts_provider": "deepgram",
        "tts_model": "aura-2-test",
        "agent_prompt_file": str(PROMPT_FILE),
        **overrides,
    }
    return AgentSeedSettings(_env_file=None, **values)


def agent_definition(**overrides: Any) -> AgentDefinition:
    values: dict[str, Any] = {
        "prompt": "You are a test agent.",
        "stt": {"provider": "deepgram", "model": "nova-3", "language": "en"},
        "llm": [{"provider": "groq", "model": "test-model"}],
        "tts": {"provider": "deepgram", "model": "aura-2-test"},
        **overrides,
    }
    return AgentDefinition.model_validate(values)


def analytics_settings(**overrides: Any) -> AnalyticsSettings:
    values = {
        **COMMON,
        "analytics_llm_provider": "groq",
        "analytics_llm_model": "test-model",
        "groq_api_key": "gq",
        **overrides,
    }
    return AnalyticsSettings(_env_file=None, **values)


def call_config(prompt: str = "You are a test agent.", **overrides: Any) -> CallConfig:
    """The snapshot of a test agent definition (`overrides` are definition fields)."""
    return CallConfig.from_definition(
        agent_definition(prompt=prompt, **overrides), agent_settings()
    )
