from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status

from voice_platform.api.deps import OrgCtx, SessionDep
from voice_platform.api.schemas import StatsOut
from voice_platform.calls.repository import OrgCallRepository

router = APIRouter(prefix="/api/stats", tags=["stats"])

_MAX_RANGE = timedelta(days=366)


@router.get("", response_model=StatsOut)
async def get_stats(
    ctx: OrgCtx,
    session: SessionDep,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
) -> StatsOut:
    """Aggregates over calls created in [created_from, created_to). Defaults to the last 7 days."""
    end = created_to or datetime.now(UTC)
    start = created_from or end - timedelta(days=7)
    if start >= end or end - start > _MAX_RANGE:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid date range (max 366 days)")
    data = await OrgCallRepository(session, ctx.organization.id).stats(start, end)
    return StatsOut(created_from=start, created_to=end, **data)
