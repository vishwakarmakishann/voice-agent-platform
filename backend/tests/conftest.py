"""Shared fixtures. Integration tests need TEST_DATABASE_URL pointing at a disposable database:
the schema is dropped and re-created from migrations at the start of the run."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from tests.factories import api_settings
from voice_platform.auth.passwords import hash_password
from voice_platform.config import ApiSettings
from voice_platform.db.engine import Database
from voice_platform.db.models import Organization, OrganizationMember, User
from voice_platform.enums import MemberRole

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
BACKEND_DIR = Path(__file__).resolve().parents[1]
ADMIN_PASSWORD = "admin-password-123"
VIEWER_PASSWORD = "viewer-password-123"
OTHER_PASSWORD = "other-password-123"
ORIGIN = "http://localhost:3000"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        if "integration" in item.path.parts:
            item.add_marker(pytest.mark.integration)
            if not TEST_DATABASE_URL:
                item.add_marker(pytest.mark.skip(reason="TEST_DATABASE_URL not set"))


@pytest.fixture(scope="session")
def settings(tmp_path_factory: pytest.TempPathFactory) -> ApiSettings:
    assert TEST_DATABASE_URL
    return api_settings(
        database_url=TEST_DATABASE_URL,
        storage_local_dir=str(tmp_path_factory.mktemp("storage")),
    )


@pytest.fixture(scope="session")
async def migrated(settings: ApiSettings) -> None:
    from alembic import command
    from alembic.config import Config

    db = Database(settings)
    async with db.engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    await db.dispose()
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["database_url"] = settings.sqlalchemy_url
    config.attributes["configure_logger"] = False
    # Alembic's env.py runs its own event loop; run it outside ours.
    await asyncio.to_thread(command.upgrade, config, "head")


@pytest.fixture(scope="session")
async def db(settings: ApiSettings, migrated: None) -> AsyncIterator[Database]:
    database = Database(settings)
    yield database
    await database.dispose()


@pytest.fixture
async def clean_db(db: Database) -> Database:
    async with db.session() as session:
        await session.execute(
            text(
                "TRUNCATE call_errors, call_tool_calls, call_turns, calls, call_config_snapshots,"
                " user_sessions, organization_members, users, organizations"
            )
        )
    return db


async def _create_user(
    db: Database,
    email: str,
    password: str,
    *,
    memberships: tuple[tuple[Organization, MemberRole], ...] = (),
    platform_admin: bool = False,
) -> User:
    async with db.session() as session:
        user = User(
            email=email,
            password_hash=hash_password(password),
            is_platform_admin=platform_admin,
            is_active=True,
        )
        session.add(user)
        await session.flush()
        for organization, role in memberships:
            session.add(
                OrganizationMember(organization_id=organization.id, user_id=user.id, role=role)
            )
    return user


@pytest.fixture
async def orgs(clean_db: Database) -> dict[str, Organization]:
    """Two tenants: the users fixture works in "acme"; "globex" is someone else's."""
    async with clean_db.session() as session:
        created = {slug: Organization(name=slug.title(), slug=slug) for slug in ("acme", "globex")}
        session.add_all(created.values())
    return created


@pytest.fixture
async def users(clean_db: Database, orgs: dict[str, Organization]) -> dict[str, User]:
    acme, globex = orgs["acme"], orgs["globex"]
    return {
        "admin": await _create_user(
            clean_db, "admin@example.com", ADMIN_PASSWORD, memberships=((acme, MemberRole.OWNER),)
        ),
        "viewer": await _create_user(
            clean_db,
            "viewer@example.com",
            VIEWER_PASSWORD,
            memberships=((acme, MemberRole.VIEWER),),
        ),
        "outsider": await _create_user(
            clean_db,
            "outsider@example.com",
            OTHER_PASSWORD,
            memberships=((globex, MemberRole.OWNER),),
        ),
        "platform": await _create_user(
            clean_db, "platform@example.com", OTHER_PASSWORD, platform_admin=True
        ),
    }


@pytest.fixture
async def app_client(settings: ApiSettings, clean_db: Database) -> AsyncIterator[httpx.AsyncClient]:
    from voice_platform.api.app import create_app

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", headers={"origin": ORIGIN}
        ) as client:
            yield client


async def login(client: httpx.AsyncClient, email: str, password: str) -> httpx.Response:
    return await client.post("/api/auth/login", json={"email": email, "password": password})
