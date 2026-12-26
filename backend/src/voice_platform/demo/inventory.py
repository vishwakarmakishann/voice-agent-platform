"""Demo store for trying database tools: a separate `demo_inventory` database with randomly
generated stock and past orders, a login limited to what the agent needs, eight tools (check
stock; quote and place, look up, list, and prepare and confirm cancelling orders; restock
notices) and an "Inventory agent" that uses them.

Never part of the platform's own database: a tool works on a customer's database, so the demo
keeps the same separation. The store's rules are database functions (inventory.sql). Re-running
rebuilds the store database, rotates the agent's database password, and resets the Inventory
agent's prompt and tools (keeping its models, voice and turn settings).
Needs a database login that may create databases and roles (the local and Docker setups have one).
"""

from __future__ import annotations

import random
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from importlib.resources import files
from typing import Any

import asyncpg
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from voice_platform.agent_definitions.definition import AgentDefinition
from voice_platform.agent_definitions.repository import AgentRepository
from voice_platform.config import CommonSettings
from voice_platform.db.engine import Database
from voice_platform.db.models import Agent, AgentVersion, Organization, OrganizationMember, Tool
from voice_platform.enums import MemberRole
from voice_platform.tools.repository import ToolRepository, current_tools
from voice_platform.tools.secrets import SecretBox
from voice_platform.tools.spec import DatabaseToolSpec, ToolSecret, parse_spec

DATABASE = "demo_inventory"
OWNER_ROLE = "demo_inventory_owner"  # owns the store; its functions run with its rights
AGENT_ROLE = "demo_inventory_agent"  # the tools' login: read stock, call the functions
AGENT_NAME = "Inventory agent"

# Word lists the random store is built from (demo data only).
_CATEGORIES = {
    "Lighting": ["Desk lamp", "Floor lamp", "LED strip", "Pendant light", "Night light"],
    "Furniture": ["Office chair", "Standing desk", "Bookshelf", "Filing cabinet", "Stool"],
    "Electronics": ["Wireless mouse", "Keyboard", "USB-C hub", "Webcam", "Headset", "Monitor"],
    "Kitchen": ["Kettle", "Coffee grinder", "Toaster", "Blender", "Water bottle"],
    "Stationery": ["Notebook", "Gel pen set", "Stapler", "Desk organizer", "Whiteboard"],
}
_VARIANTS = ["Black", "White", "Grey", "Blue", "Oak", "Walnut", "Mini", "Pro", "XL"]
_FIRST_NAMES = ["Asha", "Ben", "Chloe", "Dev", "Elena", "Farid", "Grace", "Hiro", "Isla", "Jon"]
_LAST_NAMES = ["Patel", "Okafor", "Silva", "Novak", "Kim", "Haddad", "Meyer", "Rossi", "Lund"]
_PAST_STATUSES = ["placed", "shipped", "delivered", "cancelled"]

_PROMPT = """\
You are the phone assistant of a store's stock and ordering line. You help callers find out \
what is in stock, place orders, check or cancel their orders, and ask to be told when something \
is back in stock.

How to talk:
- You are speaking, not writing: short, natural sentences, one question at a time, no lists or \
formatting.
- Say prices as plain numbers, for example "forty-nine ninety-nine". Read order numbers and SKUs \
in small groups.

Facts come only from your tools:
- Never guess or invent products, stock levels, prices or orders. If a tool finds nothing, say so \
and offer to search another way.
- When several products match, name the two or three closest and ask which one.
- If a tool reports a problem, explain it in plain words and do what it asks. If it says a phone \
number is not valid, ask the caller to say it again. Do not repeat the same failing request.

Phone numbers are 10-digit Indian mobile numbers. Pass them as the digits the caller says.

Placing an order:
1. Find the exact product with check_inventory and make sure there is enough in stock.
2. Ask for the caller's name and phone number, once per call.
3. Call quote_order. Nothing is ordered yet: read back the product, quantity and total, and ask \
the caller to confirm.
4. Only after a clear yes, call place_order with the quote number. If they change something, \
make a new quote.
5. For more products in the same call, pass the order number to quote_order, so they join the \
same order.
6. Finish with the order number and the order total.

Existing orders:
- Ask for the order number and the phone number used for it. Never share an order without both.
- If the caller does not know the order number, use find_customer_orders with their phone number.
- To cancel, call prepare_cancellation, tell the caller which order and its total, and only after \
a clear yes call cancel_order with the cancellation number. Only orders that have not shipped \
can be cancelled.

Out of stock: offer similar products that are in stock, or offer request_restock_notice.

When the caller has everything they need, end the call with end_call.
"""
_GREETING = (
    "Hi, thanks for calling. I can check stock, place an order or help with an order."
    " What can I do for you?"
)


