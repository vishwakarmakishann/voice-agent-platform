from __future__ import annotations

import uuid

import pytest

from voice_platform.analytics.analyzer import AnalysisError, build_transcript, parse_result
from voice_platform.db.models import Call, CallToolCall, CallTurn
from voice_platform.enums import EndReason, Resolution, Sentiment, TurnRole

VALID = (
    '{"summary": "Asked the time.", "sentiment": "positive", "satisfaction": "satisfied",'
    ' "resolution": "resolved", "resolution_notes": null}'
)


def test_parse_valid_json() -> None:
    result = parse_result(VALID)
    assert result.sentiment is Sentiment.POSITIVE
    assert result.resolution is Resolution.RESOLVED


def test_parse_strips_markdown_fences() -> None:
    assert parse_result(f"```json\n{VALID}\n```").summary == "Asked the time."


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        '{"summary": "x"}',
        VALID.replace('"positive"', '"ecstatic"'),
        VALID.replace('"Asked the time."', '""'),
    ],
)
def test_parse_rejects_invalid_answers(text: str) -> None:
    with pytest.raises(AnalysisError):
        parse_result(text)


def test_transcript_interleaves_tools_after_their_turn() -> None:
    call_id = uuid.uuid4()
    call = Call(id=call_id, end_reason=EndReason.CALLER_HANGUP)
    turns = [
        CallTurn(position=1, role=TurnRole.USER, text="What time is it?", interrupted=False),
        CallTurn(position=2, role=TurnRole.ASSISTANT, text="It is nine.", interrupted=True),
    ]
    tools = [
        CallToolCall(
            after_position=1, name="get_current_time", arguments={}, output="09:00", is_error=False
        ),
    ]
    text = build_transcript(call, turns, tools)
    assert text.splitlines() == [
        "User: What time is it?",
        "[tool get_current_time ok] args={} result=09:00",
        "Assistant: It is nine. [interrupted]",
        "[call ended: caller_hangup]",
    ]
