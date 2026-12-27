"""All database access for calls. Used by the API, the agent's persistence writer and analytics."""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import ColumnElement, Text, Update, and_, cast, func, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from voice_platform.calls.config_snapshot import CallConfig
from voice_platform.db.base import utcnow
from voice_platform.db.models import (
    Call,
    CallConfigSnapshot,
    CallError,
    CallToolCall,
    CallTurn,
)
from voice_platform.enums import AnalysisStatus, CallChannel, CallStatus, EndReason, TurnRole

DeletedFilter = Literal["exclude", "only", "include"]
_OPEN_STATUSES = (CallStatus.PENDING, CallStatus.IN_PROGRESS)


# ---------------------------------------------------------------------------
# Value objects
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class TurnData:
    position: int
    role: TurnRole
    text: str
    interrupted: bool = False
    offset_ms: int | None = None
    transcription_delay_ms: float | None = None
    end_of_turn_delay_ms: float | None = None
    llm_ttft_ms: float | None = None
    tts_ttfb_ms: float | None = None
    e2e_latency_ms: float | None = None


@dataclass(slots=True)
class CallOutcome:
    status: CallStatus
    end_reason: EndReason
    ended_at: datetime
    duration_ms: int | None
    analysis_status: AnalysisStatus
    llm_input_tokens: int | None = None
    llm_output_tokens: int | None = None
    tts_characters: int | None = None
    stt_audio_seconds: float | None = None
    # Set when LiveKit's usage report shows which model(s) answered; otherwise the values recorded
    # at call start (the configured primary model) are kept.
    llm_provider: str | None = None
    llm_model: str | None = None
    recording_key: str | None = None
    recording_content_type: str | None = None
    recording_size_bytes: int | None = None


@dataclass(slots=True)
class CallFilters:
    status: CallStatus | None = None
    channel: CallChannel | None = None
    query: str | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    has_errors: bool = False
    deleted: DeletedFilter = "exclude"
    agent_id: uuid.UUID | None = None


@dataclass
class CallRecord:
    """A call with everything recorded about it."""

    call: Call
    turns: list[CallTurn]
    tool_calls: list[CallToolCall]
    errors: list[CallError]
    config: CallConfig | None  # None for calls recorded before configurations were


def encode_cursor(call: Call) -> str:
    raw = f"{call.created_at.isoformat()}|{call.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        created, call_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        return datetime.fromisoformat(created), uuid.UUID(call_id)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("Invalid cursor") from exc


