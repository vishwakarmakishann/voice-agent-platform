"""Custom room events for the web console.

Transcripts and text chat use LiveKit's built-in `lk.transcription` and `lk.chat` streams. This
topic only carries what LiveKit has no built-in for. Schema: docs/protocol.md (version 1).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from livekit import rtc

logger = logging.getLogger(__name__)

TOPIC = "app.events"
PROTOCOL_VERSION = 1
_MAX_FIELD_CHARS = 4000


class EventPublisher:
    def __init__(self, room: rtc.Room) -> None:
        self._room = room
        self._tasks: set[asyncio.Task[None]] = set()

    def publish(self, event_type: str, **fields: Any) -> None:
        payload = {"v": PROTOCOL_VERSION, "type": event_type, **fields}
        for key, value in payload.items():
            if isinstance(value, str) and len(value) > _MAX_FIELD_CHARS:
                payload[key] = value[:_MAX_FIELD_CHARS] + "…"
        task = asyncio.create_task(self._send(json.dumps(payload, default=str)))
        self._tasks.add(task)  # keep a reference until done
        task.add_done_callback(self._tasks.discard)

    async def _send(self, data: str) -> None:
        if not self._room.isconnected():
            return
        try:
            await self._room.local_participant.publish_data(data, reliable=True, topic=TOPIC)
        except Exception:
            logger.debug("Could not publish app event", exc_info=True)
