"""Ordered, non-blocking database writes for one call.

The real-time voice path only enqueues. One background task applies the writes in order, each in
its own transaction, so the call row always exists before its turns. `aclose()` waits for every
queued write, and is awaited from the LiveKit `on_session_end` hook.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable

from voice_platform.calls.repository import CallRepository
from voice_platform.db.engine import Database

logger = logging.getLogger(__name__)

WriteOp = Callable[[CallRepository], Awaitable[None]]

# Transient database errors: retry after these delays (seconds), then give up and log.
DEFAULT_RETRY_DELAYS: tuple[float, ...] = (0.5, 2.0)


class CallWriter:
    def __init__(
        self,
        db: Database,
        call_id: uuid.UUID,
        retry_delays: tuple[float, ...] = DEFAULT_RETRY_DELAYS,
    ) -> None:
        self._db = db
        self.call_id = call_id
        self._retry_delays = retry_delays
        self._queue: asyncio.Queue[tuple[str, WriteOp] | None] = asyncio.Queue()
        self._closed = False
        self._task = asyncio.create_task(self._run(), name=f"call-writer-{call_id}")

    def submit(self, description: str, op: WriteOp) -> None:
        if self._closed:
            logger.warning("Dropping write after close: %s", description)
            return
        self._queue.put_nowait((description, op))

    async def _run(self) -> None:
        while (item := await self._queue.get()) is not None:
            description, op = item
            await self._apply(description, op)

    async def _apply(self, description: str, op: WriteOp) -> None:
        for attempt, delay in enumerate((*self._retry_delays, None), start=1):
            try:
                async with self._db.session() as session:
                    await op(CallRepository(session))
                return
            except Exception:
                if delay is None:
                    logger.exception(
                        "Giving up on write '%s' after %d attempts", description, attempt
                    )
                    return
                logger.warning("Write '%s' failed (attempt %d), retrying", description, attempt)
                await asyncio.sleep(delay)

    async def aclose(self, flush_timeout: float) -> bool:
        """Stop accepting writes and wait for queued ones. Returns False on timeout."""
        if not self._closed:
            self._closed = True
            self._queue.put_nowait(None)
        try:
            await asyncio.wait_for(asyncio.shield(self._task), flush_timeout)
            return True
        except TimeoutError:
            logger.error(
                "Timed out after %.0fs flushing call writes (%d still queued)",
                flush_timeout,
                self._queue.qsize(),
            )
            return False
