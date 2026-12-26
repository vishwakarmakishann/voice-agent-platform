"""Data migrations, run against a scratch database so the shared test schema is untouched."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests.conftest import BACKEND_DIR
from voice_platform.config import ApiSettings

BEFORE_ORGANIZATIONS = "7da9b83de8fc"


@pytest.fixture
async def scratch_url(settings: ApiSettings) -> AsyncIterator[str]:
    url = make_url(settings.sqlalchemy_url)
    scratch = url.set(database=f"{url.database}_migrations")
    admin = create_async_engine(url, isolation_level="AUTOCOMMIT")
    name = admin.dialect.identifier_preparer.quote(str(scratch.database))
    async with admin.connect() as conn:
        await conn.execute(text(f"DROP DATABASE IF EXISTS {name}"))
        await conn.execute(text(f"CREATE DATABASE {name}"))
    yield scratch.render_as_string(hide_password=False)
    async with admin.connect() as conn:
        await conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
    await admin.dispose()


async def _migrate(url: str, action: str, revision: str) -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.attributes["database_url"] = url
    config.attributes["configure_logger"] = False
    # Alembic's env.py runs its own event loop; run it outside ours.
    await asyncio.to_thread(getattr(command, action), config, revision)


async def _rows(engine: AsyncEngine, sql: str) -> list[tuple[object, ...]]:
    async with engine.connect() as conn:
        return [tuple(row) for row in (await conn.execute(text(sql))).all()]


async def test_existing_data_moves_into_a_default_organization(scratch_url: str) -> None:
    await _migrate(scratch_url, "upgrade", BEFORE_ORGANIZATIONS)
    engine = create_async_engine(scratch_url)
    admin_id, viewer_id, call_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash, role, is_active) VALUES"
                " (:admin, 'admin@example.com', 'x', 'admin', true),"
                " (:viewer, 'viewer@example.com', 'x', 'viewer', true)"
            ),
            {"admin": admin_id, "viewer": viewer_id},
        )
        await conn.execute(
            text(
                "INSERT INTO user_sessions (token_hash, user_id, created_at, expires_at,"
                " last_seen_at) VALUES ('h', :admin, now(), now() + interval '1 day', now())"
            ),
            {"admin": admin_id},
        )
        await conn.execute(
            text(
                "INSERT INTO calls (id, room_name, channel, status, turn_count, error_count,"
                " analysis_status, analysis_attempts)"
                " VALUES (:call, 'room', 'web', 'completed', 0, 0, 'skipped', 0)"
            ),
            {"call": call_id},
        )

    await _migrate(scratch_url, "upgrade", "head")
    [(org_id, name, slug, created_by)] = await _rows(
        engine, "SELECT id, name, slug, created_by_user_id FROM organizations"
    )
    assert (name, slug, created_by) == ("Default organization", "default", admin_id)
    members = await _rows(engine, "SELECT user_id, role FROM organization_members")
    assert sorted(members, key=str) == sorted([(admin_id, "owner"), (viewer_id, "viewer")], key=str)
    users = await _rows(engine, "SELECT id, is_platform_admin, last_organization_id FROM users")
    assert sorted(users, key=str) == sorted(
        [(admin_id, True, org_id), (viewer_id, False, org_id)], key=str
    )
    assert await _rows(engine, "SELECT organization_id FROM user_sessions") == [(org_id,)]
    assert await _rows(engine, "SELECT organization_id FROM calls") == [(org_id,)]

    await _migrate(scratch_url, "downgrade", BEFORE_ORGANIZATIONS)
    roles = await _rows(engine, "SELECT id, role FROM users")
    assert sorted(roles, key=str) == sorted([(admin_id, "admin"), (viewer_id, "viewer")], key=str)
    await engine.dispose()


async def test_an_empty_database_gets_no_default_organization(scratch_url: str) -> None:
    await _migrate(scratch_url, "upgrade", "head")
    engine = create_async_engine(scratch_url)
    assert await _rows(engine, "SELECT count(*) FROM organizations") == [(0,)]
    await engine.dispose()