class CallRepository:
    """The system view of calls across all organizations, for the agent, the analytics worker and
    LiveKit webhooks. User-facing reads go through `OrgCallRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self.db = session

    # -- lifecycle (agent) ----------------------------------------------------

    async def get(self, call_id: uuid.UUID) -> Call | None:
        return await self.db.get(Call, call_id)

    async def start_call(
        self,
        call_id: uuid.UUID,
        *,
        room_name: str,
        channel: CallChannel,
        organization_id: uuid.UUID,
        started_at: datetime,
        agent_id: uuid.UUID | None,
        agent_version_id: uuid.UUID,
        participant_identity: str | None,
        models: dict[str, str],
        config: CallConfig,
    ) -> None:
        """Mark the call in progress. Creates the row if it does not exist (e.g. SIP calls)."""
        call = await self.db.get(Call, call_id)
        if call is not None and call.organization_id != organization_id:
            raise ValueError(f"Call {call_id} belongs to another organization than its job")
        if call is None:
            call = Call(
                id=call_id,
                organization_id=organization_id,
                room_name=room_name,
                channel=channel,
                status=CallStatus.PENDING,
                analysis_status=AnalysisStatus.NOT_REQUESTED,
            )
            self.db.add(call)
        call.status = CallStatus.IN_PROGRESS
        call.started_at = started_at
        call.participant_identity = participant_identity
        call.agent_id = agent_id
        call.agent_version_id = agent_version_id
        for field, value in models.items():
            setattr(call, field, value)
        call.config_snapshot_id = await self._snapshot_id(organization_id, config)

    async def _snapshot_id(self, organization_id: uuid.UUID, config: CallConfig) -> uuid.UUID:
        """The stored snapshot of `config` in the organization, created on first use."""
        content_hash = config.content_hash()
        # DO NOTHING waits for a concurrent insert of the same snapshot, so the SELECT finds it.
        inserted = await self.db.scalar(
            pg_insert(CallConfigSnapshot)
            .values(
                id=uuid.uuid4(),
                organization_id=organization_id,
                content_hash=content_hash,
                config=config.model_dump(mode="json"),
            )
            .on_conflict_do_nothing(index_elements=["organization_id", "content_hash"])
            .returning(CallConfigSnapshot.id)
        )
        if inserted is not None:
            return inserted
        existing = await self.db.scalar(
            select(CallConfigSnapshot.id).where(
                CallConfigSnapshot.organization_id == organization_id,
                CallConfigSnapshot.content_hash == content_hash,
            )
        )
        if existing is None:
            raise RuntimeError(f"Config snapshot {content_hash} is missing after insert")
        return existing

    async def add_turn(self, call_id: uuid.UUID, turn: TurnData) -> None:
        self.db.add(CallTurn(call_id=call_id, **_as_dict(turn)))
        await self.db.execute(
            update(Call).where(Call.id == call_id).values(turn_count=Call.turn_count + 1)
        )

    async def add_tool_call(
        self,
        call_id: uuid.UUID,
        *,
        after_position: int,
        name: str,
        arguments: Any,
        output: str | None,
        is_error: bool,
        duration_ms: float | None = None,
        http_status: int | None = None,
    ) -> None:
        """Record a tool call; `duration_ms` and `http_status` exist for HTTP tools only."""
        self.db.add(
            CallToolCall(
                call_id=call_id,
                after_position=after_position,
                name=name,
                arguments=arguments,
                output=output,
                is_error=is_error,
                duration_ms=duration_ms,
                http_status=http_status,
            )
        )

    async def add_error(
        self, call_id: uuid.UUID, *, source: str, message: str, recoverable: bool
    ) -> None:
        self.db.add(
            CallError(call_id=call_id, source=source, message=message, recoverable=recoverable)
        )
        await self.db.execute(
            update(Call).where(Call.id == call_id).values(error_count=Call.error_count + 1)
        )

    async def finalize(self, call_id: uuid.UUID, outcome: CallOutcome) -> None:
        avg_e2e = (
            select(func.avg(CallTurn.e2e_latency_ms))
            .where(CallTurn.call_id == call_id)
            .scalar_subquery()
        )
        values = _as_dict(outcome)
        for keep_if_unknown in ("llm_provider", "llm_model"):
            if values[keep_if_unknown] is None:
                del values[keep_if_unknown]
        values["analysis_available_at"] = (
            outcome.ended_at if outcome.analysis_status is AnalysisStatus.PENDING else None
        )
        await self.db.execute(
            update(Call).where(Call.id == call_id).values(**values, avg_e2e_latency_ms=avg_e2e)
        )

    async def mark_room_finished(self, room_name: str) -> int:
        """Record when LiveKit closed the call's room. Returns rows changed.

        The room usually closes moments *before* the agent writes the outcome (the agent deletes
        the room on hang-up, then finalizes), so this must not decide the call's status itself.
        """
        changed = await _update_calls(
            self.db,
            update(Call)
            .where(Call.room_name == room_name, Call.room_finished_at.is_(None))
            .values(room_finished_at=utcnow()),
        )
        return len(changed)

    async def mark_agent_joined(self, room_name: str) -> int:
        """Record when the agent joined the call's room. Returns rows changed."""
        changed = await _update_calls(
            self.db,
            update(Call)
            .where(Call.room_name == room_name, Call.agent_joined_at.is_(None))
            .values(agent_joined_at=utcnow()),
        )
        return len(changed)

    async def fail_without_agent(self, room_name: str) -> int:
        """End a call whose room closed before any agent joined: no agent will finalize it.
        Returns rows changed."""
        changed = await _update_calls(
            self.db,
            update(Call)
            .where(
                Call.room_name == room_name,
                Call.status == CallStatus.PENDING,
                Call.agent_joined_at.is_(None),
            )
            .values(
                status=CallStatus.FAILED,
                end_reason=EndReason.NO_AGENT,
                ended_at=utcnow(),
                analysis_status=AnalysisStatus.SKIPPED,
            ),
        )
        return len(changed)

    async def abandon_stale(
        self,
        *,
        pending_before: datetime,
        started_before: datetime,
        room_finished_before: datetime,
    ) -> int:
        """Close calls the agent will never finalize. Returns rows changed.

        That is: calls whose caller never joined, that ran past the maximum call duration, or
        whose room finished longer ago than the agent's finalize budget.
        """
        changed = await _update_calls(
            self.db,
            update(Call)
            .where(
                or_(
                    and_(Call.status == CallStatus.PENDING, Call.created_at < pending_before),
                    and_(Call.status == CallStatus.IN_PROGRESS, Call.started_at < started_before),
                    and_(
                        Call.status.in_(_OPEN_STATUSES),
                        Call.room_finished_at < room_finished_before,
                    ),
                )
            )
            .values(
                status=CallStatus.ABANDONED,
                end_reason=EndReason.ABANDONED,
                ended_at=utcnow(),
                analysis_status=AnalysisStatus.SKIPPED,
            ),
        )
        return len(changed)

    # -- analytics queue ------------------------------------------------------

    async def get_detail(self, call_id: uuid.UUID) -> CallRecord | None:
        call = await self.db.get(Call, call_id)
        return await _with_children(self.db, call) if call is not None else None

    async def claim_for_analysis(self, batch_size: int) -> list[uuid.UUID]:
        """Atomically move up to `batch_size` due calls to RUNNING. Safe with many workers."""
        due = (
            select(Call.id)
            .where(
                Call.analysis_status == AnalysisStatus.PENDING,
                Call.analysis_available_at <= utcnow(),
                Call.deleted_at.is_(None),
            )
            .order_by(Call.analysis_available_at)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
        result = await self.db.execute(
            update(Call)
            .where(Call.id.in_(due.scalar_subquery()))
            .values(
                analysis_status=AnalysisStatus.RUNNING,
                analysis_attempts=Call.analysis_attempts + 1,
                updated_at=utcnow(),
            )
            .returning(Call.id)
        )
        return list(result.scalars().all())

    async def requeue_stuck_analysis(self, running_before: datetime) -> int:
        """Return RUNNING jobs whose worker died back to the queue."""
        changed = await _update_calls(
            self.db,
            update(Call)
            .where(Call.analysis_status == AnalysisStatus.RUNNING, Call.updated_at < running_before)
            .values(analysis_status=AnalysisStatus.PENDING, analysis_available_at=utcnow()),
        )
        return len(changed)

    async def save_analysis(self, call_id: uuid.UUID, values: dict[str, Any]) -> None:
        await self.db.execute(
            update(Call)
            .where(Call.id == call_id)
            .values(
                **values,
                analysis_status=AnalysisStatus.COMPLETED,
                analysis_error=None,
                analyzed_at=utcnow(),
            )
        )

    async def fail_analysis(
        self, call_id: uuid.UUID, error: str, *, retry_after: timedelta | None
    ) -> None:
        await self.db.execute(
            update(Call)
            .where(Call.id == call_id)
            .values(
                analysis_status=AnalysisStatus.PENDING if retry_after else AnalysisStatus.FAILED,
                analysis_available_at=utcnow() + retry_after if retry_after else None,
                analysis_error=error[:2000],
            )
        )


class OrgCallRepository:
    """Calls as one organization sees them. Every query is scoped to `organization_id`; the API
    uses only this class, so a call of another organization behaves as if it did not exist."""

    def __init__(self, session: AsyncSession, organization_id: uuid.UUID) -> None:
        self.db = session
        self.organization_id = organization_id

    @property
    def _in_org(self) -> ColumnElement[bool]:
        return Call.organization_id == self.organization_id

    async def create_web_call(
        self,
        room_name: str,
        created_by_user_id: uuid.UUID | None,
        *,
        agent_id: uuid.UUID,
        agent_version_id: uuid.UUID,
    ) -> Call:
        call = Call(
            organization_id=self.organization_id,
            agent_id=agent_id,
            agent_version_id=agent_version_id,
            room_name=room_name,
            channel=CallChannel.WEB,
            created_by_user_id=created_by_user_id,
            status=CallStatus.PENDING,
            analysis_status=AnalysisStatus.NOT_REQUESTED,
        )
        self.db.add(call)
        await self.db.flush()
        return call

    async def get(self, call_id: uuid.UUID) -> Call | None:
        return await self.db.scalar(select(Call).where(Call.id == call_id, self._in_org))

    async def get_detail(self, call_id: uuid.UUID) -> CallRecord | None:
        call = await self.db.scalar(
            select(Call)
            .where(Call.id == call_id, self._in_org)
            .options(selectinload(Call.agent), selectinload(Call.agent_version))
        )
        return await _with_children(self.db, call) if call is not None else None

    async def list_calls(
        self, filters: CallFilters, *, limit: int, cursor: str | None
    ) -> tuple[list[Call], str | None]:
        stmt = select(Call).where(self._in_org).options(selectinload(Call.agent))
        if filters.agent_id:
            stmt = stmt.where(Call.agent_id == filters.agent_id)
        if filters.deleted == "exclude":
            stmt = stmt.where(Call.deleted_at.is_(None))
        elif filters.deleted == "only":
            stmt = stmt.where(Call.deleted_at.is_not(None))
        if filters.status:
            stmt = stmt.where(Call.status == filters.status)
        if filters.channel:
            stmt = stmt.where(Call.channel == filters.channel)
        if filters.created_from:
            stmt = stmt.where(Call.created_at >= filters.created_from)
        if filters.created_to:
            stmt = stmt.where(Call.created_at < filters.created_to)
        if filters.has_errors:
            stmt = stmt.where(Call.error_count > 0)
        if filters.query:
            like = f"%{_escape_like(filters.query)}%"
            stmt = stmt.where(
                or_(
                    Call.room_name.ilike(like, escape="\\"),
                    Call.participant_identity.ilike(like, escape="\\"),
                    Call.summary.ilike(like, escape="\\"),
                    cast(Call.id, Text).ilike(like, escape="\\"),
                )
            )
        if cursor:
            created, call_id = decode_cursor(cursor)
            stmt = stmt.where(tuple_(Call.created_at, Call.id) < tuple_(created, call_id))
        stmt = stmt.order_by(Call.created_at.desc(), Call.id.desc()).limit(limit + 1)
        rows = list((await self.db.scalars(stmt)).all())
        next_cursor = encode_cursor(rows[limit - 1]) if len(rows) > limit else None
        return rows[:limit], next_cursor

    async def set_deleted(self, call_id: uuid.UUID, deleted: bool) -> bool:
        changed = await _update_calls(
            self.db,
            update(Call)
            .where(Call.id == call_id, self._in_org)
            .values(deleted_at=utcnow() if deleted else None),
        )
        return bool(changed)

    async def request_analysis(self, call_id: uuid.UUID) -> bool:
        """Queue a finished call for (re-)analysis. Returns False if the call is still open."""
        changed = await _update_calls(
            self.db,
            update(Call)
            .where(Call.id == call_id, self._in_org, Call.status.not_in(_OPEN_STATUSES))
            .values(
                analysis_status=AnalysisStatus.PENDING,
                analysis_attempts=0,
                analysis_error=None,
                analysis_available_at=utcnow(),
            ),
        )
        return bool(changed)

    async def stats(self, created_from: datetime, created_to: datetime) -> dict[str, Any]:
        in_range = and_(
            self._in_org,
            Call.created_at >= created_from,
            Call.created_at < created_to,
            Call.deleted_at.is_(None),
        )

        status_rows = await self.db.execute(
            select(Call.status, func.count()).where(in_range).group_by(Call.status)
        )
        avg_duration = await self.db.scalar(
            select(func.avg(Call.duration_ms)).where(in_range, Call.status == CallStatus.COMPLETED)
        )

        def _breakdown(column: Any) -> Any:
            return (
                select(column, func.count())
                .where(in_range, Call.analysis_status == AnalysisStatus.COMPLETED)
                .group_by(column)
            )

        sentiment = await self.db.execute(_breakdown(Call.sentiment))
        resolution = await self.db.execute(_breakdown(Call.resolution))
        satisfaction = await self.db.execute(_breakdown(Call.satisfaction))

        latency: dict[str, dict[str, float | None]] = {}
        for name, column in (
            ("transcription_delay_ms", CallTurn.transcription_delay_ms),
            ("end_of_turn_delay_ms", CallTurn.end_of_turn_delay_ms),
            ("llm_ttft_ms", CallTurn.llm_ttft_ms),
            ("tts_ttfb_ms", CallTurn.tts_ttfb_ms),
            ("e2e_latency_ms", CallTurn.e2e_latency_ms),
        ):
            row = (
                await self.db.execute(
                    select(
                        func.avg(column),
                        func.percentile_cont(0.5).within_group(column),
                        func.percentile_cont(0.95).within_group(column),
                        func.count(column),
                    )
                    .join(Call, Call.id == CallTurn.call_id)
                    .where(in_range)
                )
            ).one()
            latency[name] = {"avg": row[0], "p50": row[1], "p95": row[2], "samples": row[3]}

        # UTC calendar days, whatever the database session's time zone is (the dashboard labels
        # the chart UTC; date_trunc would use the session's zone).
        day = func.date(func.timezone("UTC", Call.created_at))
        per_day = await self.db.execute(
            select(day, func.count()).where(in_range).group_by(day).order_by(day)
        )

        return {
            "calls_by_status": {str(k): v for k, v in status_rows.all()},
            "avg_duration_ms": avg_duration,
            "sentiment": {str(k): v for k, v in sentiment.all() if k is not None},
            "resolution": {str(k): v for k, v in resolution.all() if k is not None},
            "satisfaction": {str(k): v for k, v in satisfaction.all() if k is not None},
            "latency": latency,
            "calls_per_day": [{"day": d, "count": c} for d, c in per_day.all()],
        }


async def _update_calls(db: AsyncSession, statement: Update) -> list[uuid.UUID]:
    """Run an UPDATE on `calls` and return the ids of the rows it changed."""
    return list((await db.scalars(statement.returning(Call.id))).all())


async def _with_children(db: AsyncSession, call: Call) -> CallRecord:
    turns = await db.scalars(
        select(CallTurn).where(CallTurn.call_id == call.id).order_by(CallTurn.position)
    )
    tools = await db.scalars(
        select(CallToolCall).where(CallToolCall.call_id == call.id).order_by(CallToolCall.id)
    )
    errors = await db.scalars(
        select(CallError).where(CallError.call_id == call.id).order_by(CallError.id)
    )
    snapshot = (
        await db.get(CallConfigSnapshot, call.config_snapshot_id)
        if call.config_snapshot_id
        else None
    )
    return CallRecord(
        call=call,
        turns=list(turns.all()),
        tool_calls=list(tools.all()),
        errors=list(errors.all()),
        config=CallConfig.model_validate(snapshot.config) if snapshot else None,
    )


def _as_dict(obj: Any) -> dict[str, Any]:
    return {name: getattr(obj, name) for name in obj.__slots__}


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