class DemoError(Exception):
    """The demo cannot be set up; the message says why."""


@dataclass(frozen=True)
class SampleOrder:
    order_number: int
    customer_name: str
    customer_phone: str
    status: str


@dataclass(frozen=True)
class DemoResult:
    products: int
    samples: list[SampleOrder]
    tools_created: int
    tools_updated: int
    agent_created: bool  # False: the existing agent was updated
    models_from: str | None  # the agent a new agent copied its models from


Product = tuple[str, str, str, int, int, Decimal, str]


def _products(rng: random.Random) -> list[Product]:
    warehouses = [f"WH-{n}" for n in range(1, rng.randint(2, 4) + 1)]
    rows: list[Product] = []
    for category, items in _CATEGORIES.items():
        prefix = category[:3].upper()
        for item in items:
            for variant in rng.sample(_VARIANTS, rng.randint(1, 3)):
                quantity = 0 if rng.random() < 0.12 else rng.randint(1, 250)
                rows.append(
                    (
                        f"{prefix}-{rng.randint(1000, 9999)}-{len(rows) + 1}",
                        f"{item} ({variant})",
                        category,
                        quantity,
                        rng.randint(5, 40),
                        Decimal(rng.randint(299, 49_999)) / 100,
                        rng.choice(warehouses),
                    )
                )
    return rows


async def _past_orders(
    db: asyncpg.Connection, rng: random.Random, products: list[Product]
) -> list[SampleOrder]:
    """Orders from the last month by a few random customers, so lookups have something to find."""
    customers = {
        # Indian mobile numbers: 10 digits starting with 6, 7, 8 or 9.
        rng.choice("6789") + "".join(str(rng.randint(0, 9)) for _ in range(9)): (
            f"{rng.choice(_FIRST_NAMES)} {rng.choice(_LAST_NAMES)}"
        )
        for _ in range(rng.randint(4, 6))
    }
    samples: list[SampleOrder] = []
    now = datetime.now(UTC)
    for phone, name in customers.items():
        for _ in range(rng.randint(1, 3)):
            status = rng.choice(_PAST_STATUSES)
            placed = now - timedelta(days=rng.randint(1, 30), minutes=rng.randint(0, 1439))
            order_number = await db.fetchval(
                "INSERT INTO orders (customer_name, customer_phone, status, created_at,"
                " updated_at) VALUES ($1, $2, $3, $4, $4) RETURNING order_number",
                name,
                phone,
                status,
                placed,
            )
            for product in rng.sample(products, rng.randint(1, 3)):
                await db.execute(
                    "INSERT INTO order_items (order_number, sku, quantity, unit_price)"
                    " VALUES ($1, $2, $3, $4)",
                    order_number,
                    product[0],
                    rng.randint(1, 4),
                    product[5],
                )
            samples.append(SampleOrder(order_number, name, phone, status))
    return samples


def _admin_login(settings: CommonSettings) -> dict[str, Any]:
    url = make_url(settings.sqlalchemy_url)
    return {"host": url.host, "port": url.port, "user": url.username, "password": url.password}


