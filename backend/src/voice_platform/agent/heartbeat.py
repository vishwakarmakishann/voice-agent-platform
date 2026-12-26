"""The agent worker's heartbeat: once LiveKit has registered the worker (it can take jobs), it
records that it is alive every AGENT_HEARTBEAT_SECONDS, so the API knows calls can start."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
from typing import Any

from voice_platform.config import AgentSettings
from voice_platform.db.base import utcnow
from voice_platform.db.engine import Database
from voice_platform.workers import forget_worker, record_heartbeat

logger = logging.getLogger(__name__)


class WorkerHeartbeat:
    def __init__(self, settings: AgentSettings) -> None:
        self._settings = settings
        self._host = socket.gethostname()
        self._started_at = utcnow()
        self._task: asyncio.Task[None] | None = None
        self.worker_id: str | None = None

    def on_registered(self, worker_id: str, _server_info: Any) -> None:
        """LiveKit's `worker_registered` event (again after a reconnect, possibly a new id)."""
        if self._task is not None:
            self._task.cancel()
        self.worker_id = worker_id
        self._task = asyncio.get_running_loop().create_task(self._beat(worker_id))

    async def _beat(self, worker_id: str) -> None:
        db = Database(self._settings, pool_size=1, max_overflow=0)
        try:
            while True:
                try:
                    async with db.session() as session:
                        await record_heartbeat(
                            session,
                            worker_id,
                            agent_name=self._settings.agent_name,
                            host=self._host,
                            started_at=self._started_at,
                        )
                except Exception:
                    # Calls may be refused meanwhile; keep trying, the database may come back.
                    logger.warning("Could not record the worker heartbeat", exc_info=True)
                await asyncio.sleep(self._settings.agent_heartbeat_seconds)
        finally:
            await db.dispose()

    async def forget(self) -> None:
        """Stop reporting and remove this worker's record, so calls are refused at once."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.remove_record()

    async def remove_record(self) -> None:
        """Remove this worker's record. Used after the worker's event loop has ended (and the
        reporting with it), from a new loop."""
        if self.worker_id is None:
            return
        db = Database(self._settings, pool_size=1, max_overflow=0)
        try:
            async with db.session() as session:
                await forget_worker(session, self.worker_id)
        finally:
            await db.dispose()
