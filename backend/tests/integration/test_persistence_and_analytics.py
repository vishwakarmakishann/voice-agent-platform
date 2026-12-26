from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update

from tests.conftest import AgentRef
from tests.factories import analytics_settings, call_config
from voice_platform.agent.persistence import CallWriter
from voice_platform.analytics import worker as worker_module
from voice_platform.analytics.analyzer import AnalysisError, AnalysisResult
from voice_platform.analytics.worker import AnalyticsWorker
from voice_platform.calls.repository import (
    CallOutcome,
    CallRepository,
    OrgCallRepository,
    TurnData,
)
from voice_platform.config import ApiSettings
from voice_platform.db.engine import Database
from voice_platform.db.models import Call, Organization
from voice_platform.enums import (
    AnalysisStatus,
    CallChannel,
    CallStatus,
    EndReason,
    Resolution,
    TurnRole,
)


async def _get(db: Database, call_id: uuid.UUID) -> Call:
    async with db.session() as session:
        call = await CallRepository(session).get(call_id)
    assert call is not None
    return call


async def test_writer_applies_writes_in_order_and_drains(
    clean_db: Database, orgs: dict[str, Organization], agents: dict[str, AgentRef]
) -> None:
    """A SIP-style call: no row exists beforehand; the first write creates it."""
    call_id = uuid.uuid4()
    org_id = orgs["acme"].id
    # The agent's own start time is stored, so started_at + offset_ms gives each turn's time.
    started_at = datetime(2026, 12, 26, 13, 16, 0, 250000, tzinfo=UTC)
    writer = CallWriter(clean_db, call_id)

    async def start(repo: CallRepository) -> None:
        await repo.start_call(
            call_id,
            room_name="sip-room",
            channel=CallChannel.SIP,
            organization_id=org_id,
            started_at=started_at,
            agent_id=agents["acme"].id,
            agent_version_id=agents["acme"].version_id,
            participant_identity="+15550100",
            models={"stt_provider": "deepgram"},
            config=call_config(),
        )

    writer.submit("start", start)
    for pos in range(1, 6):  # turns queued immediately: must never race the call row

        async def turn(repo: CallRepository, pos: int = pos) -> None:
            await repo.add_turn(
                call_id, TurnData(pos, TurnRole.USER, f"t{pos}", e2e_latency_ms=100.0 * pos)
            )

        writer.submit(f"turn {pos}", turn)

    async def end(repo: CallRepository) -> None:
        await repo.finalize(
            call_id,
            CallOutcome(
                status=CallStatus.COMPLETED,
                end_reason=EndReason.CALLER_HANGUP,
                ended_at=datetime.now(UTC),
                duration_ms=1234,
                analysis_status=AnalysisStatus.PENDING,
            ),
        )

    writer.submit("end", end)
    assert await writer.aclose(flush_timeout=10)
    writer.submit("late", end)  # dropped, no error

    call = await _get(clean_db, call_id)
    assert call.channel is CallChannel.SIP and call.status is CallStatus.COMPLETED
    assert call.organization_id == org_id
    assert call.started_at == started_at
    assert call.turn_count == 5 and call.avg_e2e_latency_ms == 300
    assert call.analysis_status is AnalysisStatus.PENDING and call.analysis_available_at


async def _start(
    db: Database, org: Organization, agent: AgentRef, *, prompt: str = "You are a test agent."
) -> uuid.UUID:
    async with db.session() as session:
        call = await OrgCallRepository(session, org.id).create_web_call(
            f"room-{uuid.uuid4()}", None, agent_id=agent.id, agent_version_id=agent.version_id
        )
        await CallRepository(session).start_call(
            call.id,
            room_name=call.room_name,
            channel=CallChannel.WEB,
            organization_id=org.id,
            started_at=datetime.now(UTC),
            agent_id=agent.id,
            agent_version_id=agent.version_id,
            participant_identity=None,
            models={},
            config=call_config(prompt=prompt),
        )
        return call.id


