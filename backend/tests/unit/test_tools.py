"""HTTP tools: spec validation, secret encryption, and running requests (no network)."""

from __future__ import annotations

import asyncio
import json
import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from livekit.agents import llm
from pydantic import SecretStr, ValidationError

from voice_platform.agent.custom_tools import ToolRun, build_custom_tools
from voice_platform.tools.arguments import ToolOutcome
from voice_platform.tools.http import run_http
from voice_platform.tools.repository import CallTool, ToolSnapshot
from voice_platform.tools.runtime import ToolRuntime
from voice_platform.tools.secrets import SecretBox, SecretsUnavailable
from voice_platform.tools.spec import DatabaseToolSpec, HttpToolSpec, ToolSecret, parse_spec

ORDER_TOOL: dict[str, Any] = {
    "kind": "http",
    "description": "Look up an order",
    "parameters": [
        {"name": "order_id", "description": "The order number"},
        {"name": "verbose", "type": "boolean", "description": "More detail", "required": False},
        {"name": "status", "description": "Filter", "required": False, "enum": ["open", "done"]},
    ],
    "url": "https://8.8.8.8/orders/{order_id}",
    "query": [{"name": "detail", "value": "{verbose}"}, {"name": "source", "value": "voice"}],
}


def spec(**overrides: Any) -> HttpToolSpec:
    return HttpToolSpec.model_validate({**ORDER_TOOL, **overrides})


# -- spec -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"url": "https://8.8.8.8/orders/{missing}"}, "Unknown placeholders"),
        ({"url": "https://{order_id}.example.com/x"}, "only allowed in the URL path"),
        ({"url": "https://8.8.8.8/orders?id=1"}, "query section"),
        ({"url": "ftp://8.8.8.8/x"}, "http:// or https://"),
        ({"body": "json"}, "GET request cannot have a JSON body"),
        ({"headers": [{"name": "Authorization", "value": "x"}]}, "authentication section"),
        ({"headers": [{"name": "X-A", "value": "a\r\nb"}]}, "line breaks"),
        ({"auth": {"type": "api_key_header"}}, "valid header name"),
        (
            {"parameters": [{"name": "n", "type": "integer", "description": "d", "enum": ["1"]}]},
            "only supported for text",
        ),
    ],
)
def test_spec_rejects_what_cannot_work(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        spec(**overrides)


def test_parameters_schema_is_what_the_model_sees() -> None:
    assert spec().parameters_schema() == {
        "type": "object",
        "properties": {
            "order_id": {"type": "string", "description": "The order number"},
            "verbose": {"type": "boolean", "description": "More detail"},
            "status": {"type": "string", "description": "Filter", "enum": ["open", "done"]},
        },
        "required": ["order_id"],
        "additionalProperties": False,
    }


def test_secret_must_match_the_authentication() -> None:
    ToolSecret(token="t").check_for(spec(auth={"type": "bearer"}))
    ToolSecret(username="u", password="p").check_for(spec(auth={"type": "basic"}))
    with pytest.raises(ValueError, match="are: password, username"):
        ToolSecret(username="u").check_for(spec(auth={"type": "basic"}))
    with pytest.raises(ValueError, match="are: nothing"):
        ToolSecret(token="t").check_for(spec())
    ToolSecret(password="p").check_for(database_spec())


# -- database tool spec ---------------------------------------------------------------

STOCK_TOOL: dict[str, Any] = {
    "kind": "database",
    "description": "Check stock",
    "parameters": [
        {"name": "product", "description": "Product name or SKU"},
        {"name": "warehouse", "description": "Warehouse", "required": False},
    ],
    "connection": {"host": "db.example.com", "database": "shop", "username": "reader"},
    "query": (
        "SELECT name, quantity FROM inventory\n"
        "WHERE name ILIKE '%' || {product} || '%' -- {not_a_placeholder}\n"
        "  AND ({warehouse} IS NULL OR warehouse = {warehouse})\n"
        "  AND note <> '{\"json\": 1}' AND tag <> $tag${product}$tag$;"
    ),
}


def database_spec(**overrides: Any) -> DatabaseToolSpec:
    return DatabaseToolSpec.model_validate({**STOCK_TOOL, **overrides})


def test_database_queries_bind_parameters_and_ignore_quoted_text() -> None:
    sql, order = database_spec().compiled()
    assert order == ("product", "warehouse")
    assert "ILIKE '%' || $1 || '%'" in sql and "($2 IS NULL OR warehouse = $2)" in sql
    # Text inside literals, comments and dollar quotes is left alone; the trailing ; is dropped.
    assert "-- {not_a_placeholder}" in sql and "$tag${product}$tag$" in sql
    assert "'{\"json\": 1}'" in sql and not sql.endswith(";")


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("SELECT 1 FROM t WHERE name = '{product}'", "inside quotes"),
        ("DELETE FROM t WHERE name = {product}", "allow it to change data"),
        ("SELECT {product}; DROP TABLE t", "single statement"),
        ("SELECT {product}, {other}", "Unknown placeholder: {other}"),
        ("SELECT 1", "not used in the query: product"),
        ("SELECT {product} WHERE id = $1", r"instead of \$1"),
    ],
)
def test_database_queries_that_cannot_work_are_refused(query: str, message: str) -> None:
    parameters = [{"name": "product", "description": "Product"}]
    with pytest.raises(ValidationError, match=message):
        database_spec(query=query, parameters=parameters)