async def _prepare_database(
    settings: CommonSettings, password: str
) -> tuple[int, list[SampleOrder], str]:
    """Create (or rebuild) the demo store and the agent's login. Returns the number of products,
    the past orders and the TLS mode the server supports."""
    login = _admin_login(settings)
    # Role names and passwords cannot be bound parameters; both are generated here.
    if not re.fullmatch(r"[A-Za-z0-9_-]+", password):
        raise DemoError("Generated password has unexpected characters")
    try:
        admin = await asyncpg.connect(**login, database=make_url(settings.sqlalchemy_url).database)
    except (OSError, asyncpg.PostgresError) as exc:
        raise DemoError(f"Cannot connect to the platform database: {exc}") from exc
    try:
        if not await admin.fetchval(
            "SELECT rolsuper OR (rolcreatedb AND rolcreaterole) FROM pg_roles"
            " WHERE rolname = current_user"
        ):
            raise DemoError("DATABASE_URL's login may not create databases and roles")
        ssl = "require" if await admin.fetchval("SHOW ssl") == "on" else "disable"
        roles = ((OWNER_ROLE, "NOLOGIN"), (AGENT_ROLE, f"LOGIN PASSWORD '{password}'"))
        for role, options in roles:
            exists = await admin.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role)
            await admin.execute(f"{'ALTER' if exists else 'CREATE'} ROLE {role} {options}")
        await admin.execute(f"GRANT {OWNER_ROLE} TO current_user")
        # Rebuilt from scratch every time (open connections to it, e.g. from a call, are closed).
        await admin.execute(f'DROP DATABASE IF EXISTS "{DATABASE}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{DATABASE}" OWNER {OWNER_ROLE}')
        await admin.execute(f'REVOKE CONNECT ON DATABASE "{DATABASE}" FROM PUBLIC')
        await admin.execute(f'GRANT CONNECT ON DATABASE "{DATABASE}" TO {AGENT_ROLE}')
    finally:
        await admin.close()

    rng = random.SystemRandom()
    products = _products(rng)
    store = await asyncpg.connect(**login, database=DATABASE)
    try:
        async with store.transaction():
            await store.execute(f"SET LOCAL ROLE {OWNER_ROLE}")  # the owner owns everything
            await store.execute(files("voice_platform.demo").joinpath("inventory.sql").read_text())
            await store.executemany(
                "INSERT INTO inventory (sku, name, category, quantity, reorder_level, unit_price,"
                " warehouse) VALUES ($1, $2, $3, $4, $5, $6, $7)",
                products,
            )
            samples = await _past_orders(store, rng, products)
            await store.execute(f"GRANT USAGE ON SCHEMA public TO {AGENT_ROLE}")
            await store.execute(f"GRANT SELECT ON inventory TO {AGENT_ROLE}")
            await store.execute(f"GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO {AGENT_ROLE}")
    finally:
        await store.close()
    return len(products), samples, ssl


def _parameter(name: str, description: str, kind: str = "string", **extra: Any) -> dict[str, Any]:
    return {"name": name, "type": kind, "description": description, **extra}


_PHONE = _parameter(
    "customer_phone", "The caller's 10-digit Indian mobile number, as the digits they say"
)
_NAME = _parameter("customer_name", "The caller's name")
_SKU = _parameter("sku", "The product's SKU, from check_inventory")
_ORDER = _parameter("order_number", "The order number", "integer")


