"""LiveKit server webhooks. Authenticated by LiveKit's signed JWT, not by user session."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, status
from livekit import api as lkapi

from voice_platform.api.deps import SessionDep, SettingsDep
from voice_platform.calls.repository import CallRepository

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


@router.post("/livekit", status_code=status.HTTP_204_NO_CONTENT, include_in_schema=False)
async def livekit_webhook(request: Request, session: SessionDep, settings: SettingsDep) -> None:
    receiver = lkapi.WebhookReceiver(
        lkapi.TokenVerifier(
            settings.livekit_api_key, settings.livekit_api_secret.get_secret_value()
        )
    )
    body = (await request.body()).decode()
    try:
        event = receiver.receive(body, request.headers.get("authorization", ""))
    except Exception as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid webhook signature") from exc
    if event.event == "room_finished" and event.room.name:
        # Safety net for agent crashes: the agent normally finalizes the call itself.
        closed = await CallRepository(session).abandon_room(event.room.name)
        if closed:
            logger.warning("Room %s finished without call finalization", event.room.name)
