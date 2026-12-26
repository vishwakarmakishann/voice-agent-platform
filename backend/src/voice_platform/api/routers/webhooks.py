"""LiveKit server webhooks. Authenticated by LiveKit's signed JWT, not by user session."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status
from livekit import api as lkapi

from voice_platform.api.deps import SessionDep, SettingsDep
from voice_platform.calls.repository import CallRepository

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
    calls = CallRepository(session)
    if (
        event.event == "participant_joined"
        and event.room.name
        and event.participant.kind == lkapi.ParticipantInfo.AGENT
    ):
        await calls.mark_agent_joined(event.room.name)
    if event.event == "room_finished" and event.room.name:
        # Safety net for agent crashes. The agent finalizes the call itself, usually just after
        # the room closes, so only record the time here; the housekeeping sweep abandons the
        # call if no outcome arrives within the finalize grace period. A call no agent ever
        # joined will get no outcome: it fails now.
        await calls.mark_room_finished(event.room.name)
        await calls.fail_without_agent(event.room.name)
