"""Which agent workers are running: each registered worker records a heartbeat, and calls start
only while one is fresh (otherwise LiveKit would hold the call with no agent to send)."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from voice_platform.db.base import utcnow
from voice_platform.db.models import AgentWorker


async def record_heartbeat(
    db: AsyncSession, worker_id: str, *, agent_name: str, host: str, started_at: datetime
) -> None:
    statement = insert(AgentWorker).values(
        id=worker_id,
        agent_name=agent_name,
        host=host,
        started_at=started_at,
        last_seen_at=utcnow(),
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[AgentWorker.id], set_={"last_seen_at": statement.excluded.last_seen_at}
        )
    )


async def forget_worker(db: AsyncSession, worker_id: str) -> None:
    await db.execute(delete(AgentWorker).where(AgentWorker.id == worker_id))


async def agent_available(db: AsyncSession, agent_name: str, stale_after_seconds: float) -> bool:
    """Whether a worker for `agent_name` reported in within `stale_after_seconds`. Workers that
    stopped long ago are removed here too."""
    now = utcnow()
    await db.execute(delete(AgentWorker).where(AgentWorker.last_seen_at < now - timedelta(days=1)))
    fresh = await db.scalar(
        select(AgentWorker.id)
        .where(
            AgentWorker.agent_name == agent_name,
            AgentWorker.last_seen_at >= now - timedelta(seconds=stale_after_seconds),
        )
        .limit(1)
    )
    return fresh is not None