async def test_identical_configs_share_one_snapshot_per_organization(
    clean_db: Database, orgs: dict[str, Organization], agents: dict[str, AgentRef]
) -> None:
    acme, globex = orgs["acme"], orgs["globex"]
    first, second = (
        await _start(clean_db, acme, agents["acme"]),
        await _start(clean_db, acme, agents["acme"]),
    )
    changed = await _start(clean_db, acme, agents["acme"], prompt="A different prompt.")
    other_org = await _start(clean_db, globex, agents["globex"])
    snapshot = {
        c: (await _get(clean_db, c)).config_snapshot_id for c in (first, second, changed, other_org)
    }
    assert snapshot[first] is not None and snapshot[first] == snapshot[second]
    assert snapshot[changed] != snapshot[first]
    assert snapshot[other_org] not in (snapshot[first], snapshot[changed])  # never shared
    async with clean_db.session() as session:
        detail = await CallRepository(session).get_detail(changed)
    assert detail is not None and detail.config is not None
    assert detail.config.prompt == "A different prompt."


async def test_a_job_naming_another_organization_is_refused(
    clean_db: Database, orgs: dict[str, Organization], agents: dict[str, AgentRef]
) -> None:
    call_id = await _start(clean_db, orgs["acme"], agents["acme"])
    async with clean_db.session() as session:
        with pytest.raises(ValueError, match="another organization"):
            await CallRepository(session).start_call(
                call_id,
                room_name="r",
                channel=CallChannel.WEB,
                organization_id=orgs["globex"].id,
                started_at=datetime.now(UTC),
                agent_id=agents["globex"].id,
                agent_version_id=agents["globex"].version_id,
                participant_identity=None,
                models={},
                config=call_config(),
            )


async def test_writer_survives_a_failing_write(
    clean_db: Database, orgs: dict[str, Organization], agents: dict[str, AgentRef]
) -> None:
    call_id = uuid.uuid4()
    writer = CallWriter(clean_db, call_id, retry_delays=())

    async def broken(repo: CallRepository) -> None:
        raise RuntimeError("boom")

    async def start(repo: CallRepository) -> None:
        await repo.start_call(
            call_id,
            room_name="r",
            channel=CallChannel.WEB,
            organization_id=orgs["acme"].id,
            started_at=datetime.now(UTC),
            agent_id=agents["acme"].id,
            agent_version_id=agents["acme"].version_id,
            participant_identity=None,
            models={},
            config=call_config(),
        )

    writer.submit("broken", broken)
    writer.submit("start", start)
    assert await writer.aclose(flush_timeout=10)
    assert (await _get(clean_db, call_id)).status is CallStatus.IN_PROGRESS


async def _finished_call(
    db: Database,
    org: Organization,
    agent: AgentRef,
    *,
    analysis: AnalysisStatus = AnalysisStatus.PENDING,
) -> uuid.UUID:
    async with db.session() as session:
        repo = CallRepository(session)
        call = await OrgCallRepository(session, org.id).create_web_call(
            f"room-{uuid.uuid4()}", None, agent_id=agent.id, agent_version_id=agent.version_id
        )
        call_id = call.id
        await repo.add_turn(call_id, TurnData(1, TurnRole.USER, "Can you help?"))
        await repo.finalize(
            call_id,
            CallOutcome(
                status=CallStatus.COMPLETED,
                end_reason=EndReason.CALLER_HANGUP,
                ended_at=datetime.now(UTC) - timedelta(seconds=1),
                duration_ms=1000,
                analysis_status=analysis,
            ),
        )
    return call_id


@pytest.fixture
def analytics(settings: ApiSettings, clean_db: Database) -> AnalyticsWorker:
    s = analytics_settings(
        database_url=settings.database_url.get_secret_value(),
        analytics_max_attempts=2,
        analytics_retry_base_seconds=0.01,
    )
    return AnalyticsWorker(s, clean_db)


