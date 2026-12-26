"""Tools API: the library, credentials, testing, permissions, isolation and agents using tools."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from tests.conftest import ADMIN_PASSWORD, OTHER_PASSWORD, VIEWER_PASSWORD, AgentRef, login
from tests.factories import agent_definition
from voice_platform.agent_definitions.repository import AgentRepository
from voice_platform.db.engine import Database
from voice_platform.db.models import AgentVersion, Organization, Tool, User
from voice_platform.enums import AgentVersionStatus
from voice_platform.tools.repository import load_call_tools

# A public IP literal: passes the private-network check without DNS; requests never leave the
# test because the API's tool client is replaced with a mock transport.
ORDER_SPEC: dict[str, Any] = {
    "kind": "http",
    "description": "Look up an order",
    "parameters": [{"name": "order_id", "description": "The order number"}],
    "url": "https://8.8.8.8/orders/{order_id}",
    "auth": {"type": "bearer"},
}


async def _create_tool(
    client: httpx.AsyncClient, name: str = "lookup_order", **spec: Any
) -> dict[str, Any]:
    body = {"name": name, "spec": {**ORDER_SPEC, **spec}, "secret": {"token": "s3cret"}}
    if {**ORDER_SPEC, **spec}["auth"]["type"] == "none":
        body.pop("secret")
    res = await client.post("/api/tools", json=body)
    assert res.status_code == 201, res.text
    return dict(res.json())


def _definition(tool_ids: list[str]) -> dict[str, Any]:
    return agent_definition(custom_tools=tool_ids).model_dump(mode="json")


async def test_credentials_are_write_only_and_stored_encrypted(
    app_client: httpx.AsyncClient, users: dict[str, User], clean_db: Database
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    tool = await _create_tool(app_client)
    assert tool["has_secret"] and tool["revision"] == 1
    assert "s3cret" not in json.dumps(tool)
    listed = (await app_client.get("/api/tools")).json()
    assert [t["name"] for t in listed] == ["lookup_order"]
    assert "s3cret" not in json.dumps(listed)
    async with clean_db.session() as session:
        row = await session.get(Tool, uuid.UUID(tool["id"]))
        assert row is not None and row.secret_ciphertext and "s3cret" not in row.secret_ciphertext

    url = f"/api/tools/{tool['id']}"
    no_secret = await app_client.post("/api/tools", json={"name": "other", "spec": ORDER_SPEC})
    assert no_secret.status_code == 422 and "needs credentials" in no_secret.text
    wrong_kind = await app_client.patch(url, json={"secret": {"api_key": "k"}})
    assert wrong_kind.status_code == 422

    # Rotating credentials keeps the revision: published agents pick them up without republishing.
    rotated = await app_client.patch(url, json={"secret": {"token": "new"}})
    assert rotated.status_code == 200 and rotated.json()["revision"] == 1
    # Switching to no authentication removes the stored credentials.
    public = await app_client.patch(url, json={"spec": {**ORDER_SPEC, "auth": {"type": "none"}}})
    assert public.status_code == 200
    assert not public.json()["has_secret"] and public.json()["revision"] == 2


async def test_names_are_unique_and_reserved_names_refused(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    tool = await _create_tool(app_client)
    builtins = (await app_client.get("/api/tools/builtins")).json()
    assert {b["function_name"] for b in builtins} == {"end_call", "get_current_time"}
    for name in ("lookup_order", "end_call"):
        res = await app_client.post(
            "/api/tools", json={"name": name, "spec": ORDER_SPEC, "secret": {"token": "t"}}
        )
        assert res.status_code == 409, name
    assert (
        await app_client.post("/api/tools", json={"name": "bad name", "spec": ORDER_SPEC})
    ).status_code == 422

    # Archiving frees the name and hides the tool from the default list.
    archived = await app_client.patch(f"/api/tools/{tool['id']}", json={"archived": True})
    assert archived.status_code == 200 and archived.json()["archived"]
    assert (await app_client.get("/api/tools")).json() == []
    everything = await app_client.get("/api/tools", params={"include_archived": True})
    assert len(everything.json()) == 1
    await _create_tool(app_client)


async def test_testing_a_tool_runs_the_real_request(
    app_client: httpx.AsyncClient, api_app: FastAPI, users: dict[str, User]
) -> None:
    seen: list[httpx.Request] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"status": "shipped"})

    await api_app.state.tool_client.aclose()
    api_app.state.tool_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    tool = await _create_tool(app_client)
    url = f"/api/tools/{tool['id']}/test"

    res = await app_client.post(url, json={"arguments": {"order_id": "42"}})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ok"] and body["http_status"] == 200 and "shipped" in body["output"]
    assert seen[0].url.path == "/orders/42"
    assert seen[0].headers["authorization"] == "Bearer s3cret"

    missing = (await app_client.post(url, json={"arguments": {}})).json()
    assert not missing["ok"] and "order_id" in missing["output"] and len(seen) == 1


async def test_viewers_read_tools_and_other_organizations_do_not_see_them(
    app_client: httpx.AsyncClient, users: dict[str, User]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    tool = await _create_tool(app_client)
    url = f"/api/tools/{tool['id']}"

    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    assert (await app_client.get(url)).status_code == 200
    assert (await app_client.patch(url, json={"archived": True})).status_code == 403
    assert (await app_client.post(f"{url}/test", json={})).status_code == 403
    assert (
        await app_client.post("/api/tools", json={"name": "x", "spec": ORDER_SPEC})
    ).status_code == 403

    await login(app_client, "outsider@example.com", OTHER_PASSWORD)
    assert (await app_client.get(url)).status_code == 404
    assert (await app_client.patch(url, json={"archived": True})).status_code == 404
    assert (await app_client.get("/api/tools")).json() == []
    # Nor can their agents use it.
    res = await app_client.post(
        "/api/agents", json={"name": "Thief", "definition": _definition([tool["id"]])}
    )
    assert res.status_code == 422


async def test_published_agents_freeze_their_tools(
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    orgs: dict[str, Organization],
    clean_db: Database,
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    tool = await _create_tool(app_client)
    created = await app_client.post(
        "/api/agents", json={"name": "Orders", "definition": _definition([tool["id"]])}
    )
    assert created.status_code == 201, created.text
    agent = created.json()
    published = await app_client.post(f"/api/agents/{agent['id']}/publish", json={"revision": 1})
    assert published.status_code == 200 and published.json()["outdated_tools"] == []

    changed = {**ORDER_SPEC, "description": "Find an order by number"}
    assert (
        await app_client.patch(f"/api/tools/{tool['id']}", json={"spec": changed})
    ).status_code == 200
    detail = (await app_client.get(f"/api/agents/{agent['id']}")).json()
    assert detail["outdated_tools"] == [tool["id"]]

    async with clean_db.session() as session:
        version = await session.scalar(
            select(AgentVersion).where(
                AgentVersion.agent_id == uuid.UUID(agent["id"]),
                AgentVersion.status == AgentVersionStatus.PUBLISHED,
            )
        )
        assert version is not None
        tool_ids = [uuid.UUID(tool["id"])]
        definition = agent_definition(custom_tools=tool_ids)
        frozen = (await load_call_tools(session, orgs["acme"].id, version, definition)).custom
        # The published version still uses the description it was published with...
        assert [t.snapshot.spec.description for t in frozen] == ["Look up an order"]
        assert frozen[0].snapshot.revision == 1 and frozen[0].secret_ciphertext
        # ...while a draft uses the tool as it is now.
        draft_agent = await AgentRepository(session, orgs["acme"].id).create(
            "Draft only", definition, users["admin"].id
        )
        draft_version = await AgentRepository(session, orgs["acme"].id).draft(draft_agent)
        assert draft_version is not None
        current = (
            await load_call_tools(session, orgs["acme"].id, draft_version, definition)
        ).custom
        assert [t.snapshot.spec.description for t in current] == ["Find an order by number"]

    # Publishing again freezes the tool's current revision.
    url = f"/api/agents/{agent['id']}"
    draft = await app_client.put(
        f"{url}/draft", json={"definition": _definition([tool["id"]]), "revision": None}
    )
    republished = await app_client.post(
        f"{url}/publish", json={"revision": draft.json()["revision"]}
    )
    assert republished.status_code == 200 and republished.json()["outdated_tools"] == []


async def test_archived_tools_cannot_be_added_to_agents(
    app_client: httpx.AsyncClient, users: dict[str, User], agents: dict[str, AgentRef]
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    tool = await _create_tool(app_client)
    await app_client.patch(f"/api/tools/{tool['id']}", json={"archived": True})
    res = await app_client.put(
        f"/api/agents/{agents['acme'].id}/draft",
        json={"definition": _definition([tool["id"]]), "revision": None},
    )
    assert res.status_code == 422 and "archived" in res.text.lower()


async def test_built_in_tools_are_customized_per_organization(
    app_client: httpx.AsyncClient,
    users: dict[str, User],
    orgs: dict[str, Organization],
    clean_db: Database,
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    defaults = {b["key"]: b for b in (await app_client.get("/api/tools/builtins")).json()}
    assert defaults["end_call"]["revision"] == 0
    assert defaults["end_call"]["settings"] == {"instructions": None, "end_instructions": None}
    assert defaults["end_call"]["default_end_instructions"]

    definition = agent_definition(tools=["end_call"])
    created = await app_client.post(
        "/api/agents", json={"name": "Hangs up", "definition": definition.model_dump(mode="json")}
    )
    url = f"/api/agents/{created.json()['id']}"
    published = await app_client.post(f"{url}/publish", json={"revision": 1})
    assert published.json()["outdated_builtins"] == []  # the defaults are frozen

    end_call = "/api/tools/builtins/end_call"
    changed = await app_client.put(
        end_call, json={"instructions": " Confirm first. ", "end_instructions": "thank them"}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["revision"] == 1
    assert changed.json()["settings"]["instructions"] == "Confirm first."
    same = await app_client.put(
        end_call, json={"instructions": "Confirm first.", "end_instructions": "thank them"}
    )
    assert same.json()["revision"] == 1  # nothing changed, no new revision
    wrong = await app_client.put(
        "/api/tools/builtins/current_time", json={"end_instructions": "bye"}
    )
    assert wrong.status_code == 422
    assert (await app_client.put("/api/tools/builtins/unknown", json={})).status_code == 422
    assert (await app_client.get(url)).json()["outdated_builtins"] == ["end_call"]

    # Published versions keep their frozen settings; a draft uses the current ones.
    async with clean_db.session() as session:
        version = await session.scalar(
            select(AgentVersion).where(
                AgentVersion.agent_id == uuid.UUID(created.json()["id"]),
                AgentVersion.status == AgentVersionStatus.PUBLISHED,
            )
        )
        assert version is not None
        frozen = await load_call_tools(session, orgs["acme"].id, version, definition)
        assert frozen.builtins["end_call"].end_instructions is None
        draft_agent = await AgentRepository(session, orgs["acme"].id).create(
            "Draft only", definition, users["admin"].id
        )
        draft = await AgentRepository(session, orgs["acme"].id).draft(draft_agent)
        assert draft is not None
        current = await load_call_tools(session, orgs["acme"].id, draft, definition)
        assert current.builtins["end_call"].end_instructions == "thank them"

    # Another organization still sees the defaults; viewers cannot change anything.
    await login(app_client, "outsider@example.com", OTHER_PASSWORD)
    theirs = {b["key"]: b for b in (await app_client.get("/api/tools/builtins")).json()}
    assert theirs["end_call"]["revision"] == 0
    await login(app_client, "viewer@example.com", VIEWER_PASSWORD)
    assert (await app_client.put(end_call, json={})).status_code == 403

    # Resetting to the defaults is a change too.
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    reset = await app_client.put(end_call, json={})
    assert reset.json()["revision"] == 2 and reset.json()["settings"]["instructions"] is None
