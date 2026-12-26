"""Analytics worker: a Postgres-backed job queue, no extra infrastructure.

Each loop iteration:
1. closes calls that were never finalized (caller never joined, or the agent worker died),
2. returns jobs stuck in RUNNING (a crashed analytics worker) to the queue,
3. claims due calls with SELECT ... FOR UPDATE SKIP LOCKED (safe with many replicas) and
   analyzes them, retrying with exponential backoff up to ANALYTICS_MAX_ATTEMPTS.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import uuid
from datetime import timedelta

from voice_platform.analytics.analyzer import analyze, build_transcript
from voice_platform.calls.repository import CallRepository
from voice_platform.config import AnalyticsSettings, get_analytics_settings
from voice_platform.db.base import utcnow
from voice_platform.db.engine import Database
from voice_platform.logging_setup import bind_call_id, configure_logging
from voice_platform.providers import build_llm

logger = logging.getLogger(__name__)


class AnalyticsWorker:
    def __init__(self, settings: AnalyticsSettings, db: Database) -> None:
        self.settings = settings
        self.db = db
        spec = settings.analytics_llm_spec
        self.llm = build_llm(spec, settings.key_for(spec.provider))
        self._stopping = asyncio.Event()

    def stop(self) -> None:
        self._stopping.set()

    async def run_forever(self) -> None:
        logger.info("Analytics worker started")
        while not self._stopping.is_set():
            try:
                await self.run_once()
            except Exception:
                logger.exception("Analytics iteration failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    self._stopping.wait(), self.settings.analytics_poll_interval_seconds
                )
        logger.info("Analytics worker stopped")

    async def run_once(self) -> int:
        """One sweep + one batch. Returns the number of calls analyzed (for tests)."""
        s = self.settings
        now = utcnow()
        async with self.db.session() as session:
            repo = CallRepository(session)
            abandoned = await repo.abandon_stale(
                pending_before=now - timedelta(minutes=s.call_pending_timeout_minutes),
                started_before=now - timedelta(minutes=s.call_max_duration_minutes),
                room_finished_before=now - timedelta(minutes=s.call_finalize_grace_minutes),
            )
            requeued = await repo.requeue_stuck_analysis(
                now - timedelta(minutes=s.analytics_running_timeout_minutes)
            )
            claimed = await repo.claim_for_analysis(s.analytics_batch_size)
        if abandoned or requeued:
            logger.info(
                "Housekeeping: %d calls abandoned, %d analyses requeued", abandoned, requeued
            )
        for call_id in claimed:
            await self._process(call_id)
        return len(claimed)

    async def _process(self, call_id: uuid.UUID) -> None:
        bind_call_id(str(call_id))
        async with self.db.session() as session:
            detail = await CallRepository(session).get_detail(call_id)
        if detail is None:
            return
        call = detail.call
        try:
            result = await analyze(
                self.llm, build_transcript(call, detail.turns, detail.tool_calls)
            )
        except Exception as exc:
            attempts = call.analysis_attempts
            retry = attempts < self.settings.analytics_max_attempts
            delay = (
                timedelta(seconds=self.settings.analytics_retry_base_seconds * 2 ** (attempts - 1))
                if retry
                else None
            )
            logger.warning(
                "Analysis attempt %d failed (%s); %s",
                attempts,
                exc,
                f"retrying in {delay}" if delay else "giving up",
            )
            async with self.db.session() as session:
                await CallRepository(session).fail_analysis(call_id, str(exc), retry_after=delay)
            return
        async with self.db.session() as session:
            await CallRepository(session).save_analysis(call_id, result.model_dump())
        logger.info("Call analyzed")


async def _main() -> None:
    settings = get_analytics_settings()
    configure_logging(settings.log_level, settings.log_format)
    db = Database(settings)
    worker = AnalyticsWorker(settings, db)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.stop)
    try:
        await worker.run_forever()
    finally:
        await db.dispose()


def run() -> None:
    asyncio.run(_main())
