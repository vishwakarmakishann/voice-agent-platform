"""The demo store end to end: database, login, tools and agent, driven through the tools exactly
as a call runs them."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.engine import make_url

from tests.conftest import AgentRef
from voice_platform.agent_definitions.definition import AgentDefinition
from voice_platform.config import ApiSettings
from voice_platform.db.engine import Database
from voice_platform.db.models import Agent, AgentVersion, Organization, Tool, User
from voice_platform.demo.inventory import AGENT_NAME, AGENT_ROLE, DATABASE, OWNER_ROLE, set_up
from voice_platform.tools.runtime import ToolRuntime
from voice_platform.tools.secrets import SecretBox
from voice_platform.tools.spec import parse_spec


@pytest.fixture
async def store(
    settings: ApiSettings,
    clean_db: Database,
    orgs: dict[str, Organization],
    users: dict[str, User],
    agents: dict[str, AgentRef],
) -> AsyncIterator[None]:
    yield
    url = make_url(settings.sqlalchemy_url)
    admin = await asyncpg.connect(
        host=url.host,
        port=url.port,
        user=url.username,
        password=url.password,
        database=url.database,
    )
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{DATABASE}" WITH (FORCE)')
        for role in (AGENT_ROLE, OWNER_ROLE):
            await admin.execute(f"DROP ROLE IF EXISTS {role}")
    finally:
        await admin.close()


class Tools:
    """The organization's demo tools, run as a call would run them."""

    def __init__(self, settings: ApiSettings, rows: list[Tool], runtime: ToolRuntime) -> None:
        box = SecretBox(settings.secret_encryption_key)
        self._tools = {
            row.name: (parse_spec(row.spec), box.decrypt(row.secret_ciphertext or ""))
            for row in rows
        }
        self._runtime = runtime

    async def run(self, name: str, **arguments: Any) -> tuple[bool, str]:
        spec, secret = self._tools[name]
        outcome = await self._runtime.run(spec, secret, arguments)
        return outcome.ok, outcome.output

    async def rows(self, name: str, **arguments: Any) -> list[dict[str, Any]]:
        ok, output = await self.run(name, **arguments)
        assert ok, output
        # The rows, without the note added when there are more than the tool returns.
        result: list[dict[str, Any]] = json.loads(output.split("\n(Only the first")[0])
        return result


async def test_the_demo_store_takes_orders_through_its_tools(
    settings: ApiSettings, clean_db: Database, orgs: dict[str, Organization], store: None
) -> None:
    result = await set_up(settings, "acme")
    assert result.tools_created == 6 and result.agent_created and result.models_from == "Support"
    sample = result.samples[0]

    async with clean_db.session() as session:
        rows = list((await session.scalars(select(Tool).order_by(Tool.name))).all())
        agent = await session.scalar(select(Agent).where(Agent.name == AGENT_NAME))
        assert agent is not None and agent.published_version_id is not None
        version = await session.get(AgentVersion, agent.published_version_id)
        assert version is not None
    definition = AgentDefinition.model_validate(version.definition)
    assert len(definition.custom_tools) == 6 and "end_call" in definition.tools
    assert definition.llm[0].model == "test-model"  # copied from the Support agent
    assert {parse_spec(r.spec).kind for r in rows} == {"database"}

    async with httpx.AsyncClient() as client:
        runtime = ToolRuntime(
            http_client=client, allow_private_networks=True, max_response_bytes=1_000_000
        )
        tools = Tools(settings, rows, runtime)
        try:
            in_stock = [
                p for p in await tools.rows("check_inventory", product="o") if p["quantity"]
            ]
            first, second = in_stock[0], in_stock[1]
            phone = "(555) 010-2030"

            placed = await tools.rows(
                "place_order",
                customer_name="Test Caller",
                customer_phone=phone,
                sku=first["sku"].lower(),  # spoken SKUs arrive in any case
                quantity=1,
            )
            order = placed[0]["order_number"]
            added = await tools.rows(
                "place_order",
                customer_name="Test Caller",
                customer_phone="5550102030",
                sku=second["sku"],
                quantity=2,
                order_number=order,
            )
            assert added[0]["order_number"] == order and added[0]["products_in_order"] == 2

            details = await tools.rows("get_order", order_number=order, customer_phone=phone)
            assert {d["sku"] for d in details} == {first["sku"], second["sku"]}
            assert {d["status"] for d in details} == {"placed"}
            ok, other_phone = await tools.run("get_order", order_number=order, customer_phone="999")
            assert not ok and other_phone == f"No order {order} for that phone number"

            history = await tools.rows("find_customer_orders", customer_phone=sample.customer_phone)
            assert sample.order_number in {h["order_number"] for h in history}

            left = (await tools.rows("check_inventory", product=first["sku"]))[0]["quantity"]
            assert left == first["quantity"] - 1
            ok, too_many = await tools.run(
                "place_order",
                customer_name="Test Caller",
                customer_phone=phone,
                sku=first["sku"],
                quantity=left + 1,
            )
            assert not ok and too_many == f"Only {left} of {first['name']} in stock"

            cancelled = await tools.rows("cancel_order", order_number=order, customer_phone=phone)
            assert cancelled[0]["status"] == "cancelled"
            restocked = (await tools.rows("check_inventory", product=first["sku"]))[0]["quantity"]
            assert restocked == first["quantity"]
            ok, again = await tools.run("cancel_order", order_number=order, customer_phone=phone)
            assert not ok and again == f"Order {order} is already cancelled and cannot be cancelled"

            notice = await tools.rows(
                "request_restock_notice",
                customer_name="Test Caller",
                customer_phone=phone,
                sku=first["sku"],
            )
            assert notice[0]["already_requested"] is False
            repeat = await tools.rows(
                "request_restock_notice",
                customer_name="Test Caller",
                customer_phone=phone,
                sku=first["sku"],
            )
            assert repeat[0]["already_requested"] is True
        finally:
            await runtime.aclose()

    # The tools' login cannot change tables directly, only through the store's functions.
    url = make_url(settings.sqlalchemy_url)
    spec = parse_spec(rows[0].spec)
    secret = SecretBox(settings.secret_encryption_key).decrypt(rows[0].secret_ciphertext or "")
    assert spec.kind == "database"
    agent_login = await asyncpg.connect(
        host=url.host,
        port=url.port,
        user=AGENT_ROLE,
        password=secret.password,
        database=DATABASE,
    )
    try:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await agent_login.execute("UPDATE inventory SET quantity = 0")
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await agent_login.fetch("SELECT * FROM orders")
    finally:
        await agent_login.close()

    # Running it again rebuilds the store and updates the tools; the agent stays as it is.
    rerun = await set_up(settings, "acme")
    assert rerun.tools_created == 0 and rerun.tools_updated == 6 and not rerun.agent_created
