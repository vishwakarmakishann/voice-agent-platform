"""Runs any kind of tool, so live calls and the dashboard's test panel behave alike."""

from __future__ import annotations

from typing import Any

import httpx

from voice_platform.tools.arguments import ToolOutcome
from voice_platform.tools.database import DatabaseConnections, run_database
from voice_platform.tools.http import run_http
from voice_platform.tools.spec import AnyToolSpec, HttpToolSpec, ToolSecret


class ToolRuntime:
    """What running tools needs: an HTTP client and, for database tools, connections kept open
    while the runtime lives (one call, or one test run). Close it with `aclose()`."""

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient,
        allow_private_networks: bool,
        max_response_bytes: int,
    ) -> None:
        self._http = http_client
        self._allow_private = allow_private_networks
        self._max_response_bytes = max_response_bytes
        self._databases = DatabaseConnections(allow_private_networks)

    async def run(
        self, key: str, spec: AnyToolSpec, secret: ToolSecret | None, arguments: dict[str, Any]
    ) -> ToolOutcome:
        """Run the tool identified by `key` (its id: connections are reused per tool)."""
        if isinstance(spec, HttpToolSpec):
            return await run_http(
                spec,
                secret,
                arguments,
                client=self._http,
                allow_private_networks=self._allow_private,
                max_response_bytes=self._max_response_bytes,
            )
        return await run_database(spec, secret, arguments, connections=self._databases, key=key)

    async def aclose(self) -> None:
        await self._databases.aclose()
