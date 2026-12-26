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

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Local development reads `<repo>/.env`. In containers the file does not exist and values come
# from the real environment, which always takes precedence over the file.
_REPO_ROOT = Path(__file__).resolve().parents[3]
_ENV_FILE = _REPO_ROOT / ".env"

_DEV_LIVEKIT_CREDENTIALS = {("devkey", "secret")}

SttProvider = Literal["deepgram"]
LlmProvider = Literal["groq", "google"]
TtsProvider = Literal["deepgram"]
ThinkingLevel = Literal["minimal", "low", "medium", "high"]


class LlmSpec(BaseModel):
    """One language model: provider, model and its generation options.

    Thinking options are Gemini features: `thinking_level` for Gemini 3 models, `thinking_budget`
    (tokens, 0 disables thinking) for Gemini 2.5 models. Unset values use the provider's default.
    """

    provider: LlmProvider
    model: str = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    thinking_level: ThinkingLevel | None = None
    thinking_budget: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _check_thinking(self) -> Self:
        thinking = self.thinking_level is not None or self.thinking_budget is not None
        if thinking and self.provider != "google":
            raise ValueError(
                f"Thinking options are only supported for Gemini, not '{self.provider}'"
            )
        if self.thinking_level is not None and self.thinking_budget is not None:
            raise ValueError("Set either a thinking level or a thinking budget, not both")
        return self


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
    # Whether LiveKit Cloud inference (the cloud turn detector, adaptive interruptions) can be
    # used. Off for self-hosted LiveKit: unset turn handling then means the local turn-detector
    # model and voice-activity interruptions, in every run mode.
    livekit_cloud_inference: bool = False
    # Agent availability: a registered agent worker records that it is alive this often, and the
    # API starts calls only while some worker has done so within the stale limit.
    agent_heartbeat_seconds: float = Field(default=5, gt=0)
    agent_stale_after_seconds: float = Field(default=20, gt=0)

    # Tools. SECRET_ENCRYPTION_KEY: comma-separated Fernet keys (the first encrypts); required in
    # production. Private network addresses are refused unless allowed (local development).
    secret_encryption_key: SecretStr | None = None
    tools_allow_private_networks: bool = False
    tool_response_max_bytes: int = Field(default=1_000_000, ge=1_000)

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
    def _check_heartbeat(self) -> Self:
        if self.agent_stale_after_seconds < 2 * self.agent_heartbeat_seconds:
            raise ValueError(
                "AGENT_STALE_AFTER_SECONDS must be at least twice AGENT_HEARTBEAT_SECONDS"
            )
        return self

    @model_validator(mode="after")
    def _check_production_safety(self) -> Self:
        if self.is_production:
            if self.secret_encryption_key is None:
                raise ValueError("APP_ENV=production requires SECRET_ENCRYPTION_KEY")
            if self.tools_allow_private_networks:
                raise ValueError("APP_ENV=production refuses TOOLS_ALLOW_PRIVATE_NETWORKS")
            pair = (self.livekit_api_key, self.livekit_api_secret.get_secret_value())
            if pair in _DEV_LIVEKIT_CREDENTIALS or len(pair[1]) < 32:
                raise ValueError(
                    "APP_ENV=production requires real LiveKit credentials "
                    "(not the dev key, and a secret of at least 32 characters)"
                )
        return self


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

    @property
    def configured_providers(self) -> frozenset[str]:
        """Providers whose API key is set: the only ones an agent can use."""
        return frozenset(
            provider
            for provider in ("deepgram", "groq", "google")
            if (key := getattr(self, f"{provider}_api_key")) is not None and key.get_secret_value()
        )


class ApiSettings(_SettingsWithProviderKeys):
    """HTTP API process. It reads provider keys only to know which providers agents may use."""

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
    # Model lists shown in the agent editor are fetched live from the providers and cached.
    model_catalog_ttl_seconds: int = Field(default=900, ge=0)
    model_catalog_timeout_seconds: float = Field(default=10, gt=0)

    _split_origins = field_validator("web_origins", mode="before")(_split_csv)

    @property
    def cookie_secure(self) -> bool:
        if self.session_cookie_secure is not None:
            return self.session_cookie_secure
        return self.is_production


class AgentSettings(_SettingsWithProviderKeys):
    """Voice agent worker process. What an agent says and which models it uses come from its
    published version in the database (see agents/definition.py), not from here."""

    # Connection policy of the speech-to-text stream. Unset: the SDK defaults (10 s per attempt,
    # 3 retries). Once every attempt has failed the caller cannot be heard, and the agent ends
    # the call (after speaking the agent's STT failure message, if it has one).
    stt_connect_timeout_seconds: float | None = Field(default=None, gt=0)
    stt_max_retries: int | None = Field(default=None, ge=0)

    agent_metrics_port: int | None = Field(default=None, ge=1, le=65535)
    # Job processes kept started and ready, so a new call does not wait for one to spawn.
    # Unset: LiveKit's default (0 in `dev` mode, up to 4 in `start` mode).
    agent_idle_processes: int | None = Field(default=None, ge=0)
    call_finalize_timeout_seconds: float = Field(default=60, gt=0)
    # A tool's "say while waiting" line is spoken only if the tool is still running after this
    # long: fast tools answer without it, slow ones are not met with silence. 0: always at once.
    tool_filler_delay_seconds: float = Field(default=0.4, ge=0, le=10)


