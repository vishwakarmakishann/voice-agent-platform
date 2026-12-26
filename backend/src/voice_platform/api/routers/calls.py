from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from livekit import api as lkapi

from voice_platform.agent_definitions.repository import AgentRepository
from voice_platform.api.deps import OrgCtx, OrgManager, SessionDep, SettingsDep, StorageDep
from voice_platform.api.schemas import (
    CallDetail,
    CallPage,
    CallSummary,
    StartCallRequest,
    StartCallResponse,
)
from voice_platform.calls.repository import CallFilters, DeletedFilter, OrgCallRepository
from voice_platform.db.models import Call
from voice_platform.enums import CallChannel, CallStatus
from voice_platform.workers import agent_available

router = APIRouter(prefix="/api/calls", tags=["calls"])


_DERIVED_SUMMARY_FIELDS = {"has_recording", "agent_name"}


def _summary_data(call: Call) -> dict[str, object]:
    """Summary fields of a call loaded with its agent."""
    data = {
        name: getattr(call, name)
        for name in CallSummary.model_fields
        if name not in _DERIVED_SUMMARY_FIELDS
    }
    data["has_recording"] = call.recording_key is not None
    data["agent_name"] = call.agent.name if call.agent else None
    return data


@router.post("", response_model=StartCallResponse, status_code=status.HTTP_201_CREATED)
async def start_call(
    body: StartCallRequest,
    request: Request,
    ctx: OrgCtx,
    session: SessionDep,
    settings: SettingsDep,
) -> StartCallResponse:
    """Create a call and a LiveKit token for a new, private room with the agent dispatched to it.

    Calls use the agent's published version; owners and admins can test its draft instead."""
    user = ctx.user
    request.app.state.call_limiter.check(str(user.id))
    agents = AgentRepository(session, ctx.organization.id)
    agent = await agents.get(body.agent_id)
    if agent is None or agent.archived_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
    if body.draft:
        if not ctx.can_manage:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only owners and admins can test drafts")
        version = await agents.draft(agent)
        missing = "This agent has no draft to test"
    else:
        version = await agents.published(agent)
        missing = "Publish this agent before calling it"
    if version is None:
        raise HTTPException(status.HTTP_409_CONFLICT, missing)
    if not await agent_available(session, settings.agent_name, settings.agent_stale_after_seconds):
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The voice agent is not running or is still starting. Try again in a few seconds.",
        )
    room_name = f"call-{uuid.uuid4()}"
    call = await OrgCallRepository(session, ctx.organization.id).create_web_call(
        room_name, user.id, agent_id=agent.id, agent_version_id=version.id
    )
    metadata = json.dumps(
        {
            "call_id": str(call.id),
            "organization_id": str(ctx.organization.id),
            "agent_version_id": str(version.id),
            "channel": CallChannel.WEB.value,
        }
    )
    token = (
        lkapi.AccessToken(settings.livekit_api_key, settings.livekit_api_secret.get_secret_value())
        .with_identity(f"web-{user.id}-{uuid.uuid4().hex[:8]}")
        .with_name(user.display_name or user.email)
        .with_ttl(timedelta(minutes=settings.call_token_ttl_minutes))
        .with_grants(
            lkapi.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True,
            )
        )
        .with_room_config(
            lkapi.RoomConfiguration(
                agents=[lkapi.RoomAgentDispatch(agent_name=settings.agent_name, metadata=metadata)]
            )
        )
        .to_jwt()
    )
    return StartCallResponse(
        call_id=call.id, room_name=room_name, livekit_url=settings.livekit_public_url, token=token
    )


@router.get("", response_model=CallPage)
async def list_calls(
    ctx: OrgCtx,
    session: SessionDep,
    status_: Annotated[CallStatus | None, Query(alias="status")] = None,
    channel: CallChannel | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    has_errors: bool = False,
    agent_id: uuid.UUID | None = None,
    deleted: DeletedFilter = "exclude",
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> CallPage:
    filters = CallFilters(
        status=status_,
        channel=channel,
        query=q.strip() if q and q.strip() else None,
        created_from=created_from,
        created_to=created_to,
        has_errors=has_errors,
        deleted=deleted,
        agent_id=agent_id,
    )
    try:
        rows, next_cursor = await OrgCallRepository(session, ctx.organization.id).list_calls(
            filters, limit=limit, cursor=cursor
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return CallPage(
        items=[CallSummary.model_validate(_summary_data(r)) for r in rows], next_cursor=next_cursor
    )


@router.get("/{call_id}", response_model=CallDetail)
async def get_call(call_id: uuid.UUID, ctx: OrgCtx, session: SessionDep) -> CallDetail:
    detail = await OrgCallRepository(session, ctx.organization.id).get_detail(call_id)
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")
    call = detail.call
    data = _summary_data(call)
    data.update(
        {name: getattr(call, name) for name in CallDetail.model_fields if hasattr(call, name)}
    )
    version = call.agent_version
    data.update(
        agent_version_number=version.version_number if version else None,
        agent_version_status=version.status if version else None,
        has_recording=call.recording_key is not None,
        turns=detail.turns,
        tool_calls=detail.tool_calls,
        errors=detail.errors,
        config=detail.config,
    )
    return CallDetail.model_validate(data)


@router.get("/{call_id}/recording", response_class=FileResponse)
async def get_recording(
    call_id: uuid.UUID, ctx: OrgCtx, session: SessionDep, storage: StorageDep
) -> FileResponse:
    """Stream the call recording (supports HTTP Range requests for seeking)."""
    call = await OrgCallRepository(session, ctx.organization.id).get(call_id)
    if call is None or call.recording_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recording not found")
    path = storage.local_path(call.recording_key)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recording file is missing")
    return FileResponse(
        path,
        media_type=call.recording_content_type or "application/octet-stream",
        filename=f"call-{call_id}{path.suffix}",
        content_disposition_type="inline",
    )


@router.delete("/{call_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_call(call_id: uuid.UUID, ctx: OrgManager, session: SessionDep) -> None:
    if not await OrgCallRepository(session, ctx.organization.id).set_deleted(call_id, True):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")


@router.post("/{call_id}/restore", status_code=status.HTTP_204_NO_CONTENT)
async def restore_call(call_id: uuid.UUID, ctx: OrgManager, session: SessionDep) -> None:
    if not await OrgCallRepository(session, ctx.organization.id).set_deleted(call_id, False):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")


@router.post("/{call_id}/reanalyze", status_code=status.HTTP_202_ACCEPTED)
async def reanalyze_call(call_id: uuid.UUID, ctx: OrgManager, session: SessionDep) -> None:
    if not await OrgCallRepository(session, ctx.organization.id).request_analysis(call_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Call not found or still in progress")
