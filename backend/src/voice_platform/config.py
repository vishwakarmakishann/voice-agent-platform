"""Application settings: the only module that reads environment variables.

Each process (api, agent, analytics) loads the settings class it needs once at startup, so a
missing or invalid value stops the process immediately instead of failing during a live call.

Rules (see AGENTS.md):
- Provider and model identifiers have no defaults; they must be set explicitly.
- Operational tunables may have defaults; every default is documented in `.env.example`.
- Optional tuning values left unset fall back to the LiveKit Agents SDK's own defaults.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Local development reads `<repo>/.env`. In containers the file does not exist and values come
# from the real environment, which always takes precedence over the file.
_REPO_ROOT = Path(__file__).resolve().parents[3]
_ENV_FILE = _REPO_ROOT / ".env"

_DEV_LIVEKIT_CREDENTIALS = {("devkey", "secret")}

SttProvider = Literal["deepgram"]
LlmProvider = Literal["groq", "google"]
TtsProvider = Literal["deepgram"]


def _from_repo_root(value: object) -> object:
    """Resolve relative paths from .env against the repository root, not the working directory."""
    if value is None or value == "":
        return value
    path = Path(str(value)).expanduser()
    return path if path.is_absolute() else _REPO_ROOT / path


def _split_csv(value: object) -> object:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class CommonSettings(BaseSettings):
    """Settings shared by every process."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["text", "json"] = "text"

    database_url: SecretStr
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=5, ge=0)

    livekit_url: str
    livekit_api_key: str
    livekit_api_secret: SecretStr
    agent_name: str = Field(min_length=1)

    storage_backend: Literal["local"] = "local"
    storage_local_dir: Path

    _resolve_storage_dir = field_validator("storage_local_dir", mode="before")(_from_repo_root)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def sqlalchemy_url(self) -> str:
        """DATABASE_URL with the asyncpg driver, whatever scheme was configured."""
        url = self.database_url.get_secret_value()
        for prefix in ("postgresql+asyncpg://", "postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+asyncpg://" + url[len(prefix) :]
        raise ValueError("DATABASE_URL must be a PostgreSQL URL (postgresql://...)")

    @model_validator(mode="after")
    def _check_production_safety(self) -> Self:
        if self.is_production:
            pair = (self.livekit_api_key, self.livekit_api_secret.get_secret_value())
            if pair in _DEV_LIVEKIT_CREDENTIALS or len(pair[1]) < 32:
                raise ValueError(
                    "APP_ENV=production requires real LiveKit credentials "
                    "(not the dev key, and a secret of at least 32 characters)"
                )
        return self


class ApiSettings(CommonSettings):
    """HTTP API process."""

    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    livekit_public_url: str
    web_origins: Annotated[list[str], NoDecode] = Field(min_length=1)
    session_ttl_hours: int = Field(default=12, ge=1)
    session_cookie_name: str = "vp_session"
    session_cookie_secure: bool | None = None
    call_token_ttl_minutes: int = Field(default=60, ge=1)
    login_attempts_per_minute: int = Field(default=10, ge=1)
    call_starts_per_minute: int = Field(default=10, ge=1)
    # Trust the first X-Forwarded-For hop for client IPs (only when the API is reachable solely
    # through the web proxy, as in both supported deployments).
    trust_forwarded_for: bool = False

    _split_origins = field_validator("web_origins", mode="before")(_split_csv)

    @property
    def cookie_secure(self) -> bool:
        if self.session_cookie_secure is not None:
            return self.session_cookie_secure
        return self.is_production


class _SettingsWithProviderKeys(CommonSettings):
    """Adds model-provider API keys. Only the selected providers' keys are required."""

    deepgram_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    google_api_key: SecretStr | None = None

    def key_for(self, provider: str) -> str:
        value: SecretStr | None = getattr(self, f"{provider}_api_key", None)
        if value is None or not value.get_secret_value():
            raise ValueError(f"{provider.upper()}_API_KEY is required for provider '{provider}'")
        return value.get_secret_value()


class AgentSettings(_SettingsWithProviderKeys):
    """Voice agent worker process."""

    stt_provider: SttProvider
    stt_model: str = Field(min_length=1)
    stt_language: str = Field(min_length=1)

    llm_provider: LlmProvider
    llm_model: str = Field(min_length=1)
    llm_temperature: float | None = Field(default=None, ge=0, le=2)

    tts_provider: TtsProvider
    tts_model: str = Field(min_length=1)

    agent_prompt_file: Path
    agent_greeting: str | None = None
    agent_tools: Annotated[list[Literal["end_call", "current_time"]], NoDecode] = Field(
        default_factory=list
    )
    agent_timezone: str | None = None

    # Turn handling. Unset values use the LiveKit Agents SDK defaults.
    turn_detection: Literal["vad", "stt"] | None = None
    endpointing_min_delay: float | None = Field(default=None, ge=0)
    endpointing_max_delay: float | None = Field(default=None, ge=0)
    interruption_mode: Literal["vad", "adaptive"] | None = None
    interruption_min_duration: float | None = Field(default=None, ge=0)
    preemptive_generation: bool | None = None

    recording_enabled: bool = True
    agent_metrics_port: int | None = Field(default=None, ge=1, le=65535)
    call_finalize_timeout_seconds: float = Field(default=60, gt=0)

    _split_tools = field_validator("agent_tools", mode="before")(_split_csv)
    _resolve_prompt = field_validator("agent_prompt_file", mode="before")(_from_repo_root)

    @model_validator(mode="after")
    def _check_agent(self) -> Self:
        for provider in {self.stt_provider, self.llm_provider, self.tts_provider}:
            self.key_for(provider)
        if not self.agent_prompt_file.is_file():
            raise ValueError(f"AGENT_PROMPT_FILE does not exist: {self.agent_prompt_file}")
        if "current_time" in self.agent_tools:
            if not self.agent_timezone:
                raise ValueError("AGENT_TIMEZONE is required when the current_time tool is enabled")
            try:
                ZoneInfo(self.agent_timezone)
            except ZoneInfoNotFoundError as exc:
                raise ValueError(f"Unknown AGENT_TIMEZONE '{self.agent_timezone}'") from exc
        return self


class AnalyticsSettings(_SettingsWithProviderKeys):
    """Post-call analytics worker process."""

    analytics_llm_provider: LlmProvider
    analytics_llm_model: str = Field(min_length=1)
    analytics_poll_interval_seconds: float = Field(default=5, gt=0)
    analytics_batch_size: int = Field(default=5, ge=1)
    analytics_max_attempts: int = Field(default=3, ge=1)
    analytics_retry_base_seconds: float = Field(default=30, gt=0)
    analytics_running_timeout_minutes: int = Field(default=10, ge=1)
    call_pending_timeout_minutes: int = Field(default=15, ge=1)
    call_max_duration_minutes: int = Field(default=120, ge=1)

    @model_validator(mode="after")
    def _check_keys(self) -> Self:
        self.key_for(self.analytics_llm_provider)
        return self


@lru_cache
def get_common_settings() -> CommonSettings:
    return CommonSettings()  # type: ignore[call-arg]


@lru_cache
def get_api_settings() -> ApiSettings:
    return ApiSettings()  # type: ignore[call-arg]


@lru_cache
def get_agent_settings() -> AgentSettings:
    return AgentSettings()  # type: ignore[call-arg]


@lru_cache
def get_analytics_settings() -> AnalyticsSettings:
    return AnalyticsSettings()  # type: ignore[call-arg]
