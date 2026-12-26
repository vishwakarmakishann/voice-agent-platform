"""Shared fixtures. Integration tests need TEST_DATABASE_URL pointing at a disposable database:
the schema is dropped and re-created from migrations at the start of the run."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from tests.factories import agent_definition, api_settings
from voice_platform.agent_definitions.repository import AgentRepository
from voice_platform.api.app import create_app
from voice_platform.auth.passwords import hash_password
from voice_platform.config import ApiSettings
from voice_platform.db.base import utcnow
from voice_platform.db.engine import Database
from voice_platform.db.models import Organization, OrganizationMember, User
from voice_platform.enums import MemberRole
from voice_platform.workers import record_heartbeat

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
                " agent_versions, agents, tools, builtin_tool_settings, agent_workers,"
                " user_sessions,"
                " organization_members, users, organizations"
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


@dataclass(frozen=True)
class AgentRef:
    id: uuid.UUID
    version_id: uuid.UUID  # the published version


@pytest.fixture
async def agents(
    clean_db: Database, orgs: dict[str, Organization], users: dict[str, User]
) -> dict[str, AgentRef]:
    """A published agent in each organization, created by its owner."""
    created: dict[str, AgentRef] = {}
    for slug, owner in (("acme", users["admin"]), ("globex", users["outsider"])):
        async with clean_db.session() as session:
            repo = AgentRepository(session, orgs[slug].id)
            agent = await repo.create("Support", agent_definition(), owner.id)
            draft = await repo.draft(agent)
            assert draft is not None
            version = await repo.publish(
                agent,
                expected_revision=draft.revision,
                notes=None,
                user_id=owner.id,
                tool_snapshots=[],
                builtin_tool_settings={},
            )
            created[slug] = AgentRef(agent.id, version.id)
    return created


@pytest.fixture
async def agent_online(clean_db: Database, settings: ApiSettings) -> str:
    """A registered agent worker that has just reported in, so calls can start."""
    async with clean_db.session() as session:
        await record_heartbeat(
            session, "AW_test", agent_name=settings.agent_name, host="test", started_at=utcnow()
        )
    return "AW_test"


@pytest.fixture
async def api_app(settings: ApiSettings, clean_db: Database) -> AsyncIterator[FastAPI]:
    """The API with its lifespan running (tests may replace parts of `app.state`)."""
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def app_client(api_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api_app),
        base_url="http://testserver",
        headers={"origin": ORIGIN},
    ) as client:
        yield client


async def login(client: httpx.AsyncClient, email: str, password: str) -> httpx.Response:
    return await client.post("/api/auth/login", json={"email": email, "password": password})
