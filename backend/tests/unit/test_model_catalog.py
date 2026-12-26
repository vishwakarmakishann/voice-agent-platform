"""Model lists: parsing recorded provider responses, and fetching with caching (no network)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from voice_platform.providers.catalog import (
    CatalogError,
    ModelCatalog,
    parse_deepgram_stt,
    parse_deepgram_tts,
    parse_google,
    parse_groq,
)

# Trimmed from real responses (field names and shapes as the providers return them).
DEEPGRAM: dict[str, Any] = {
    "stt": [
        {"canonical_name": "nova-3-general", "streaming": True, "languages": ["en", "en-US"]},
        {"canonical_name": "nova-3-general", "streaming": True, "languages": ["hi"]},
        {"canonical_name": "nova-3-general", "streaming": False, "languages": ["fr"]},
        {"canonical_name": "batch-only", "streaming": False, "languages": ["en"]},
    ],
    "tts": [
        {
            "name": "andromeda",
            "canonical_name": "aura-2-andromeda-en",
            "languages": ["en", "en-US"],
            "metadata": {
                "display_name": "Andromeda",
                "accent": "American",
                "tags": ["feminine", "casual"],
            },
        },
        {
            "name": "agathe",
            "canonical_name": "aura-2-agathe-fr",
            "languages": ["fr"],
            "metadata": {"display_name": "Agathe", "accent": "French", "tags": ["feminine"]},
        },
    ],
    "languages": {"en": "English", "hi": "Hindi", "fr": "French"},
}
GROQ: dict[str, Any] = {
    "data": [
        {
            "id": "openai/gpt-oss-120b",
            "active": True,
            "input_modalities": ["text"],
            "output_modalities": ["text"],
        },
        {
            "id": "whisper-large-v3",
            "active": True,
            "input_modalities": ["audio"],
            "output_modalities": ["transcription"],
        },
        {
            "id": "orpheus",
            "active": True,
            "input_modalities": ["text"],
            "output_modalities": ["speech"],
        },
        {
            "id": "retired",
            "active": False,
            "input_modalities": ["text"],
            "output_modalities": ["text"],
        },
    ]
}
GOOGLE_PAGE_1: dict[str, Any] = {
    "models": [
        {
            "name": "models/gemini-2.5-flash",
            "displayName": "Gemini 2.5 Flash",
            "supportedGenerationMethods": ["generateContent", "countTokens"],
            "thinking": True,
        },
        {"name": "models/text-embedding", "supportedGenerationMethods": ["embedContent"]},
    ],
    "nextPageToken": "page-2",
}
GOOGLE_PAGE_2: dict[str, Any] = {
    "models": [
        {
            "name": "models/gemini-flash-tts",
            "displayName": "Flash TTS",
            "supportedGenerationMethods": ["generateContent"],
        }
    ]
}


def test_deepgram_stt_lists_streaming_models_with_all_their_languages() -> None:
    result = parse_deepgram_stt(DEEPGRAM)
    assert [(m.id, m.languages) for m in result.models] == [
        ("nova-3-general", ("en", "en-US", "hi"))
    ]
    assert result.language_names["hi"] == "Hindi"


def test_deepgram_voices_are_labelled_and_grouped_by_language() -> None:
    voices = {m.id: (m.label, m.group) for m in parse_deepgram_tts(DEEPGRAM).models}
    assert voices == {
        "aura-2-andromeda-en": ("Andromeda · American · feminine", "English"),
        "aura-2-agathe-fr": ("Agathe · French · feminine", "French"),
    }


def test_groq_keeps_active_text_to_text_models() -> None:
    assert [m.id for m in parse_groq(GROQ).models] == ["openai/gpt-oss-120b"]


def test_google_keeps_content_generation_models_with_their_thinking_support() -> None:
    models = parse_google(GOOGLE_PAGE_1["models"]).models
    assert [(m.id, m.label, m.thinking) for m in models] == [
        ("gemini-2.5-flash", "Gemini 2.5 Flash", True)
    ]


def _catalog(handler: Any, ttl: float = 900) -> tuple[ModelCatalog, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(record))
    return ModelCatalog(client, keys=lambda provider: f"{provider}-key", ttl_seconds=ttl), seen


async def test_lists_are_cached_and_concurrent_requests_share_one_fetch() -> None:
    catalog, seen = _catalog(lambda request: httpx.Response(200, json=GROQ))
    first, second = await asyncio.gather(
        catalog.models("llm", "groq"), catalog.models("llm", "groq")
    )
    await catalog.models("llm", "groq")
    assert first == second and len(seen) == 1
    assert seen[0].headers["authorization"] == "Bearer groq-key"


async def test_an_expired_list_is_fetched_again() -> None:
    catalog, seen = _catalog(lambda request: httpx.Response(200, json=DEEPGRAM), ttl=0)
    await catalog.models("tts", "deepgram")
    await catalog.models("tts", "deepgram")
    assert len(seen) == 2 and seen[0].headers["authorization"] == "Token deepgram-key"


async def test_google_pages_are_followed() -> None:
    def pages(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "google-key"
        return httpx.Response(
            200, json=GOOGLE_PAGE_2 if request.url.params.get("pageToken") else GOOGLE_PAGE_1
        )

    catalog, seen = _catalog(pages)
    result = await catalog.models("llm", "google")
    assert [m.id for m in result.models] == ["gemini-2.5-flash", "gemini-flash-tts"] and len(
        seen
    ) == 2


async def test_provider_failures_become_a_catalog_error() -> None:
    catalog, _ = _catalog(lambda request: httpx.Response(401, json={"error": "bad key"}))
    with pytest.raises(CatalogError, match="groq"):
        await catalog.models("llm", "groq")
    assert catalog.supports("stt", "deepgram") and not catalog.supports("stt", "groq")