async def test_analytics_success(
    analytics: AnalyticsWorker,
    clean_db: Database,
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call_id = await _finished_call(clean_db, orgs["acme"], agents["acme"])
    skipped = await _finished_call(
        clean_db, orgs["acme"], agents["acme"], analysis=AnalysisStatus.SKIPPED
    )
    seen: list[str] = []

    async def fake_analyze(_: Any, transcript: str) -> AnalysisResult:
        seen.append(transcript)
        return AnalysisResult(
            summary="Asked for help.",
            sentiment="neutral",
            satisfaction="neutral",
            resolution="unresolved",
            resolution_notes="Hung up early.",
        )

    monkeypatch.setattr(worker_module, "analyze", fake_analyze)
    assert await analytics.run_once() == 1
    assert "User: Can you help?" in seen[0]
    call = await _get(clean_db, call_id)
    assert call.analysis_status is AnalysisStatus.COMPLETED
    assert call.resolution is Resolution.UNRESOLVED and call.analyzed_at
    assert (await _get(clean_db, skipped)).analysis_status is AnalysisStatus.SKIPPED
    assert await analytics.run_once() == 0


async def test_analytics_retries_then_fails(
    analytics: AnalyticsWorker,
    clean_db: Database,
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call_id = await _finished_call(clean_db, orgs["acme"], agents["acme"])

    async def failing(_: Any, __: str) -> AnalysisResult:
        raise AnalysisError("bad json")

    monkeypatch.setattr(worker_module, "analyze", failing)
    assert await analytics.run_once() == 1
    call = await _get(clean_db, call_id)
    assert call.analysis_status is AnalysisStatus.PENDING and call.analysis_attempts == 1
    import asyncio

    await asyncio.sleep(0.05)
    assert await analytics.run_once() == 1
    call = await _get(clean_db, call_id)
    assert call.analysis_status is AnalysisStatus.FAILED and "bad json" in (
        call.analysis_error or ""
    )


async def test_housekeeping_abandons_stale_calls(
    analytics: AnalyticsWorker,
    clean_db: Database,
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
) -> None:
    async with clean_db.session() as session:
        acme = OrgCallRepository(session, orgs["acme"].id)
        ag = agents["acme"]
        stale = (
            await acme.create_web_call(
                "never-joined", None, agent_id=ag.id, agent_version_id=ag.version_id
            )
        ).id
        fresh = (
            await acme.create_web_call(
                "just-created", None, agent_id=ag.id, agent_version_id=ag.version_id
            )
        ).id
        await session.execute(
            update(Call)
            .where(Call.id == stale)
            .values(created_at=datetime.now(UTC) - timedelta(hours=1))
        )
    await analytics.run_once()
    assert (await _get(clean_db, stale)).status is CallStatus.ABANDONED
    assert (await _get(clean_db, fresh)).status is CallStatus.PENDING


async def test_housekeeping_abandons_unfinalized_finished_rooms(
    analytics: AnalyticsWorker,
    clean_db: Database,
    orgs: dict[str, Organization],
    agents: dict[str, AgentRef],
) -> None:
    async with clean_db.session() as session:
        repo = CallRepository(session)
        acme = OrgCallRepository(session, orgs["acme"].id)
        ag = agents["acme"]
        crashed = (
            await acme.create_web_call(
                "room-crashed", None, agent_id=ag.id, agent_version_id=ag.version_id
            )
        ).id
        finalizing = (
            await acme.create_web_call(
                "room-finalizing", None, agent_id=ag.id, agent_version_id=ag.version_id
            )
        ).id
        for call_id, room in ((crashed, "room-crashed"), (finalizing, "room-finalizing")):
            await repo.start_call(
                call_id,
                room_name=room,
                channel=CallChannel.WEB,
                organization_id=orgs["acme"].id,
                started_at=datetime.now(UTC),
                agent_id=agents["acme"].id,
                agent_version_id=agents["acme"].version_id,
                participant_identity="web-caller",
                models={},
                config=call_config(),
            )
        await repo.mark_room_finished("room-crashed")
        await repo.mark_room_finished("room-finalizing")
        await session.execute(
            update(Call)
            .where(Call.id == crashed)
            .values(room_finished_at=datetime.now(UTC) - timedelta(hours=1))
        )
    await analytics.run_once()
    assert (await _get(clean_db, crashed)).status is CallStatus.ABANDONED
    # Within the grace period the agent may still write the outcome.
    assert (await _get(clean_db, finalizing)).status is CallStatus.IN_PROGRESS