class AgentSeedSettings(BaseSettings):
    """The variables `voice-platform create-agent` turns into an organization's first agent.

    Used once per organization; afterwards the agent is edited in the dashboard.
    """

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE, env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    stt_provider: SttProvider
    stt_model: str = Field(min_length=1)
    stt_language: str = Field(min_length=1)

    llm_provider: LlmProvider
    llm_model: str = Field(min_length=1)
    llm_temperature: float | None = Field(default=None, ge=0, le=2)
    llm_thinking_level: ThinkingLevel | None = None
    llm_thinking_budget: int | None = Field(default=None, ge=0)
    # Tried in order when the primary model errors or times out. JSON list of LlmSpec objects.
    llm_fallbacks: list[LlmSpec] = Field(default_factory=list)
    llm_attempt_timeout_seconds: float | None = Field(default=None, gt=0)

    tts_provider: TtsProvider
    tts_model: str = Field(min_length=1)

    agent_prompt_file: Path
    agent_greeting: str | None = None
    agent_stt_failure_message: str | None = None
    agent_tools: Annotated[list[Literal["end_call", "current_time"]], NoDecode] = Field(
        default_factory=list
    )
    agent_timezone: str | None = None

    turn_detection: Literal["vad", "stt"] | None = None
    endpointing_min_delay: float | None = Field(default=None, ge=0)
    endpointing_max_delay: float | None = Field(default=None, ge=0)
    interruption_mode: Literal["vad", "adaptive"] | None = None
    interruption_min_duration: float | None = Field(default=None, ge=0)
    preemptive_generation: bool | None = None

    recording_enabled: bool = True

    _split_tools = field_validator("agent_tools", mode="before")(_split_csv)
    _resolve_prompt = field_validator("agent_prompt_file", mode="before")(_from_repo_root)

    @property
    def llm_chain(self) -> list[LlmSpec]:
        """The primary model followed by its fallbacks."""
        primary = LlmSpec(
            provider=self.llm_provider,
            model=self.llm_model,
            temperature=self.llm_temperature,
            thinking_level=self.llm_thinking_level,
            thinking_budget=self.llm_thinking_budget,
        )
        return [primary, *self.llm_fallbacks]

    @model_validator(mode="after")
    def _check_prompt_file(self) -> Self:
        if not self.agent_prompt_file.is_file():
            raise ValueError(f"AGENT_PROMPT_FILE does not exist: {self.agent_prompt_file}")
        return self


class AnalyticsSettings(_SettingsWithProviderKeys):
    """Post-call analytics worker process."""

    analytics_llm_provider: LlmProvider
    analytics_llm_model: str = Field(min_length=1)
    analytics_llm_thinking_level: ThinkingLevel | None = None
    analytics_llm_thinking_budget: int | None = Field(default=None, ge=0)
    analytics_poll_interval_seconds: float = Field(default=5, gt=0)
    analytics_batch_size: int = Field(default=5, ge=1)
    analytics_max_attempts: int = Field(default=3, ge=1)
    analytics_retry_base_seconds: float = Field(default=30, gt=0)
    analytics_running_timeout_minutes: int = Field(default=10, ge=1)
    call_pending_timeout_minutes: int = Field(default=15, ge=1)
    call_max_duration_minutes: int = Field(default=120, ge=1)
    # LiveKit stops the agent's on_session_end hook after 300 s, so after 5 minutes no outcome
    # can still arrive for a finished room.
    call_finalize_grace_minutes: int = Field(default=5, ge=1)

    @property
    def analytics_llm_spec(self) -> LlmSpec:
        # Temperature 0: analysis should be as deterministic as the model allows.
        return LlmSpec(
            provider=self.analytics_llm_provider,
            model=self.analytics_llm_model,
            temperature=0,
            thinking_level=self.analytics_llm_thinking_level,
            thinking_budget=self.analytics_llm_thinking_budget,
        )

    @model_validator(mode="after")
    def _check_keys(self) -> Self:
        self.key_for(self.analytics_llm_spec.provider)
        return self


@lru_cache
def get_common_settings() -> CommonSettings:
    return CommonSettings()


@lru_cache
def get_api_settings() -> ApiSettings:
    return ApiSettings()


@lru_cache
def get_agent_settings() -> AgentSettings:
    return AgentSettings()


@lru_cache
def get_analytics_settings() -> AnalyticsSettings:
    return AnalyticsSettings()
