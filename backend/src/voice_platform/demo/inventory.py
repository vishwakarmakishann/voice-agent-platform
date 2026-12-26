"""Demo data for trying database tools: a separate `demo_inventory` database with randomly
generated stock, a login that can only read it, and a `check_inventory` tool in an organization.

Never part of the platform's own database: a tool reads a customer's database, so the demo keeps
the same separation. Re-running regenerates the stock and rotates the login's password.
Needs a database login that may create databases and roles (the local and Docker setups have one).
"""

from __future__ import annotations

import random
import re
import secrets
import uuid
from dataclasses import dataclass
from decimal import Decimal

import asyncpg
from sqlalchemy import select
from sqlalchemy.engine import make_url

from voice_platform.config import CommonSettings
from voice_platform.db.engine import Database
from voice_platform.db.models import Organization, OrganizationMember, Tool
from voice_platform.enums import MemberRole
from voice_platform.tools.repository import ToolRepository
from voice_platform.tools.secrets import SecretBox
from voice_platform.tools.spec import DatabaseToolSpec, ToolSecret, parse_spec

DATABASE = "demo_inventory"
READER = "demo_inventory_reader"
TOOL_NAME = "check_inventory"

# Word lists the random products are built from (demo data only).
_CATEGORIES = {
    "Lighting": ["Desk lamp", "Floor lamp", "LED strip", "Pendant light", "Night light"],
    "Furniture": ["Office chair", "Standing desk", "Bookshelf", "Filing cabinet", "Stool"],
    "Electronics": ["Wireless mouse", "Keyboard", "USB-C hub", "Webcam", "Headset", "Monitor"],
    "Kitchen": ["Kettle", "Coffee grinder", "Toaster", "Blender", "Water bottle"],
    "Stationery": ["Notebook", "Gel pen set", "Stapler", "Desk organizer", "Whiteboard"],
}
_VARIANTS = ["Black", "White", "Grey", "Blue", "Oak", "Walnut", "Mini", "Pro", "XL"]


class DemoError(Exception):
    """The demo cannot be set up; the message says why."""


@dataclass(frozen=True)
class DemoResult:
    products: int
    tool_created: bool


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


async def _prepare_database(settings: CommonSettings, password: str) -> tuple[int, str]:
    """Create (or refresh) the demo database, its stock and the read-only login. Returns the
    number of products and the TLS mode the server supports."""
    url = make_url(settings.sqlalchemy_url)
    login = {
        "host": url.host,
        "port": url.port,
        "user": url.username,
        "password": url.password,
    }
    try:
        admin = await asyncpg.connect(**login, database=url.database)
    except (OSError, asyncpg.PostgresError) as exc:
        raise DemoError(f"Cannot connect to the platform database: {exc}") from exc
    try:
        if not await admin.fetchval(
            "SELECT rolsuper OR (rolcreatedb AND rolcreaterole) FROM pg_roles"
            " WHERE rolname = current_user"
        ):
            raise DemoError("DATABASE_URL's login may not create databases and roles")
        ssl = "require" if await admin.fetchval("SHOW ssl") == "on" else "disable"
        if not await admin.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", DATABASE):
            await admin.execute(f'CREATE DATABASE "{DATABASE}"')
        # Role names and passwords cannot be bound parameters; both are generated here.
        if not re.fullmatch(r"[A-Za-z0-9_-]+", password):
            raise DemoError("Generated password has unexpected characters")
        exists = await admin.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", READER)
        verb = "ALTER" if exists else "CREATE"
        await admin.execute(f"{verb} ROLE {READER} LOGIN PASSWORD '{password}'")
        await admin.execute(f'REVOKE CONNECT ON DATABASE "{DATABASE}" FROM PUBLIC')
        await admin.execute(f'GRANT CONNECT ON DATABASE "{DATABASE}" TO {READER}')
    finally:
        await admin.close()

    rows = _products(random.SystemRandom())
    demo = await asyncpg.connect(**login, database=DATABASE)
    try:
        async with demo.transaction():
            await demo.execute("DROP TABLE IF EXISTS inventory")
            await demo.execute(
                """
                CREATE TABLE inventory (
                    sku text PRIMARY KEY,
                    name text NOT NULL,
                    category text NOT NULL,
                    quantity integer NOT NULL CHECK (quantity >= 0),
                    reorder_level integer NOT NULL,
                    unit_price numeric(10, 2) NOT NULL,
                    warehouse text NOT NULL,
                    updated_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            await demo.executemany(
                "INSERT INTO inventory (sku, name, category, quantity, reorder_level, unit_price,"
                " warehouse) VALUES ($1, $2, $3, $4, $5, $6, $7)",
                rows,
            )
            await demo.execute(f"GRANT USAGE ON SCHEMA public TO {READER}")
            await demo.execute(f"GRANT SELECT ON inventory TO {READER}")
    finally:
        await demo.close()
    return len(rows), ssl


def _tool_spec(settings: CommonSettings, ssl: str) -> DatabaseToolSpec:
    url = make_url(settings.sqlalchemy_url)
    return DatabaseToolSpec.model_validate(
        {
            "kind": "database",
            "description": (
                "Look up products in stock: quantity, price, warehouse and whether stock is low."
                " Use when the caller asks whether something is available or how many are left."
            ),
            "parameters": [
                {
                    "name": "product",
                    "description": "The product name, category or SKU the caller asked about",
                }
            ],
            "connection": {
                "host": url.host,
                "port": url.port or 5432,
                "database": DATABASE,
                "username": READER,
                "ssl": ssl,
            },
            "query": (
                "SELECT sku, name, category, quantity, unit_price, warehouse,\n"
                "       quantity <= reorder_level AS low_stock\n"
                "FROM inventory\n"
                "WHERE name ILIKE '%' || {product} || '%'\n"
                "   OR category ILIKE '%' || {product} || '%'\n"
                "   OR sku = upper({product})\n"
                "ORDER BY name"
            ),
            "max_rows": 10,
            "filler_message": "Let me check our stock.",
        }
    )


async def set_up(settings: CommonSettings, organization_slug: str) -> DemoResult:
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
            owner = await session.scalar(
                select(OrganizationMember.user_id)
                .where(
                    OrganizationMember.organization_id == organization.id,
                    OrganizationMember.role == MemberRole.OWNER,
                )
                .order_by(OrganizationMember.created_at)
                .limit(1)
            )
            if owner is None:
                raise DemoError(f"Organization {organization_slug!r} has no owner yet")
            organization_id: uuid.UUID = organization.id

        password = secrets.token_urlsafe(24)
        products, ssl = await _prepare_database(settings, password)
        spec = _tool_spec(settings, ssl)
        ciphertext = box.encrypt(ToolSecret(password=password))

        async with db.session() as session:
            repo = ToolRepository(session, organization_id)
            existing = await session.scalar(
                select(Tool).where(
                    Tool.organization_id == organization_id,
                    Tool.name == TOOL_NAME,
                    Tool.archived_at.is_(None),
                )
            )
            if existing is None:
                await repo.create(TOOL_NAME, spec, ciphertext, owner)
            elif parse_spec(existing.spec).kind != "database":
                raise DemoError(f"The organization already has another tool named {TOOL_NAME}")
            else:
                await repo.update(existing, name=None, spec=spec)
                await repo.set_secret(existing, ciphertext)
    finally:
        await db.dispose()
    return DemoResult(products=products, tool_created=existing is None)