def _tool_specs(settings: CommonSettings, ssl: str) -> dict[str, DatabaseToolSpec]:
    url = make_url(settings.sqlalchemy_url)
    connection = {
        "host": url.host,
        "port": url.port or 5432,
        "database": DATABASE,
        "username": AGENT_ROLE,
        "ssl": ssl,
    }

    def spec(
        access: str,
        description: str,
        parameters: list[dict[str, Any]],
        query: str,
        filler: str | None = None,
        max_rows: int = 10,
    ) -> DatabaseToolSpec:
        return DatabaseToolSpec.model_validate(
            {
                "kind": "database",
                "access": access,
                "description": description,
                "parameters": parameters,
                "connection": connection,
                "query": query,
                "max_rows": max_rows,
                "filler_message": filler,
            }
        )

    return {
        "check_inventory": spec(
            "read",
            "Look up products in stock by name, category or SKU: quantity, price, warehouse and"
            " whether stock is low. Use before placing an order and whenever the caller asks"
            " what is available.",
            [_parameter("product", "The product name, category or SKU the caller asked about")],
            "SELECT sku, name, category, quantity, unit_price, warehouse,\n"
            "       quantity <= reorder_level AS low_stock\n"
            "FROM inventory\n"
            "WHERE name ILIKE '%' || {product} || '%'\n"
            "   OR category ILIKE '%' || {product} || '%'\n"
            "   OR sku = upper({product})\n"
            "ORDER BY name",
            "Let me check our stock.",
        ),
        "quote_order": spec(
            "write",
            "Price an order for one product without placing it, or an addition to an order"
            " placed earlier in this call (pass its order number). Returns a quote number and the"
            " total to read back to the caller; nothing is ordered until place_order.",
            [
                _NAME,
                _PHONE,
                _SKU,
                _parameter("quantity", "How many", "integer"),
                {
                    **_ORDER,
                    "description": "An order placed earlier in this call, to add to it",
                    "required": False,
                },
            ],
            "SELECT * FROM quote_order({customer_name}, {customer_phone}, {sku}, {quantity},"
            " {order_number})",
        ),
        "place_order": spec(
            "write",
            "Place a quoted order, only after the caller has clearly confirmed the quote you read"
            " back. Returns the order number and the order total.",
            [_parameter("quote_number", "The quote number from quote_order", "integer")],
            "SELECT * FROM place_order({quote_number})",
        ),
        "get_order": spec(
            "read",
            "Show an order's status, products and total. Needs the order number and the phone"
            " number it was placed with.",
            [_ORDER, _PHONE],
            "SELECT * FROM order_details({order_number}, {customer_phone})",
            "Let me look that up.",
            max_rows=20,
        ),
        "find_customer_orders": spec(
            "read",
            "List a caller's recent orders by the phone number they ordered with, when they do"
            " not know the order number.",
            [_PHONE],
            "SELECT * FROM customer_orders({customer_phone})",
            "Let me find your orders.",
        ),
        "prepare_cancellation": spec(
            "write",
            "Start cancelling an order that has not shipped: checks the order and phone number"
            " and returns a cancellation number and the order total to tell the caller. Nothing"
            " is cancelled until cancel_order.",
            [_ORDER, _PHONE],
            "SELECT * FROM prepare_cancellation({order_number}, {customer_phone})",
        ),
        "cancel_order": spec(
            "write",
            "Cancel an order, only after the caller has clearly confirmed it; its products go"
            " back into stock.",
            [
                _parameter(
                    "cancellation_number",
                    "The cancellation number from prepare_cancellation",
                    "integer",
                )
            ],
            "SELECT * FROM cancel_order({cancellation_number})",
        ),
        "request_restock_notice": spec(
            "write",
            "Record that the caller wants to be told when a product is back in stock.",
            [_NAME, _PHONE, _SKU],
            "SELECT * FROM request_restock({customer_name}, {customer_phone}, {sku})",
        ),
    }


async def _save_tools(
    session: AsyncSession,
    organization_id: uuid.UUID,
    owner: uuid.UUID,
    specs: dict[str, DatabaseToolSpec],
    ciphertext: str,
) -> tuple[list[uuid.UUID], int, int]:
    repo = ToolRepository(session, organization_id)
    ids: list[uuid.UUID] = []
    created = updated = 0
    for name, spec in specs.items():
        existing = await session.scalar(
            select(Tool).where(
                Tool.organization_id == organization_id,
                Tool.name == name,
                Tool.archived_at.is_(None),
            )
        )
        if existing is None:
            tool = await repo.create(name, spec, ciphertext, owner)
            created += 1
        elif parse_spec(existing.spec).kind != "database":
            raise DemoError(f"The organization already has another tool named {name}")
        else:
            tool = existing
            await repo.update(tool, name=None, spec=spec)
            await repo.set_secret(tool, ciphertext)
            updated += 1
        ids.append(tool.id)
    return ids, created, updated


async def _model_source(
    session: AsyncSession, organization_id: uuid.UUID, name: str | None
) -> tuple[str, AgentDefinition]:
    """The agent whose models (and voice and turn settings) the demo agent copies: `name`, or
    the organization's most recently published agent."""
    statement = (
        select(Agent.name, AgentVersion.definition)
        .join(AgentVersion, AgentVersion.id == Agent.published_version_id)
        .where(
            Agent.organization_id == organization_id,
            Agent.archived_at.is_(None),
            Agent.name != AGENT_NAME,
        )
        .order_by(AgentVersion.published_at.desc())
        .limit(1)
    )
    if name is not None:
        statement = statement.where(Agent.name == name)
    row = (await session.execute(statement)).first()
    if row is None:
        wanted = f"a published agent named {name!r}" if name else "a published agent"
        raise DemoError(f"The organization needs {wanted} to copy models from")
    return row[0], AgentDefinition.model_validate(row[1])


