"""FastAPI application factory."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from voice_platform.api.ratelimit import RateLimiter
from voice_platform.api.routers import (
    agents,
    auth,
    calls,
    health,
    organizations,
    stats,
    tools,
    users,
    webhooks,
)
from voice_platform.config import ApiSettings, get_api_settings
from voice_platform.db.engine import Database
from voice_platform.logging_setup import configure_logging
from voice_platform.providers.catalog import ModelCatalog
from voice_platform.storage import build_storage
from voice_platform.tools.secrets import SecretBox

logger = logging.getLogger(__name__)

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_CSRF_EXEMPT_PREFIXES = ("/api/webhooks/",)


def _origin_of(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else None


def create_app(settings: ApiSettings | None = None) -> FastAPI:
    """Build the app. Settings load lazily so `voice-platform openapi` works without any env."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        s = settings or get_api_settings()
        configure_logging(s.log_level, s.log_format)
        app.state.settings = s
        app.state.db = Database(s)
        app.state.storage = build_storage(s)
        app.state.login_limiter = RateLimiter(s.login_attempts_per_minute)
        app.state.call_limiter = RateLimiter(s.call_starts_per_minute)
        provider_client = httpx.AsyncClient(timeout=s.model_catalog_timeout_seconds)
        # Tool requests set their own timeout per request (each tool has one).
        app.state.tool_client = httpx.AsyncClient()
        app.state.secret_box = SecretBox(s.secret_encryption_key)
        app.state.model_catalog = ModelCatalog(
            provider_client, s.key_for, ttl_seconds=s.model_catalog_ttl_seconds
        )
        logger.info("API started (env=%s)", s.app_env)
        try:
            yield
        finally:
            await provider_client.aclose()
            await app.state.tool_client.aclose()
            await app.state.db.dispose()

    app = FastAPI(
        title="Voice Platform API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        # CSRF protection for cookie-authenticated, state-changing requests: the browser's Origin
        # (or Referer) must be one of WEB_ORIGINS. Combined with SameSite=Lax cookies.
        path = request.url.path
        needs_origin_check = (
            request.method in _UNSAFE_METHODS
            and path.startswith("/api/")
            and not path.startswith(_CSRF_EXEMPT_PREFIXES)
        )
        if needs_origin_check:
            origin = request.headers.get("origin") or _origin_of(request.headers.get("referer"))
            if origin not in request.app.state.settings.web_origins:
                return JSONResponse(
                    {"detail": "Cross-origin request rejected"},
                    status_code=403,
                    headers={"x-request-id": request_id},
                )
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "Unhandled error", extra={"request_id": request_id, "path": request.url.path}
            )
            response = JSONResponse(
                {"detail": "Internal server error", "request_id": request_id}, status_code=500
            )
        response.headers["x-request-id"] = request_id
        return response

    for module in (health, auth, organizations, users, agents, tools, calls, stats, webhooks):
        app.include_router(module.router)
    return app
