"""Post-call analysis: one LLM call per finished call, validated against a strict schema."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from livekit.agents import llm
from pydantic import BaseModel, ConfigDict, Field

from voice_platform.db.models import Call, CallToolCall, CallTurn
from voice_platform.enums import Resolution, Satisfaction, Sentiment, TurnRole

_PROMPT = (Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class AnalysisResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    summary: str = Field(min_length=1, max_length=2000)
    sentiment: Sentiment
    satisfaction: Satisfaction
    resolution: Resolution
    resolution_notes: str | None = Field(default=None, max_length=2000)


class AnalysisError(Exception):
    """The model's answer could not be used. The job is retried."""


def build_transcript(call: Call, turns: list[CallTurn], tools: list[CallToolCall]) -> str:
    tools_after: dict[int, list[CallToolCall]] = {}
    for tool in tools:
        tools_after.setdefault(tool.after_position, []).append(tool)
    lines: list[str] = []
    for turn in turns:
        speaker = "User" if turn.role is TurnRole.USER else "Assistant"
        suffix = " [interrupted]" if turn.interrupted else ""
        lines.append(f"{speaker}: {turn.text}{suffix}")
        for tool in tools_after.get(turn.position, []):
            status = "error" if tool.is_error else "ok"
            lines.append(
                f"[tool {tool.name} {status}] "
                f"args={json.dumps(tool.arguments)} result={tool.output}"
            )
    end = call.end_reason.value if call.end_reason else "unknown"
    return "\n".join([*lines, f"[call ended: {end}]"])


def parse_result(text: str) -> AnalysisResult:
    cleaned = _FENCE.sub("", text.strip()).strip()
    try:
        data: Any = json.loads(cleaned)
        return AnalysisResult.model_validate(data)
    except (json.JSONDecodeError, ValueError) as exc:
        raise AnalysisError(f"Model returned an invalid analysis: {exc}") from exc


async def analyze(model: llm.LLM, transcript: str) -> AnalysisResult:
    chat = llm.ChatContext()
    chat.add_message(role="system", content=_PROMPT)
    chat.add_message(role="user", content=f"Call transcript:\n---\n{transcript}\n---")
    parts: list[str] = []
    async with model.chat(chat_ctx=chat) as stream:
        async for chunk in stream:
            if chunk.delta and chunk.delta.content:
                parts.append(chunk.delta.content)
    return parse_result("".join(parts))