def _demo_definition(base: AgentDefinition, tool_ids: list[uuid.UUID]) -> AgentDefinition:
    """`base` (models, voice, turn handling, recording) with the demo's prompt and tools."""
    return AgentDefinition.model_validate(
        {
            **base.model_dump(mode="json"),
            "prompt": _PROMPT,
            "greeting": _GREETING,
            "tools": ["end_call", *(["current_time"] if base.timezone else [])],
            "custom_tools": [str(tool_id) for tool_id in tool_ids],
        }
    )


async def _existing_agent(session: AsyncSession, organization_id: uuid.UUID) -> Agent | None:
    agents = await AgentRepository(session, organization_id).list_agents(include_archived=True)
    agent = next((a for a in agents if a.name == AGENT_NAME), None)
    if agent is not None and agent.archived_at is not None:
        raise DemoError(f"An archived agent is named {AGENT_NAME!r}: restore or rename it first")
    return agent


async def _publish_agent(
    session: AsyncSession,
    organization_id: uuid.UUID,
    owner: uuid.UUID,
    tool_ids: list[uuid.UUID],
    source: AgentDefinition | None,
) -> bool:
    """Create the Inventory agent from `source`, or reset the existing one's prompt and tools
    (keeping its models and voice); either way publish it. True if it was created."""
    repo = AgentRepository(session, organization_id)
    agent = await _existing_agent(session, organization_id)
    if agent is None:
        if source is None:
            raise RuntimeError("A new agent needs a definition to copy models from")
        definition = _demo_definition(source, tool_ids)
        agent = await repo.create(AGENT_NAME, definition, owner)
        notes = "Created by demo-inventory"
    else:
        current = await repo.draft(agent) or await repo.published(agent)
        if current is None:
            raise DemoError(f"{AGENT_NAME!r} has no settings to update")
        definition = _demo_definition(AgentDefinition.model_validate(current.definition), tool_ids)
        existing_draft = await repo.draft(agent)
        await repo.save_draft(
            agent,
            definition,
            expected_revision=existing_draft.revision if existing_draft else None,
            user_id=owner,
        )
        notes = "Updated by demo-inventory"
    draft = await repo.draft(agent)
    if draft is None:
        raise RuntimeError("The agent has a draft to publish")
    tools = await current_tools(session, organization_id, definition)
    await repo.publish(
        agent,
        expected_revision=draft.revision,
        notes=notes,
        user_id=owner,
        tool_snapshots=tools.custom_json(),
        builtin_tool_settings=tools.builtins_json(),
    )
    return notes.startswith("Created")


async def set_up(
    settings: CommonSettings, organization_slug: str, models_from: str | None = None
) -> DemoResult:
    box = SecretBox(settings.secret_encryption_key)
    if not box.available:
        raise DemoError("SECRET_ENCRYPTION_KEY is not set (make secret-key prints one)")
    db = Database(settings)
    try:
        async with db.session() as session:
            organization = await session.scalar(
                select(Organization).where(Organization.slug == organization_slug)
            )
            if organization is None:
                raise DemoError(f"No organization with the short name {organization_slug!r}")
            organization_id: uuid.UUID = organization.id
            owner = await session.scalar(
                select(OrganizationMember.user_id)
                .where(
                    OrganizationMember.organization_id == organization_id,
                    OrganizationMember.role == MemberRole.OWNER,
                )
                .order_by(OrganizationMember.created_at)
                .limit(1)
            )
            if owner is None:
                raise DemoError(f"Organization {organization_slug!r} has no owner yet")
            source_name: str | None = None
            source: AgentDefinition | None = None
            if await _existing_agent(session, organization_id) is None:
                source_name, source = await _model_source(session, organization_id, models_from)

        password = secrets.token_urlsafe(24)
        products, samples, ssl = await _prepare_database(settings, password)
        ciphertext = box.encrypt(ToolSecret(password=password))

        async with db.session() as session:
            tool_ids, created, updated = await _save_tools(
                session, organization_id, owner, _tool_specs(settings, ssl), ciphertext
            )
            agent_created = await _publish_agent(session, organization_id, owner, tool_ids, source)
    finally:
        await db.dispose()
    return DemoResult(
        products=products,
        samples=samples,
        tools_created=created,
        tools_updated=updated,
        agent_created=agent_created,
        models_from=source_name,
    )
