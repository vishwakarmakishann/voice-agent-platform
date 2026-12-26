"""Live model lists from the providers' own APIs, so the dashboard never hard-codes model names.

Lists are filtered by what each provider reports a model can do (live streaming for speech
recognition, text in and text out for language models), never by model name, and cached per
process for `ttl_seconds` so editing an agent does not call the providers on every page view.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

ModelKind = Literal["stt", "llm", "tts"]


@dataclass(frozen=True)
class ModelInfo:
    id: str  # the value an agent definition uses
    label: str
    group: str | None = None  # e.g. a voice's language, for grouping in the dashboard
    languages: tuple[str, ...] = ()  # speech recognition: languages the model transcribes live
    thinking: bool | None = None  # language models: supports thinking options (None: unknown)


@dataclass(frozen=True)
class ModelList:
    models: tuple[ModelInfo, ...]
    language_names: dict[str, str] = field(default_factory=dict)


class CatalogError(Exception):
    """The provider's model list could not be loaded. The message is safe to show."""


# -- parsing (pure, tested against recorded responses) ------------------------------


def parse_deepgram_stt(payload: dict[str, Any]) -> ModelList:
    """One entry per model usable for live calls, with every language it streams in."""
    languages: dict[str, set[str]] = {}
    for entry in payload.get("stt", []):
        if entry.get("streaming"):
            languages.setdefault(entry["canonical_name"], set()).update(entry.get("languages", []))
    return ModelList(
        models=tuple(
            ModelInfo(id=name, label=name, languages=tuple(sorted(codes)))
            for name, codes in sorted(languages.items())
        ),
        language_names=dict(payload.get("languages", {})),
    )


def parse_deepgram_tts(payload: dict[str, Any]) -> ModelList:
    names: dict[str, str] = payload.get("languages", {})
    models = []
    for entry in payload.get("tts", []):
        meta = entry.get("metadata", {})
        details = [meta.get("accent"), *meta.get("tags", [])[:1]]
        display = meta.get("display_name") or entry.get("name") or entry["canonical_name"]
        language = (entry.get("languages") or [None])[0]
        models.append(
            ModelInfo(
                id=entry["canonical_name"],
                label=" · ".join([display, *(d for d in details if d)]),
                group=names.get(language, language) if language else None,
            )
        )
    return ModelList(models=tuple(sorted(models, key=lambda m: (m.group or "", m.label))))


def parse_groq(payload: dict[str, Any]) -> ModelList:
    models = [
        ModelInfo(id=entry["id"], label=entry.get("name") or entry["id"])
        for entry in payload.get("data", [])
        if entry.get("active", True)
        and "text" in entry.get("input_modalities", ["text"])
        and "text" in entry.get("output_modalities", ["text"])
    ]
    return ModelList(models=tuple(sorted(models, key=lambda m: m.id)))


def parse_google(models: list[dict[str, Any]]) -> ModelList:
    parsed = [
        ModelInfo(
            id=entry["name"].removeprefix("models/"),
            label=entry.get("displayName") or entry["name"].removeprefix("models/"),
            thinking=bool(entry.get("thinking", False)),
        )
        for entry in models
        if "generateContent" in entry.get("supportedGenerationMethods", [])
    ]
    return ModelList(models=tuple(sorted(parsed, key=lambda m: m.id)))


# -- fetching ------------------------------------------------------------------------


class ModelCatalog:
    """Fetches and caches model lists. One instance per API process."""

    def __init__(
        self, client: httpx.AsyncClient, keys: Callable[[str], str], ttl_seconds: float
    ) -> None:
        self._client = client
        self._key = keys
        self._ttl = ttl_seconds
        self._cache: dict[tuple[ModelKind, str], tuple[float, ModelList]] = {}
        self._locks: dict[tuple[ModelKind, str], asyncio.Lock] = {}
        self._fetchers: dict[tuple[ModelKind, str], Callable[[], Awaitable[ModelList]]] = {
            ("stt", "deepgram"): self._deepgram(parse_deepgram_stt),
            ("tts", "deepgram"): self._deepgram(parse_deepgram_tts),
            ("llm", "groq"): self._groq,
            ("llm", "google"): self._google,
        }

    def supports(self, kind: ModelKind, provider: str) -> bool:
        return (kind, provider) in self._fetchers

    async def models(self, kind: ModelKind, provider: str) -> ModelList:
        key = (kind, provider)
        cached = self._cache.get(key)
        if cached and time.monotonic() - cached[0] < self._ttl:
            return cached[1]
        # One request per list at a time: concurrent page views share it.
        async with self._locks.setdefault(key, asyncio.Lock()):
            cached = self._cache.get(key)
            if cached and time.monotonic() - cached[0] < self._ttl:
                return cached[1]
            try:
                result = await self._fetchers[key]()
            except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
                raise CatalogError(f"Could not load the model list from {provider}") from exc
            self._cache[key] = (time.monotonic(), result)
            return result

    async def _get(self, url: str, **kwargs: Any) -> Any:
        response = await self._client.get(url, **kwargs)
        response.raise_for_status()
        return response.json()

    def _deepgram(
        self, parse: Callable[[dict[str, Any]], ModelList]
    ) -> Callable[[], Awaitable[ModelList]]:
        async def fetch() -> ModelList:
            payload = await self._get(
                "https://api.deepgram.com/v1/models",
                headers={"Authorization": f"Token {self._key('deepgram')}"},
            )
            return parse(payload)

        return fetch

    async def _groq(self) -> ModelList:
        payload = await self._get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {self._key('groq')}"},
        )
        return parse_groq(payload)

    async def _google(self) -> ModelList:
        models: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:  # the list is paginated
            params = {"pageSize": "1000", **({"pageToken": page_token} if page_token else {})}
            payload = await self._get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params=params,
                headers={"x-goog-api-key": self._key("google")},
            )
            models.extend(payload.get("models", []))
            page_token = payload.get("nextPageToken")
            if not page_token:
                return parse_google(models)