def test_only_tools_allowed_to_change_data_may_write() -> None:
    insert = "INSERT INTO requests (product) VALUES ({product}) RETURNING id"
    parameters = [{"name": "product", "description": "Product"}]
    with pytest.raises(ValidationError, match="allow it to change data"):
        database_spec(query=insert, parameters=parameters)
    assert database_spec(query=insert, parameters=parameters, access="write").access == "write"
    with pytest.raises(ValidationError, match="one SELECT, WITH, INSERT"):
        database_spec(query="DROP TABLE x -- {product}", parameters=parameters, access="write")


def test_specs_are_told_apart_by_kind() -> None:
    assert isinstance(parse_spec(STOCK_TOOL), DatabaseToolSpec)
    assert isinstance(parse_spec(ORDER_TOOL), HttpToolSpec)
    with pytest.raises(ValidationError):
        parse_spec({**ORDER_TOOL, "kind": "ftp"})


# -- secrets ------------------------------------------------------------------------


def test_secrets_round_trip_and_survive_key_rotation() -> None:
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    stored = SecretBox(SecretStr(old)).encrypt(ToolSecret(token="abc"))
    assert "abc" not in stored
    rotated = SecretBox(SecretStr(f"{new},{old}"))  # new key first, old one still decrypts
    assert rotated.decrypt(stored) == ToolSecret(token="abc")
    with pytest.raises(SecretsUnavailable, match="cannot be decrypted"):
        SecretBox(SecretStr(new)).decrypt(stored)
    with pytest.raises(SecretsUnavailable, match="not set"):
        SecretBox(None).encrypt(ToolSecret(token="abc"))
    with pytest.raises(ValueError, match="Fernet keys"):
        SecretBox(SecretStr("not-a-key"))


# -- running requests ---------------------------------------------------------------


async def run(
    tool: HttpToolSpec,
    arguments: dict[str, Any],
    handler: Any,
    *,
    secret: ToolSecret | None = None,
    allow_private: bool = False,
    max_bytes: int = 1_000_000,
) -> tuple[ToolOutcome, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        response: httpx.Response = handler(request)
        return response

    async with httpx.AsyncClient(transport=httpx.MockTransport(record)) as client:
        outcome = await run_http(
            tool,
            secret,
            arguments,
            client=client,
            allow_private_networks=allow_private,
            max_response_bytes=max_bytes,
        )
    return outcome, seen


async def test_arguments_fill_the_path_query_and_json_body() -> None:
    ok = lambda request: httpx.Response(200, json={"state": "shipped"})  # noqa: E731
    outcome, seen = await run(spec(), {"order_id": "A/1 2", "verbose": True}, ok)
    assert outcome.ok and outcome.http_status == 200 and outcome.output == '{"state":"shipped"}'
    assert seen[0].url.raw_path == b"/orders/A%2F1%202?detail=true&source=voice"

    post = spec(method="POST", body="json", query=[])
    _, seen = await run(post, {"order_id": "7", "status": "open"}, ok)
    assert seen[0].url.path == "/orders/7"
    assert json.loads(seen[0].content) == {"status": "open"}  # order_id went into the path

    without_optional, seen = await run(spec(), {"order_id": "7"}, ok)
    assert without_optional.ok and str(seen[0].url.query, "ascii") == "source=voice"


@pytest.mark.parametrize(
    ("auth", "secret", "header", "value"),
    [
        ({"type": "bearer"}, ToolSecret(token="t0k"), "authorization", "Bearer t0k"),
        (
            {"type": "api_key_header", "header_name": "X-API-Key"},
            ToolSecret(api_key="k3y"),
            "x-api-key",
            "k3y",
        ),
        ({"type": "basic"}, ToolSecret(username="u", password="p"), "authorization", "Basic dTpw"),
    ],
)
async def test_credentials_are_sent_as_configured(
    auth: dict[str, Any], secret: ToolSecret, header: str, value: str
) -> None:
    _, seen = await run(
        spec(auth=auth), {"order_id": "1"}, lambda r: httpx.Response(204), secret=secret
    )
    assert seen[0].headers[header] == value


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "Missing required argument: order_id"),
        ({"order_id": 5}, "order_id must be a string"),
        ({"order_id": "1", "verbose": 1}, "verbose must be a boolean"),
        ({"order_id": "1", "status": "lost"}, "status must be one of: open, done"),
        ({"order_id": "1", "extra": "x"}, "Unknown arguments: extra"),
    ],
)
async def test_invalid_arguments_go_back_to_the_model(
    arguments: dict[str, Any], message: str
) -> None:
    outcome, seen = await run(spec(), arguments, lambda r: httpx.Response(200))
    assert not outcome.ok and outcome.output == message and seen == []


