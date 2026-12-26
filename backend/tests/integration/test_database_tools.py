"""Database tools against a real Postgres: bound parameters, read-only queries, limits, errors."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from tests.conftest import ADMIN_PASSWORD, login
from voice_platform.config import ApiSettings
from voice_platform.db.engine import Database
from voice_platform.db.models import User
from voice_platform.tools.database import DatabaseConnections, run_database
from voice_platform.tools.spec import DatabaseToolSpec, ToolSecret

READER_PASSWORD = "reader-password-123"


@pytest.fixture
async def reader(db: Database) -> AsyncIterator[str]:
    """A login that can only read one table, like the one a tool should be given."""
    role = f"tool_reader_{uuid.uuid4().hex[:8]}"
    async with db.session() as session:
        for statement in (
            "DROP SCHEMA IF EXISTS tool_demo CASCADE",
            "CREATE SCHEMA tool_demo",
            "CREATE TABLE tool_demo.stock (sku text PRIMARY KEY, name text, quantity int)",
            "INSERT INTO tool_demo.stock VALUES ('LMP-1', 'Desk lamp', 4), ('LMP-2', 'Floor lamp',"
            " 0), ('CHR-1', 'Office chair', 12)",
            "CREATE SEQUENCE tool_demo.counter",
            f"CREATE ROLE {role} LOGIN PASSWORD '{READER_PASSWORD}'",
            f"GRANT USAGE ON SCHEMA tool_demo TO {role}",
            f"GRANT SELECT ON tool_demo.stock TO {role}",
            f"GRANT USAGE ON SEQUENCE tool_demo.counter TO {role}",
        ):
            await session.execute(text(statement))
    yield role
    async with db.session() as session:
        await session.execute(text("DROP SCHEMA tool_demo CASCADE"))
        await session.execute(text(f"DROP ROLE {role}"))


def _spec(settings: ApiSettings, username: str, query: str, **overrides: Any) -> DatabaseToolSpec:
    url = make_url(settings.sqlalchemy_url)
    return DatabaseToolSpec.model_validate(
        {
            "kind": "database",
            "description": "Check stock",
            "parameters": [{"name": "product", "description": "Product name or SKU"}],
            "connection": {
                "host": url.host,
                "port": url.port,
                "database": url.database,
                "username": username,
                "ssl": "disable",
            },
            "query": query,
            **overrides,
        }
    )


STOCK_QUERY = (
    "SELECT sku, name, quantity FROM tool_demo.stock"
    " WHERE name ILIKE '%' || {product} || '%' OR sku = upper({product}) ORDER BY sku"
)


async def _run(
    spec: DatabaseToolSpec, product: str, *, password: str = READER_PASSWORD, private: bool = True
) -> tuple[str, bool]:
    connections = DatabaseConnections(allow_private_networks=private)
    try:
        outcome = await run_database(
            spec,
            ToolSecret(password=password),
            {"product": product},
            connections=connections,
        )
    finally:
        await connections.aclose()
    return outcome.output, outcome.ok


async def test_values_are_bound_never_run_as_sql(settings: ApiSettings, reader: str) -> None:
    output, ok = await _run(_spec(settings, reader, STOCK_QUERY), "lamp")
    assert ok and output == (
        '[{"sku": "LMP-1", "name": "Desk lamp", "quantity": 4},'
        ' {"sku": "LMP-2", "name": "Floor lamp", "quantity": 0}]'
    )
    injected, ok = await _run(_spec(settings, reader, STOCK_QUERY), "x' OR '1'='1")
    assert ok and injected == "No rows matched."


async def test_results_are_limited(settings: ApiSettings, reader: str) -> None:
    output, ok = await _run(_spec(settings, reader, STOCK_QUERY, max_rows=1), "lamp")
    assert ok and output.endswith("(Only the first 1 rows are shown.)") and "LMP-2" not in output


async def test_queries_run_read_only(settings: ApiSettings, reader: str) -> None:
    query = "SELECT nextval('tool_demo.counter'), {product} AS product"
    output, ok = await _run(_spec(settings, reader, query), "x")
    assert not ok and "read-only transaction" in output


async def test_write_tools_change_data_and_report_function_errors(
    settings: ApiSettings, reader: str, db: Database
) -> None:
    async with db.session() as session:
        await session.execute(
            text(
                "CREATE FUNCTION tool_demo.take(p_sku text) RETURNS integer LANGUAGE plpgsql AS $$"
                " DECLARE left_over integer; BEGIN"
                " UPDATE tool_demo.stock SET quantity = quantity - 1"
                " WHERE sku = p_sku AND quantity > 0 RETURNING quantity INTO left_over;"
                " IF NOT FOUND THEN RAISE EXCEPTION 'Nothing left of %', p_sku; END IF;"
                " RETURN left_over; END $$"
            )
        )
        await session.execute(text(f"GRANT UPDATE ON tool_demo.stock TO {reader}"))
    query = "SELECT tool_demo.take({product}) AS left_over"
    read_only, ok = await _run(_spec(settings, reader, query), "LMP-1")
    assert not ok and "read-only transaction" in read_only
    taken, ok = await _run(_spec(settings, reader, query, access="write"), "LMP-1")
    assert ok and taken == '[{"left_over": 3}]'
    # An error raised on purpose by a database function reaches the model as written.
    empty, ok = await _run(_spec(settings, reader, query, access="write"), "LMP-2")
    assert not ok and empty == "Nothing left of LMP-2"


async def test_slow_queries_are_stopped(settings: ApiSettings, reader: str) -> None:
    query = "SELECT pg_sleep(5), {product} AS product"
    output, ok = await _run(_spec(settings, reader, query, timeout_seconds=0.5), "x")
    assert not ok and output == "The query took longer than 0.5 seconds"


async def test_connection_problems_are_explained(settings: ApiSettings, reader: str) -> None:
    spec = _spec(settings, reader, STOCK_QUERY)
    wrong, ok = await _run(spec, "lamp", password="wrong-password")
    assert not ok and wrong == "The database refused the tool's login"
    private, ok = await _run(spec, "lamp", private=False)
    assert not ok and "private or internal" in private


async def test_the_api_tests_database_tools_with_the_same_safety_rules(
    app_client: httpx.AsyncClient, settings: ApiSettings, users: dict[str, User], reader: str
) -> None:
    await login(app_client, "admin@example.com", ADMIN_PASSWORD)
    spec = _spec(settings, reader, STOCK_QUERY).model_dump(mode="json")
    no_password = await app_client.post("/api/tools", json={"name": "stock", "spec": spec})
    assert no_password.status_code == 422
    created = await app_client.post(
        "/api/tools",
        json={"name": "stock", "spec": spec, "secret": {"password": READER_PASSWORD}},
    )
    assert created.status_code == 201, created.text
    url = f"/api/tools/{created.json()['id']}"
    as_http = {**spec, "kind": "http", "url": "https://example.com/x"}
    assert (await app_client.patch(url, json={"spec": as_http})).status_code == 422
    # The test settings keep private networks closed, as in production.
    result = (await app_client.post(f"{url}/test", json={"arguments": {"product": "lamp"}})).json()
    assert not result["ok"] and "private or internal" in result["output"]
