"""CallController: everything that happens during one call, as one object.

Lifecycle:
1. `start()` (from the LiveKit entrypoint) connects, builds the pipeline, wires events and starts
   the AgentSession. Persistence is queued through `CallWriter`, never awaited on the audio path.
2. The session closes: the caller hangs up, the agent uses `end_call` or ends the call because
   speech recognition is unavailable, an error, or worker shutdown.
3. `finalize()` (from LiveKit's `on_session_end` hook, which runs after the session and its
   recorder are closed) stores the recording, writes the outcome and drains the writer.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from livekit import rtc
from livekit.agents import (
    DEFAULT_API_CONNECT_OPTIONS,
    Agent,
    AgentSession,
    AutoSubscribe,
    JobContext,
    SessionConnectOptions,
    inference,
    llm,
    room_io,
)
from livekit.agents.metrics import LLMModelUsage, STTModelUsage, TTSModelUsage
from livekit.agents.voice.agent_session import RecordingOptions
from livekit.agents.voice.events import (
    CloseEvent,
    CloseReason,
    ConversationItemAddedEvent,
    ErrorEvent,
    FunctionToolsExecutedEvent,
)

from voice_platform.agent.custom_tools import ToolRun, build_custom_tools
from voice_platform.agent.events import EventPublisher
from voice_platform.agent.persistence import CallWriter
from voice_platform.agent.tools import build_tools
from voice_platform.agent_definitions.definition import AgentDefinition, TurnHandling
from voice_platform.agent_definitions.repository import load_version_for_call
from voice_platform.calls.config_snapshot import CallConfig, CustomToolConfig
from voice_platform.calls.repository import CallOutcome, CallRepository, TurnData
from voice_platform.config import AgentSettings
from voice_platform.db.engine import Database
from voice_platform.enums import AnalysisStatus, CallChannel, CallStatus, EndReason, TurnRole
from voice_platform.logging_setup import bind_call_id
from voice_platform.providers import build_pipeline
from voice_platform.storage import Storage, recording_key
from voice_platform.tools.repository import CallTools, load_call_tools
from voice_platform.tools.runtime import ToolRuntime
from voice_platform.tools.secrets import SecretBox

logger = logging.getLogger(__name__)

# Where LiveKit Agents' built-in recorder writes the session audio (stereo Ogg/Opus: caller on one
# channel, agent on the other). Verified for livekit-agents 1.9.x; the version is pinned.
_RECORDING_FILENAME = "audio.ogg"

_CLOSE_REASON_OUTCOME: dict[CloseReason, tuple[CallStatus, EndReason]] = {
    CloseReason.PARTICIPANT_DISCONNECTED: (CallStatus.COMPLETED, EndReason.CALLER_HANGUP),
    CloseReason.USER_INITIATED: (CallStatus.COMPLETED, EndReason.AGENT_HANGUP),
    CloseReason.TASK_COMPLETED: (CallStatus.COMPLETED, EndReason.AGENT_HANGUP),
    CloseReason.ERROR: (CallStatus.FAILED, EndReason.ERROR),
    CloseReason.JOB_SHUTDOWN: (CallStatus.FAILED, EndReason.SYSTEM_SHUTDOWN),
}

_ERROR_SOURCES = {"llm_error": "llm", "stt_error": "stt", "tts_error": "tts"}


def _ms(seconds: float | None) -> float | None:
    return round(seconds * 1000, 1) if seconds is not None else None


@dataclasses.dataclass(frozen=True)
class JobMetadata:
    call_id: uuid.UUID
    organization_id: uuid.UUID
    agent_version_id: uuid.UUID
    channel: CallChannel


def parse_job_metadata(raw: str | None) -> JobMetadata | None:
    """The call, organization and agent version a job is for, or None if the metadata does not
    say. The API dispatches web calls with {"call_id", "organization_id", "agent_version_id",
    "channel"}; telephony dispatch will do the same."""
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return JobMetadata(
            call_id=uuid.UUID(str(data["call_id"])),
            organization_id=uuid.UUID(str(data["organization_id"])),
            agent_version_id=uuid.UUID(str(data["agent_version_id"])),
            channel=CallChannel(data.get("channel", CallChannel.WEB.value)),
        )
    except (ValueError, KeyError, TypeError):
        return None


def turn_handling_kwargs(turn: TurnHandling, *, cloud_inference: bool) -> dict[str, Any]:
    """AgentSession arguments for the agent's turn handling.

    Unset values use the SDK defaults only when LiveKit Cloud inference is available. Those
    defaults depend on the run mode (`dev` uses the cloud turn detector and adaptive
    interruptions), so without cloud inference the local equivalents are chosen explicitly.
    """
    options: dict[str, Any] = {}
    if turn.turn_detection is not None:
        options["turn_detection"] = turn.turn_detection
    elif not cloud_inference:
        options["turn_detection"] = inference.TurnDetector(version="v1-mini")
    endpointing = {
        k: v
        for k, v in (
            ("min_delay", turn.endpointing_min_delay),
            ("max_delay", turn.endpointing_max_delay),
        )
        if v is not None
    }
    if endpointing:
        options["endpointing"] = endpointing
    interruption_mode = turn.interruption_mode or (None if cloud_inference else "vad")
    interruption = {
        k: v
        for k, v in (
            ("mode", interruption_mode),
            ("min_duration", turn.interruption_min_duration),
        )
        if v is not None
    }
    if interruption:
        options["interruption"] = interruption
    if turn.preemptive_generation is not None:
        options["preemptive_generation"] = {"enabled": turn.preemptive_generation}
    return {"turn_handling": options} if options else {}


class CallController:
    def __init__(
        self, ctx: JobContext, settings: AgentSettings, storage: Storage, metadata: JobMetadata
    ) -> None:
        self.ctx = ctx
        self.settings = settings
        self.storage = storage
        self.call_id = metadata.call_id
        self.organization_id = metadata.organization_id
        self.agent_version_id = metadata.agent_version_id
        self.channel = metadata.channel
        # Loaded from the agent version when the call starts.
        self.agent_id: uuid.UUID | None = None
        self.definition: AgentDefinition | None = None
        self._call_tools = CallTools(custom=[], builtins={})
        # The organization's tools: an HTTP client and database connections per call with tools
        # (each tool sets its own timeout), and the measurements of each tool call, keyed by the
        # model's call id, until it is recorded.
        self._tool_client: httpx.AsyncClient | None = None
        self._tool_runtime: ToolRuntime | None = None
        self._tool_runs: dict[str, ToolRun] = {}
        self.db = Database(settings, pool_size=1, max_overflow=1)
        self.writer = CallWriter(self.db, self.call_id)
        self.session: AgentSession | None = None
        self._events: EventPublisher | None = None
        self._started_monotonic: float | None = None
        self._started_wall: float | None = None
        self._position = 0
        self._has_user_turn = False
        self._caller_identity: str | None = None
        self._close_reason: CloseReason | None = None
        self._failed_before_start = False
        # Set when the agent ends the call because the caller can no longer be heard.
        self._stt_failure_task: asyncio.Task[None] | None = None

    # ------------------------------------------------------------------ start

    async def start(self) -> None:
        bind_call_id(str(self.call_id))
        try:
            await self._start()
        except Exception as exc:
            self._failed_before_start = True
            self._record_error("startup", str(exc), recoverable=False)
            logger.exception("Call failed to start")
            raise

    async def _load_definition(self) -> AgentDefinition:
        async with self.db.session() as session:
            agent, version = await load_version_for_call(
                session, self.agent_version_id, self.organization_id
            )
            definition = AgentDefinition.model_validate(version.definition)
            self._call_tools = await load_call_tools(
                session, self.organization_id, version, definition
            )
        self.agent_id = agent.id
        return definition

    async def _start(self) -> None:
        definition = await self._load_definition()
        self.definition = definition
        if self._call_tools.custom:
            self._tool_client = httpx.AsyncClient()
            self._tool_runtime = ToolRuntime(
                http_client=self._tool_client,
                allow_private_networks=self.settings.tools_allow_private_networks,
                max_response_bytes=self.settings.tool_response_max_bytes,
            )
        await self.ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
        self._events = EventPublisher(self.ctx.room)
        participant = await self.ctx.wait_for_participant()
        channel = (
            CallChannel.SIP
            if participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
            else self.channel
        )

        pipeline = build_pipeline(definition, self.settings)
        models = {
            "stt_provider": pipeline.stt_ref.provider,
            "stt_model": pipeline.stt_ref.model,
            "llm_provider": pipeline.llm_ref.provider,
            "llm_model": pipeline.llm_ref.model,
            "tts_provider": pipeline.tts_ref.provider,
            "tts_model": pipeline.tts_ref.model,
        }
        room_name = self.ctx.room.name
        identity = participant.identity
        self._caller_identity = identity
        # Recorded from the same definition the session runs, so the call can be reproduced.
        config = CallConfig.from_definition(
            definition,
            self.settings,
            custom_tools=[
                CustomToolConfig(
                    id=t.snapshot.id,
                    name=t.snapshot.name,
                    revision=t.snapshot.revision,
                    spec=t.snapshot.spec,
                )
                for t in self._call_tools.custom
            ],
            builtin_tool_settings=self._call_tools.builtins,
        )
        agent_id = self.agent_id
        # The call's start: transcript offsets are measured from it and it is stored as
        # `started_at`, so offset + started_at is exactly when each turn was spoken.
        self._started_monotonic = time.monotonic()
        self._started_wall = time.time()
        started_at = datetime.fromtimestamp(self._started_wall, UTC)

        async def write_start(repo: CallRepository) -> None:
            await repo.start_call(
                self.call_id,
                room_name=room_name,
                channel=channel,
                organization_id=self.organization_id,
                started_at=started_at,
                agent_id=agent_id,
                agent_version_id=self.agent_version_id,
                participant_identity=identity,
                models=models,
                config=config,
            )

        self.writer.submit("call start", write_start)

        session: AgentSession = AgentSession(
            stt=pipeline.stt,
            llm=pipeline.llm,
            tts=pipeline.tts,
            vad=self.ctx.proc.userdata["vad"],
            **self._conn_options_kwargs(),
            **turn_handling_kwargs(
                definition.turn_handling, cloud_inference=self.settings.livekit_cloud_inference
            ),
        )
        self.session = session
        session.on("conversation_item_added", self._on_item_added)
        session.on("function_tools_executed", self._on_tools_executed)
        session.on("error", self._on_error)
        session.on("close", self._on_close)

        await session.start(
            agent=Agent(
                instructions=definition.prompt,
                tools=[
                    *build_tools(definition, self._call_tools.builtins),
                    *(
                        build_custom_tools(
                            self._call_tools.custom,
                            secrets=SecretBox(self.settings.secret_encryption_key),
                            runtime=self._tool_runtime,
                            runs=self._tool_runs,
                            filler_delay=self.settings.tool_filler_delay_seconds,
                        )
                        if self._tool_runtime is not None
                        else []
                    ),
                ],
            ),
            room=self.ctx.room,
            room_options=room_io.RoomOptions(
                participant_identity=identity,
                # The room is per call: when the caller leaves or the agent ends the call, close it.
                delete_room_on_close=True,
            ),
            record=RecordingOptions(
                audio=definition.recording_enabled, transcript=False, traces=False, logs=False
            ),
        )
        logger.info("Call started", extra={"room": room_name, "channel": channel.value})
        if definition.greeting:
            # Interruptible like any speech: if the caller talks first, the agent listens instead
            # of talking over them, and LiveKit resumes speech after false interruptions (noise).
            session.say(definition.greeting)

    def _conn_options_kwargs(self) -> dict[str, Any]:
        s = self.settings
        if s.stt_connect_timeout_seconds is None and s.stt_max_retries is None:
            return {}
        default = DEFAULT_API_CONNECT_OPTIONS
        stt_conn_options = dataclasses.replace(
            default,
            timeout=(
                s.stt_connect_timeout_seconds
                if s.stt_connect_timeout_seconds is not None
                else default.timeout
            ),
            max_retry=s.stt_max_retries if s.stt_max_retries is not None else default.max_retry,
        )
        return {"conn_options": SessionConnectOptions(stt_conn_options=stt_conn_options)}

    # ----------------------------------------------------------------- events

    def _on_item_added(self, event: ConversationItemAddedEvent) -> None:
        item = event.item
        if not isinstance(item, llm.ChatMessage) or item.role not in ("user", "assistant"):
            return
        text = (item.text_content or "").strip()
        if not text:
            return
        self._position += 1
        role = TurnRole.USER if item.role == "user" else TurnRole.ASSISTANT
        self._has_user_turn |= role is TurnRole.USER
        metrics = item.metrics or {}
        # Transcript time = when the speaker started speaking (LiveKit measures it per message);
        # the message's creation time is only a fallback for turns without speech, e.g. typed text.
        spoken_at = metrics.get("started_speaking_at", item.created_at)
        offset = (
            int((spoken_at - self._started_wall) * 1000) if self._started_wall is not None else None
        )
        turn = TurnData(
            position=self._position,
            role=role,
            text=text,
            interrupted=item.interrupted,
            offset_ms=max(offset, 0) if offset is not None else None,
            transcription_delay_ms=_ms(metrics.get("transcription_delay")),
            end_of_turn_delay_ms=_ms(metrics.get("end_of_turn_delay")),
            llm_ttft_ms=_ms(metrics.get("llm_node_ttft")),
            tts_ttfb_ms=_ms(metrics.get("tts_node_ttfb")),
            e2e_latency_ms=_ms(metrics.get("e2e_latency")),
        )

        async def write(repo: CallRepository) -> None:
            await repo.add_turn(self.call_id, turn)

        self.writer.submit(f"turn {turn.position}", write)
        if self._events:
            # The console shows finished turns from this event (the same record that is stored)
            # and LiveKit's transcription stream only for speech still in progress. The worker
            # publishes those transcription streams too, so `committed_at_ms` (this process's
            # clock) is directly comparable with their timestamps: a segment last updated before
            # this moment is covered by this turn.
            self._events.publish(
                "turn",
                **dataclasses.asdict(turn),
                spoken_at_ms=int(spoken_at * 1000),
                committed_at_ms=int(time.time() * 1000),
            )

    def _on_tools_executed(self, event: FunctionToolsExecutedEvent) -> None:
        for call, output in zip(event.function_calls, event.function_call_outputs, strict=False):
            try:
                arguments: Any = json.loads(call.arguments) if call.arguments else {}
            except json.JSONDecodeError:
                arguments = {"raw": call.arguments}
            result = output.output if output is not None else None
            is_error = bool(output and output.is_error)
            position = self._position
            name = call.name
            run = self._tool_runs.pop(call.call_id, None)  # the organization's tools only
            duration_ms = run.duration_ms if run else None
            http_status = run.http_status if run else None

            async def write(
                repo: CallRepository,
                name: str = name,
                arguments: Any = arguments,
                result: str | None = result,
                is_error: bool = is_error,
                position: int = position,
                duration_ms: float | None = duration_ms,
                http_status: int | None = http_status,
            ) -> None:
                await repo.add_tool_call(
                    self.call_id,
                    after_position=position,
                    name=name,
                    arguments=arguments,
                    output=result,
                    is_error=is_error,
                    duration_ms=duration_ms,
                    http_status=http_status,
                )

            self.writer.submit(f"tool {name}", write)
            if self._events:
                self._events.publish(
                    "tool_call",
                    after_position=position,
                    name=name,
                    arguments=arguments,
                    output=result,
                    is_error=is_error,
                    duration_ms=duration_ms,
                    http_status=http_status,
                )

    def _on_error(self, event: ErrorEvent) -> None:
        error = event.error
        source = _ERROR_SOURCES.get(getattr(error, "type", ""), "session")
        inner = getattr(error, "error", error)
        recoverable = bool(getattr(error, "recoverable", False))
        self._record_error(source, str(inner), recoverable=recoverable)
        logger.error("Pipeline error from %s (recoverable=%s): %s", source, recoverable, inner)
        if source == "stt" and not recoverable:
            self._end_call_unheard()

    def _end_call_unheard(self) -> None:
        """Every speech-to-text connection attempt failed, so the caller can't be heard.

        LiveKit itself keeps the session open until several such failures in a row, which leaves
        the caller in silence for minutes; end the call now instead.
        """
        session = self.session
        if (
            session is None
            or self._stt_failure_task is not None
            # The STT stream also fails for good once the caller has left; nothing to say then.
            or self._caller_identity not in self.ctx.room.remote_participants
        ):
            return
        logger.error("Speech recognition is unavailable; ending the call")
        self._stt_failure_task = asyncio.create_task(self._say_and_end(session))

    async def _say_and_end(self, session: AgentSession) -> None:
        try:
            message = self.definition.stt_failure_message if self.definition else None
            if message:
                # Not interruptible: the caller can't be understood, so there is nothing to answer.
                await session.say(message, allow_interruptions=False)
        except Exception:
            logger.exception("Could not speak the speech-recognition failure message")
        finally:
            session.shutdown()

    def _on_close(self, event: CloseEvent) -> None:
        self._close_reason = event.reason
        logger.info("Session closed: %s", event.reason.value)

    def _record_error(self, source: str, message: str, *, recoverable: bool) -> None:
        async def write(repo: CallRepository) -> None:
            await repo.add_error(
                self.call_id, source=source, message=message, recoverable=recoverable
            )

        self.writer.submit(f"error from {source}", write)
        if self._events:
            self._events.publish(
                "error",
                after_position=self._position,
                source=source,
                message=message,
                recoverable=recoverable,
            )

    # --------------------------------------------------------------- finalize

    async def finalize(self) -> None:
        """Called from LiveKit's on_session_end hook, after the session and recorder closed."""
        bind_call_id(str(self.call_id))
        try:
            outcome = await self._build_outcome()

            async def write(repo: CallRepository) -> None:
                await repo.finalize(self.call_id, outcome)

            self.writer.submit("call end", write)
            logger.info(
                "Call ended",
                extra={"status": outcome.status.value, "end_reason": outcome.end_reason.value},
            )
        except Exception:
            logger.exception("Failed to build the call outcome")
        finally:
            await self.writer.aclose(self.settings.call_finalize_timeout_seconds)
            if self._tool_runtime is not None:
                await self._tool_runtime.aclose()
            if self._tool_client is not None:
                await self._tool_client.aclose()
            await self.db.dispose()

    def _final_status(self) -> tuple[CallStatus, EndReason]:
        if self._failed_before_start or self._stt_failure_task is not None:
            return CallStatus.FAILED, EndReason.ERROR
        if self._close_reason is not None:
            return _CLOSE_REASON_OUTCOME[self._close_reason]
        return CallStatus.FAILED, EndReason.SYSTEM_SHUTDOWN

    async def _build_outcome(self) -> CallOutcome:
        status, end_reason = self._final_status()
        duration_ms = (
            int((time.monotonic() - self._started_monotonic) * 1000)
            if self._started_monotonic is not None
            else None
        )
        outcome = CallOutcome(
            status=status,
            end_reason=end_reason,
            ended_at=datetime.now(UTC),
            duration_ms=duration_ms,
            analysis_status=(
                AnalysisStatus.PENDING if self._has_user_turn else AnalysisStatus.SKIPPED
            ),
        )
        self._apply_usage(outcome)
        await self._store_recording(outcome)
        return outcome

    def _apply_usage(self, outcome: CallOutcome) -> None:
        if self.session is None:
            return
        llm_in = llm_out = tts_chars = 0
        stt_seconds = 0.0
        llm_used: dict[tuple[str, str], None] = {}  # insertion-ordered set
        for usage in self.session.usage.model_usage:
            if isinstance(usage, LLMModelUsage):
                llm_in += usage.input_tokens
                llm_out += usage.output_tokens
                llm_used[(usage.provider, usage.model)] = None
            elif isinstance(usage, TTSModelUsage):
                tts_chars += usage.characters_count
            elif isinstance(usage, STTModelUsage):
                stt_seconds += usage.audio_duration
        outcome.llm_input_tokens = llm_in
        outcome.llm_output_tokens = llm_out
        outcome.tts_characters = tts_chars
        outcome.stt_audio_seconds = round(stt_seconds, 2)
        if llm_used:
            # More than one entry means a fallback model answered part of the call.
            outcome.llm_provider = ", ".join(dict.fromkeys(provider for provider, _ in llm_used))
            outcome.llm_model = ", ".join(model for _, model in llm_used)

    async def _store_recording(self, outcome: CallOutcome) -> None:
        if self.definition is None or not self.definition.recording_enabled:
            return
        source = self.ctx.session_directory / _RECORDING_FILENAME
        if not source.is_file() or source.stat().st_size == 0:
            logger.warning("No recording produced for this call")
            return
        key = recording_key(self.organization_id, self.call_id)
        try:
            outcome.recording_size_bytes = await self.storage.put_file(key, source)
            outcome.recording_key = key
            outcome.recording_content_type = "audio/ogg"
        except Exception:
            logger.exception("Failed to store the call recording")
