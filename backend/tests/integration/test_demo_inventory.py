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
from voice_platform.agent_definitions.repository import AgentRepository
from voice_platform.config import ApiSettings, LlmSpec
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


_AGE_STATEMENTS = {
    "order_quotes": "UPDATE order_quotes SET created_at = created_at - interval '1 minute'",
    "cancellation_requests": (
        "UPDATE cancellation_requests SET created_at = created_at - interval '1 minute'"
    ),
}


async def _age(settings: ApiSettings, table: str) -> None:
    """Make the store's pending confirmations old enough to confirm, as if read back meanwhile."""
    url = make_url(settings.sqlalchemy_url)
    store = await asyncpg.connect(
        host=url.host, port=url.port, user=url.username, password=url.password, database=DATABASE
    )
    try:
        await store.execute(_AGE_STATEMENTS[table])
    finally:
        await store.close()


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
    settings: ApiSettings,
    clean_db: Database,
    orgs: dict[str, Organization],
    users: dict[str, User],
    store: None,
) -> None:
    owner_id = users["admin"].id
    result = await set_up(settings, "acme")
    assert result.tools_created == 8 and result.agent_created and result.models_from == "Support"
    assert all(sample.customer_phone[0] in "6789" for sample in result.samples)
    sample = result.samples[0]

    async with clean_db.session() as session:
        rows = list((await session.scalars(select(Tool).order_by(Tool.name))).all())
        agent = await session.scalar(select(Agent).where(Agent.name == AGENT_NAME))
        assert agent is not None and agent.published_version_id is not None
        version = await session.get(AgentVersion, agent.published_version_id)
        assert version is not None
    definition = AgentDefinition.model_validate(version.definition)
    assert len(definition.custom_tools) == 8 and "end_call" in definition.tools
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
            phone = "+91 98765 43210"  # spoken with a country code and spaces

            for wrong in ("80991735330", "12345", "5876543210"):
                ok, refused = await tools.run(
                    "quote_order",
                    customer_name="Test Caller",
                    customer_phone=wrong,
                    sku=first["sku"],
                    quantity=1,
                )
                assert not ok and "not a valid Indian mobile number" in refused
                assert "Ask the caller to say the number again" in refused

            quote = await tools.rows(
                "quote_order",
                customer_name="Test Caller",
                customer_phone=phone,
                sku=first["sku"].lower(),  # spoken SKUs arrive in any case
                quantity=1,
            )
            number = quote[0]["quote_number"]
            assert "Not placed yet" in quote[0]["next_step"]
            # Confirming in the same breath, before the quote could be read back, is refused.
            ok, too_soon = await tools.run("place_order", quote_number=number)
            assert not ok and "has not been confirmed" in too_soon
            await _age(settings, "order_quotes")
            placed = await tools.rows("place_order", quote_number=number)
            order = placed[0]["order_number"]
            ok, twice = await tools.run("place_order", quote_number=number)
            assert not ok and twice == f"Quote {number} was already placed"

            addition = await tools.rows(
                "quote_order",
                customer_name="Test Caller",
                customer_phone="09876543210",  # the same number with a leading 0
                sku=second["sku"],
                quantity=2,
                order_number=order,
            )
            await _age(settings, "order_quotes")
            added = await tools.rows("place_order", quote_number=addition[0]["quote_number"])
            assert added[0]["order_number"] == order and added[0]["products_in_order"] == 2
            assert added[0]["order_total"] == addition[0]["order_total"]

            details = await tools.rows("get_order", order_number=order, customer_phone="9876543210")
            assert {d["sku"] for d in details} == {first["sku"], second["sku"]}
            assert {d["status"] for d in details} == {"placed"}
            ok, other_phone = await tools.run(
                "get_order", order_number=order, customer_phone="9000000000"
            )
            assert not ok and other_phone == f"No order {order} for that phone number"

            history = await tools.rows("find_customer_orders", customer_phone=sample.customer_phone)
            assert sample.order_number in {h["order_number"] for h in history}

            left = (await tools.rows("check_inventory", product=first["sku"]))[0]["quantity"]
            assert left == first["quantity"] - 1
            ok, too_many = await tools.run(
                "quote_order",
                customer_name="Test Caller",
                customer_phone=phone,
                sku=first["sku"],
                quantity=left + 1,
            )
            assert not ok and too_many == f"Only {left} of {first['name']} in stock"

            request = await tools.rows(
                "prepare_cancellation", order_number=order, customer_phone=phone
            )
            cancellation = request[0]["cancellation_number"]
            ok, too_soon = await tools.run("cancel_order", cancellation_number=cancellation)
            assert not ok and "has not been confirmed" in too_soon
            await _age(settings, "cancellation_requests")
            cancelled = await tools.rows("cancel_order", cancellation_number=cancellation)
            assert cancelled[0]["status"] == "cancelled"
            restocked = (await tools.rows("check_inventory", product=first["sku"]))[0]["quantity"]
            assert restocked == first["quantity"]
            ok, again = await tools.run(
                "prepare_cancellation", order_number=order, customer_phone=phone
            )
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

    # Running it again rebuilds the store, updates the tools and republishes the agent with
    # the demo's prompt and tools, keeping the models someone chose for it.
    async with clean_db.session() as session:
        repo = AgentRepository(session, orgs["acme"].id)
        inventory_agent = await session.scalar(select(Agent).where(Agent.name == AGENT_NAME))
        assert inventory_agent is not None
        changed = definition.model_copy(
            update={"llm": [LlmSpec(provider="groq", model="faster-model")], "prompt": "Edited"}
        )
        await repo.save_draft(inventory_agent, changed, expected_revision=None, user_id=owner_id)
    rerun = await set_up(settings, "acme")
    assert rerun.tools_created == 0 and rerun.tools_updated == 8 and not rerun.agent_created
    async with clean_db.session() as session:
        inventory_agent = await session.scalar(select(Agent).where(Agent.name == AGENT_NAME))
        assert inventory_agent is not None and inventory_agent.published_version_id is not None
        republished = await session.get(AgentVersion, inventory_agent.published_version_id)
        assert republished is not None and republished.version_number == 2
    kept = AgentDefinition.model_validate(republished.definition)
    assert kept.llm[0].model == "faster-model" and kept.prompt != "Edited"
