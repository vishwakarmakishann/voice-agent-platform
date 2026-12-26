from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime
from typing import Any
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest
from livekit.agents import (
    DEFAULT_API_CONNECT_OPTIONS,
    APIConnectionError,
    SessionConnectOptions,
    inference,
    llm,
)
from livekit.agents.beta.tools import EndCallTool
from livekit.agents.stt import STTError
from livekit.agents.voice.events import CloseReason, ErrorEvent

from tests.factories import agent_definition, agent_settings
from voice_platform.agent.call import (
    _CLOSE_REASON_OUTCOME,
    CallController,
    JobMetadata,
    parse_job_metadata,
    turn_handling_kwargs,
)
from voice_platform.agent.tools import build_tools, spoken_time
from voice_platform.agent_definitions.definition import ToolName, TurnHandling
from voice_platform.enums import CallChannel, CallStatus, EndReason
from voice_platform.providers import build_pipeline, plugin_modules
from voice_platform.tools.builtins import CURRENT_TIME_DESCRIPTION, BuiltinToolSettings


def test_every_close_reason_has_an_outcome() -> None:
    assert set(_CLOSE_REASON_OUTCOME) == set(CloseReason)


def test_job_metadata_names_the_call_organization_and_agent_version() -> None:
    call_id, org_id, version_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    fields = {
        "call_id": str(call_id),
        "organization_id": str(org_id),
        "agent_version_id": str(version_id),
        "channel": "web",
    }
    assert parse_job_metadata(json.dumps(fields)) == JobMetadata(
        call_id, org_id, version_id, CallChannel.WEB
    )
    incomplete = [json.dumps({k: v for k, v in fields.items() if k != key}) for key in fields]
    for invalid in (None, "", "not json", *incomplete[:3]):
        assert parse_job_metadata(invalid) is None


def test_unset_turn_handling_keeps_sdk_defaults_with_cloud_inference() -> None:
    assert turn_handling_kwargs(TurnHandling(), cloud_inference=True) == {}


def test_unset_turn_handling_is_local_without_cloud_inference() -> None:
    options = turn_handling_kwargs(TurnHandling(), cloud_inference=False)["turn_handling"]
    detector = options["turn_detection"]
    assert isinstance(detector, inference.TurnDetector)
    assert detector.model == "turn-detector-v1-mini"  # the local model, never the cloud one
    assert options["interruption"] == {"mode": "vad"}


def test_configured_turn_handling_is_passed_as_set() -> None:
    turn = TurnHandling(
        turn_detection="vad",
        endpointing_min_delay=0.3,
        interruption_mode="vad",
        preemptive_generation=True,
    )
    expected = {
        "turn_handling": {
            "turn_detection": "vad",
            "endpointing": {"min_delay": 0.3},
            "interruption": {"mode": "vad"},
            "preemptive_generation": {"enabled": True},
        }
    }
    for cloud_inference in (True, False):
        assert turn_handling_kwargs(turn, cloud_inference=cloud_inference) == expected


def test_pipeline_is_built_from_the_agent_definition() -> None:
    settings = agent_settings()
    pipeline = build_pipeline(agent_definition(), settings)
    assert (pipeline.llm_ref.provider, pipeline.llm_ref.model) == ("groq", "test-model")
    assert plugin_modules(settings) == ["livekit.plugins.deepgram", "livekit.plugins.groq"]


def test_pipeline_refuses_providers_without_a_key() -> None:
    definition = agent_definition(llm=[{"provider": "google", "model": "gemini-2.5-flash"}])
    with pytest.raises(ValueError, match="google"):
        build_pipeline(definition, agent_settings(google_api_key=None))


def test_fallback_chain_uses_livekit_fallback_adapter() -> None:
    definition = agent_definition(
        llm=[
            {"provider": "groq", "model": "test-model"},
            {"provider": "google", "model": "gemini-2.5-flash", "thinking_budget": 0},
        ]
    )
    settings = agent_settings(google_api_key="g")
    pipeline = build_pipeline(definition, settings)
    assert isinstance(pipeline.llm, llm.FallbackAdapter)
    # The primary; the model that actually answered is recorded when the call ends.
    assert pipeline.llm_ref.model == "test-model"
    assert "livekit.plugins.google" in plugin_modules(settings)


def test_current_time_is_spoken_on_a_12_hour_clock() -> None:
    tz = ZoneInfo("Asia/Kolkata")
    afternoon = datetime(2026, 12, 26, 15, 7, tzinfo=tz)
    midnight = datetime(2026, 12, 26, 0, 30, tzinfo=tz)
    assert spoken_time(afternoon, tz) == "Saturday, 26 December 2026, 3:07 PM (Asia/Kolkata)"
    assert spoken_time(midnight, tz) == "Saturday, 26 December 2026, 12:30 AM (Asia/Kolkata)"


