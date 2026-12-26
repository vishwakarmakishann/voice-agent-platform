"""Runs a database tool: the owner's read-only query, with the model's arguments bound as values;
the rows become the text the model receives. Used by live calls and the dashboard's test panel.

Safety: the model never writes SQL; arguments are type-checked and sent as bound parameters;
queries run in a read-only transaction with a statement timeout and a row limit; private and
internal hosts are refused unless explicitly allowed. Give the tool a database login that can
only read what the agent needs.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import asyncpg

from voice_platform.tools.arguments import (
    ToolInputError,
    ToolOutcome,
    check_destination,
    clip,
    validate_arguments,
)
from voice_platform.tools.spec import DatabaseToolSpec, ToolSecret


async def _connect(
    spec: DatabaseToolSpec, secret: ToolSecret | None, allow_private_networks: bool
) -> asyncpg.Connection:
    if secret is None or secret.password is None:
        raise ToolInputError("The tool's database password is not configured")
    c = spec.connection
    await check_destination(c.host, c.port, allow_private_networks)
    try:
        connection: asyncpg.Connection = await asyncpg.connect(
            host=c.host,
            port=c.port,
            database=c.database,
            user=c.username,
            password=secret.password,
            ssl=c.ssl,
            timeout=spec.timeout_seconds,
            # A second guard besides the read-only transaction, and a server-side time limit.
            server_settings={
                "application_name": "voice-platform-tool",
                "default_transaction_read_only": "on",
                "statement_timeout": str(int(spec.timeout_seconds * 1000)),
            },
        )
    except (asyncpg.InvalidPasswordError, asyncpg.InvalidAuthorizationSpecificationError) as exc:
        raise ToolInputError("The database refused the tool's login") from exc
    except asyncpg.InvalidCatalogNameError as exc:
        raise ToolInputError(f"The database {c.database!r} does not exist") from exc
    except (OSError, TimeoutError, asyncpg.PostgresError) as exc:
        raise ToolInputError("The database could not be reached") from exc
    return connection


class DatabaseConnections:
    """One connection per database tool for the length of a call, opened on first use: later
    lookups skip the connection setup. One query at a time per connection."""

    def __init__(self, allow_private_networks: bool) -> None:
        self._allow_private = allow_private_networks
        self._connections: dict[str, asyncpg.Connection] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def lock(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())

    async def get(
        self, key: str, spec: DatabaseToolSpec, secret: ToolSecret | None
    ) -> asyncpg.Connection:
        connection = self._connections.get(key)
        if connection is None or connection.is_closed():
            connection = await _connect(spec, secret, self._allow_private)
            self._connections[key] = connection
        return connection

    def discard(self, key: str) -> None:
        connection = self._connections.pop(key, None)
        if connection is not None:
            connection.terminate()

    async def aclose(self) -> None:
        connections, self._connections = list(self._connections.values()), {}
        for connection in connections:
            await connection.close(timeout=5)


def _rows_text(rows: list[asyncpg.Record], limit: int) -> str:
    if not rows:
        return "No rows matched."
    shown = [dict(row) for row in rows[:limit]]
    # Numbers, dates and ids as text: what a voice agent reads out.
    text = json.dumps(shown, ensure_ascii=False, default=str)
    if len(rows) > limit:
        text += f"\n(Only the first {limit} rows are shown.)"
    return text


async def run_database(
    spec: DatabaseToolSpec,
    secret: ToolSecret | None,
    arguments: dict[str, Any],
    *,
    connections: DatabaseConnections,
    key: str,
) -> ToolOutcome:
    """Run the tool's query with `arguments`, on the connection `connections` keeps for `key`."""
    started = time.monotonic()

    def outcome(output: str, ok: bool) -> ToolOutcome:
        return ToolOutcome(output, ok, None, round((time.monotonic() - started) * 1000, 1))

    try:
        values = validate_arguments(spec, arguments)
    except ToolInputError as exc:
        return outcome(str(exc), ok=False)
    sql, order = spec.compiled()
    bound = [values.get(name) for name in order]  # optional parameters not given are NULL

    async with connections.lock(key):
        try:
            async with asyncio.timeout(spec.timeout_seconds * 2):  # connecting plus the query
                connection = await connections.get(key, spec, secret)
                async with connection.transaction(readonly=True):
                    cursor = await connection.cursor(sql, *bound)
                    rows = await cursor.fetch(spec.max_rows + 1)
        except ToolInputError as exc:
            return outcome(str(exc), ok=False)
        except (TimeoutError, asyncpg.QueryCanceledError):
            connections.discard(key)
            return outcome(f"The query took longer than {spec.timeout_seconds:g} seconds", ok=False)
        except asyncpg.PostgresError as exc:
            return outcome(f"The query failed: {exc}", ok=False)
        except (OSError, asyncpg.InterfaceError):
            connections.discard(key)  # the connection broke; the next call reconnects
            return outcome("The database connection was lost", ok=False)
    return outcome(clip(_rows_text(rows, spec.max_rows), spec.max_chars), ok=True)