async def test_response_handling() -> None:
    body = {"data": {"items": [{"name": "Lamp"}]}, "noise": "x" * 5000}
    ok = lambda request: httpx.Response(200, json=body)  # noqa: E731
    picked, _ = await run(spec(response={"path": "data.items.0.name"}), {"order_id": "1"}, ok)
    assert picked.output == "Lamp"
    missing, _ = await run(spec(response={"path": "data.nope"}), {"order_id": "1"}, ok)
    assert missing.output == "The response has no field data.nope"
    clipped, _ = await run(spec(response={"max_chars": 100}), {"order_id": "1"}, ok)
    assert clipped.output.endswith("…(truncated)") and len(clipped.output) < 120
    capped, _ = await run(spec(), {"order_id": "1"}, ok, max_bytes=1_000)
    assert len(capped.output) <= 2_000  # never more than the size cap was read


async def test_failures_are_explained_to_the_model() -> None:
    error, _ = await run(spec(), {"order_id": "1"}, lambda r: httpx.Response(404, text="nope"))
    assert not error.ok and error.output == "The request failed with HTTP 404: nope"
    moved, _ = await run(
        spec(), {"order_id": "1"}, lambda r: httpx.Response(302, headers={"location": "/x"})
    )
    assert not moved.ok and "redirected" in moved.output

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    timed_out, _ = await run(spec(timeout_seconds=2), {"order_id": "1"}, slow)
    assert timed_out.output == "The request timed out after 2 seconds"


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "[::1]"])
async def test_private_addresses_are_refused_unless_allowed(host: str) -> None:
    tool = spec(url=f"http://{host}/orders/{{order_id}}")
    refused, seen = await run(tool, {"order_id": "1"}, lambda r: httpx.Response(200))
    assert not refused.ok and "private or internal" in refused.output and seen == []
    allowed, seen = await run(
        tool, {"order_id": "1"}, lambda r: httpx.Response(200), allow_private=True
    )
    assert allowed.ok and len(seen) == 1


# -- worker -------------------------------------------------------------------------


async def test_worker_offers_each_tool_with_its_schema() -> None:
    box = SecretBox(SecretStr(Fernet.generate_key().decode()))
    tool = CallTool(
        ToolSnapshot(uuid.uuid4(), "lookup_order", 3, spec()),
        box.encrypt(ToolSecret(token="t")),
    )
    unreadable = CallTool(ToolSnapshot(uuid.uuid4(), "broken", 1, spec()), "not-a-ciphertext")
    async with httpx.AsyncClient() as client:
        runtime = ToolRuntime(
            http_client=client, allow_private_networks=False, max_response_bytes=1_000_000
        )
        built = build_custom_tools(
            [tool, unreadable], secrets=box, runtime=runtime, runs={}, filler_delay=0.4
        )
    assert all(isinstance(t, llm.RawFunctionTool) for t in built)
    infos = [t.info for t in built if isinstance(t, llm.RawFunctionTool)]
    assert [i.name for i in infos] == ["lookup_order", "broken"]
    assert infos[0].raw_schema == {
        "name": "lookup_order",
        "description": "Look up an order",
        "parameters": spec().parameters_schema(),
    }


@pytest.mark.parametrize(("server_delay", "spoken"), [(0.0, []), (0.3, ["One moment."])])
async def test_the_filler_is_spoken_only_while_a_tool_is_slow(
    server_delay: float, spoken: list[str]
) -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(server_delay)
        return httpx.Response(200, json={"state": "shipped"})

    said: list[str] = []
    session = SimpleNamespace(say=lambda text, **_: said.append(text))
    context = SimpleNamespace(session=session, function_call=SimpleNamespace(call_id="c1"))
    snapshot = ToolSnapshot(uuid.uuid4(), "lookup_order", 1, spec(filler_message="One moment."))
    runs: dict[str, ToolRun] = {}
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        runtime = ToolRuntime(
            http_client=client, allow_private_networks=False, max_response_bytes=1_000_000
        )
        (tool,) = build_custom_tools(
            [CallTool(snapshot, None)],
            secrets=SecretBox(None),
            runtime=runtime,
            runs=runs,
            filler_delay=0.1,
        )
        assert isinstance(tool, llm.RawFunctionTool)
        output = await tool({"order_id": "7"}, context)
    assert output == '{"state":"shipped"}' and said == spoken and "c1" in runs