def test_current_time_tool_is_built_when_enabled() -> None:
    (tool,) = build_tools(agent_definition(tools=["current_time"], timezone="Asia/Kolkata"), {})
    assert isinstance(tool, llm.FunctionTool)
    assert tool.info.name == "get_current_time"
    assert tool.info.description == CURRENT_TIME_DESCRIPTION


def test_built_in_tools_follow_the_organization_settings() -> None:
    definition = agent_definition(tools=["end_call", "current_time"], timezone="Asia/Kolkata")
    settings: dict[ToolName, BuiltinToolSettings] = {
        "end_call": BuiltinToolSettings(
            instructions="Only after the booking is confirmed.", end_instructions="say thanks"
        ),
        "current_time": BuiltinToolSettings(instructions="Mention the timezone."),
    }
    end_call, current_time = build_tools(definition, settings)
    assert isinstance(end_call, EndCallTool) and isinstance(current_time, llm.FunctionTool)
    (end_function,) = end_call.tools
    assert isinstance(end_function, llm.FunctionTool)
    description = end_function.info.description or ""
    assert description.rstrip().endswith("Only after the booking is confirmed.")
    assert current_time.info.description == f"{CURRENT_TIME_DESCRIPTION}\n\nMention the timezone."


def test_built_in_settings_reject_options_of_another_tool() -> None:
    with pytest.raises(ValueError, match="Only End call"):
        BuiltinToolSettings(end_instructions="bye").check_for("current_time")


# -- speech recognition unavailable ------------------------------------------

STT_FAILURE_MESSAGE = "Sorry, I can't hear you right now."


def _live_controller(
    *,
    caller_present: bool = True,
    stt_failure_message: str | None = STT_FAILURE_MESSAGE,
    **settings: Any,
) -> CallController:
    """A controller in the middle of a call, with LiveKit's session and room replaced by mocks."""
    controller = CallController.__new__(CallController)
    controller.settings = agent_settings(**settings)
    controller.definition = agent_definition(stt_failure_message=stt_failure_message)
    controller.call_id = uuid.uuid4()
    controller.writer = MagicMock()
    controller.session = MagicMock()
    controller.ctx = MagicMock()
    controller.ctx.room.remote_participants = {"caller": MagicMock()} if caller_present else {}
    controller._events = None
    controller._position = 2
    controller._caller_identity = "caller"
    controller._close_reason = None
    controller._failed_before_start = False
    controller._stt_failure_task = None
    return controller


def _stt_error(*, recoverable: bool) -> ErrorEvent:
    error = STTError(
        timestamp=0.0,
        label="deepgram",
        error=APIConnectionError("failed to connect to deepgram"),
        recoverable=recoverable,
    )
    return ErrorEvent(error=error, source=MagicMock())


async def test_unrecoverable_stt_error_tells_the_caller_and_ends_the_call() -> None:
    controller = _live_controller()
    session = controller.session
    assert isinstance(session, MagicMock)
    played = asyncio.get_running_loop().create_future()
    played.set_result(None)
    session.say.return_value = played

    controller._on_error(_stt_error(recoverable=False))
    task = controller._stt_failure_task
    assert task is not None
    await task

    session.say.assert_called_once_with(STT_FAILURE_MESSAGE, allow_interruptions=False)
    session.shutdown.assert_called_once_with()
    assert controller._final_status() == (CallStatus.FAILED, EndReason.ERROR)


async def test_stt_failure_without_message_ends_the_call_silently() -> None:
    controller = _live_controller(stt_failure_message=None)
    controller._on_error(_stt_error(recoverable=False))
    assert controller._stt_failure_task is not None
    await controller._stt_failure_task
    session = controller.session
    assert isinstance(session, MagicMock)
    session.say.assert_not_called()
    session.shutdown.assert_called_once_with()


@pytest.mark.parametrize(
    ("recoverable", "caller_present"),
    [(True, True), (False, False)],
    ids=["retrying", "caller-already-left"],
)
def test_stt_errors_that_do_not_end_the_call(recoverable: bool, caller_present: bool) -> None:
    controller = _live_controller(caller_present=caller_present)
    controller._on_error(_stt_error(recoverable=recoverable))
    assert controller._stt_failure_task is None
    writer = controller.writer
    assert isinstance(writer, MagicMock)
    writer.submit.assert_called_once()  # the error is still recorded


def test_stt_connection_options_use_sdk_defaults_when_unset() -> None:
    assert _live_controller()._conn_options_kwargs() == {}


def test_stt_connection_options_override_only_configured_values() -> None:
    kwargs = _live_controller(
        stt_connect_timeout_seconds=4, stt_max_retries=1
    )._conn_options_kwargs()
    options = kwargs["conn_options"]
    assert isinstance(options, SessionConnectOptions)
    assert (options.stt_conn_options.timeout, options.stt_conn_options.max_retry) == (4, 1)
    assert options.stt_conn_options.retry_interval == DEFAULT_API_CONNECT_OPTIONS.retry_interval
