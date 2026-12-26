"""Agents API: drafts, publishing, versions, permissions, isolation and calling an agent."""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import ADMIN_PASSWORD, OTHER_PASSWORD, VIEWER_PASSWORD, AgentRef, login
from tests.factories import agent_definition
from voice_platform.db.models import User
from voice_platform.providers.catalog import ModelCatalog


def _definition(**overrides: Any) -> dict[str, Any]:
    return agent_definition(**overrides).model_dump(mode="json")


def _dispatched_version(token: str) -> str:
    payload = token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return str(json.loads(claims["roomConfig"]["agents"][0]["metadata"])["agent_version_id"])


async def _create(client: httpx.AsyncClient, name: str = "Sales", **overrides: Any) -> dict:
    res = await client.post(
        "/api/agents", json={"name": name, "definition": _definition(**overrides)}
    )
    assert res.status_code == 201, res.text
    return res.json()


@pytest.mark.usefixtures("agent_online")
async def test_an_agent_takes_calls_only_once_published(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    agent = await _create(app_client, greeting="Hello from the draft")
    assert agent["published"] is None and agent["draft"]["revision"] == 1

    call = {"agent_id": agent["id"]}
    unpublished = await app_client.post("/api/calls", json=call)
    assert unpublished.status_code == 409 and "Publish" in unpublished.json()["detail"]
    test_call = await app_client.post("/api/calls", json={**call, "draft": True})
    assert test_call.status_code == 201

    published = await app_client.post(
        f"/api/agents/{agent['id']}/publish", json={"revision": 1, "notes": "  First version "}
    )
    assert published.status_code == 200
    body = published.json()
    assert body["draft"] is None and body["published_version_number"] == 1
    assert body["published"]["notes"] == "First version"
    assert body["published"]["published_by"] == "admin@example.com"
    assert body["published"]["definition"]["greeting"] == "Hello from the draft"

    live = await app_client.post("/api/calls", json=call)
    assert live.status_code == 201
    # The test call ran the draft, which is now version 1; both dispatch that version.
    assert _dispatched_version(live.json()["token"]) == _dispatched_version(
        test_call.json()["token"]
    )


async def test_drafts_detect_concurrent_edits(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    agent = await _create(app_client)
    url = f"/api/agents/{agent['id']}"
    edit = {"definition": _definition(greeting="Hi"), "revision": 1}
    saved = await app_client.put(f"{url}/draft", json=edit)
    assert saved.status_code == 200 and saved.json()["revision"] == 2
    stale = await app_client.put(f"{url}/draft", json=edit)  # still based on revision 1
    assert stale.status_code == 409 and "Someone else" in stale.json()["detail"]
    assert (await app_client.post(f"{url}/publish", json={"revision": 1})).status_code == 409
    assert (await app_client.delete(f"{url}/draft", params={"revision": 1})).status_code == 409
    assert (await app_client.delete(f"{url}/draft", params={"revision": 2})).status_code == 204
    assert (await app_client.get(url)).json()["has_draft"] is False


async def test_versions_are_immutable_and_can_be_restored(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    agent = await _create(app_client, greeting="One")
    url = f"/api/agents/{agent['id']}"
    await app_client.post(f"{url}/publish", json={"revision": 1})
    new_draft = {"definition": _definition(greeting="Two"), "revision": None}
    draft = (await app_client.put(f"{url}/draft", json=new_draft)).json()
    await app_client.post(f"{url}/publish", json={"revision": draft["revision"]})

    versions = (await app_client.get(f"{url}/versions")).json()
    assert [v["version_number"] for v in versions] == [2, 1]
    first = (await app_client.get(f"{url}/versions/1")).json()
    assert first["definition"]["greeting"] == "One"
    assert (await app_client.get(f"{url}/versions/9")).status_code == 404

    restored = await app_client.post(f"{url}/versions/1/restore", json={"revision": None})
    assert restored.status_code == 200 and restored.json()["definition"]["greeting"] == "One"
    detail = (await app_client.get(url)).json()
    assert detail["published_version_number"] == 2  # restoring only prepares a draft
    assert detail["published"]["definition"]["greeting"] == "Two"


@pytest.mark.usefixtures("agent_online")
async def test_viewers_read_agents_but_cannot_change_or_test_them(
    app_client: httpx.AsyncClient, users: dict[str, User], agents: dict[str, AgentRef]
) -> None:
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    acme = agents["acme"].id
    assert [a["name"] for a in (await app_client.get("/api/agents")).json()] == ["Support"]
    assert (await app_client.get(f"/api/agents/{acme}")).status_code == 200
    create = {"name": "Mine", "definition": _definition()}
    assert (await app_client.post("/api/agents", json=create)).status_code == 403
    edit = {"definition": _definition(), "revision": None}
    assert (await app_client.put(f"/api/agents/{acme}/draft", json=edit)).status_code == 403
    assert (
        await app_client.patch(f"/api/agents/{acme}", json={"archived": True})
    ).status_code == 403
    draft_call = await app_client.post("/api/calls", json={"agent_id": str(acme), "draft": True})
    assert draft_call.status_code == 403
    assert (await app_client.post("/api/calls", json={"agent_id": str(acme)})).status_code == 201


@pytest.mark.usefixtures("agent_online")
async def test_agents_of_another_organization_do_not_exist(
    app_client: httpx.AsyncClient, users: dict[str, User], agents: dict[str, AgentRef]
) -> None:
    await login(app_client, "outsider@example.com", OTHER_PASSWORD)  # owner of globex
    acme = agents["acme"].id
    assert [a["id"] for a in (await app_client.get("/api/agents")).json()] == [
        str(agents["globex"].id)
    ]
    assert (await app_client.get(f"/api/agents/{acme}")).status_code == 404
    assert (await app_client.get(f"/api/agents/{acme}/versions/1")).status_code == 404
    assert (await app_client.post("/api/calls", json={"agent_id": str(acme)})).status_code == 404


@pytest.mark.usefixtures("agent_online")
async def test_names_are_unique_and_archived_agents_take_no_calls(
    app_client: httpx.AsyncClient, users: dict[str, User], agents: dict[str, AgentRef]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    duplicate = {"name": "  support ", "definition": _definition()}
    assert (await app_client.post("/api/agents", json=duplicate)).status_code == 409
    url = f"/api/agents/{agents['acme'].id}"
    assert (await app_client.patch(url, json={"archived": True})).json()["archived"] is True
    assert (await app_client.get("/api/agents")).json() == []
    archived = (await app_client.get("/api/agents", params={"include_archived": True})).json()
    assert [a["name"] for a in archived] == ["Support"]
    call = {"agent_id": str(agents["acme"].id)}
    assert (await app_client.post("/api/calls", json=call)).status_code == 404
    # The name is free again while archived; unarchiving would then clash.
    await _create(app_client, name="Support")
    assert (await app_client.patch(url, json={"archived": False})).status_code == 409


async def test_only_providers_with_a_key_can_be_used(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    providers = (await app_client.get("/api/providers")).json()
    assert providers == {
        "stt": ["deepgram"],
        "llm": ["groq"],
        "tts": ["deepgram"],
        "livekit_cloud_inference": False,
    }
    adaptive = _definition(turn_handling={"interruption_mode": "adaptive"})
    refused = await app_client.post("/api/agents", json={"name": "Cloud", "definition": adaptive})
    assert refused.status_code == 422 and "LiveKit Cloud" in refused.json()["detail"]
    gemini = _definition(llm=[{"provider": "google", "model": "gemini-2.5-flash"}])
    res = await app_client.post("/api/agents", json={"name": "Gemini", "definition": gemini})
    assert res.status_code == 422 and "google" in res.json()["detail"]
    invalid = {**_definition(), "tools": ["current_time"]}  # no timezone
    assert (
        await app_client.post("/api/agents", json={"name": "X", "definition": invalid})
    ).status_code == 422


async def test_unknown_agent_or_missing_draft(
    app_client: httpx.AsyncClient, users: dict[str, User], agents: dict[str, AgentRef]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    assert (await app_client.get(f"/api/agents/{uuid.uuid4()}")).status_code == 404
    no_draft = await app_client.post(
        "/api/calls", json={"agent_id": str(agents["acme"].id), "draft": True}
    )
    assert no_draft.status_code == 409


async def test_model_lists_come_from_the_provider(
    api_app: FastAPI, app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    payload = {
        "data": [
            {
                "id": "m-text",
                "active": True,
                "input_modalities": ["text"],
                "output_modalities": ["text"],
            },
            {
                "id": "m-audio",
                "active": True,
                "input_modalities": ["audio"],
                "output_modalities": ["transcription"],
            },
        ]
    }
    responses = iter([httpx.Response(200, json=payload), httpx.Response(503)])
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(responses)))
    api_app.state.model_catalog = ModelCatalog(client, keys=lambda p: "key", ttl_seconds=0)

    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    listed = await app_client.get("/api/providers/llm/groq/models")
    assert listed.status_code == 200
    assert [m["id"] for m in listed.json()["models"]] == ["m-text"]
    failed = await app_client.get("/api/providers/llm/groq/models")  # the provider is down
    assert failed.status_code == 502 and "groq" in failed.json()["detail"]
    # Providers without a key, and kinds a provider does not offer, do not exist.
    assert (await app_client.get("/api/providers/llm/google/models")).status_code == 404
    assert (await app_client.get("/api/providers/stt/groq/models")).status_code == 404
    await client.aclose()
