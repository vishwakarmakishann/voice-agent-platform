"""Tools available to the agent, enabled by name in its definition."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from livekit.agents import llm
from livekit.agents.beta.tools import EndCallTool

from voice_platform.agent_definitions.definition import AgentDefinition


def spoken_time(now: datetime, tz: ZoneInfo) -> str:
    """`now` (in `tz`) as the tool reports it to the model."""
    # 12-hour clock with AM/PM: models misread 24-hour times when speaking them.
    return f"{now:%A, %d %B %Y}, {now.hour % 12 or 12}:{now:%M %p} ({tz.key})"


def _current_time_tool(tz: ZoneInfo) -> llm.Tool:
    @llm.function_tool
    async def get_current_time() -> str:
        """Get the current local date and time. Use when the user asks for the time, day or date."""
        return spoken_time(datetime.now(tz), tz)

    return get_current_time


def build_tools(definition: AgentDefinition) -> list[llm.Tool | llm.Toolset]:
    tools: list[llm.Tool | llm.Toolset] = []
    for name in definition.tools:
        if name == "end_call":
            # Built-in: lets the model say goodbye, waits for playout, then ends the session and
            # deletes the room so every participant (web or SIP) is disconnected.
            tools.append(EndCallTool(delete_room=True))
        elif name == "current_time":
            if definition.timezone is None:  # AgentDefinition refuses this; checked for typing
                raise ValueError("The current_time tool needs a timezone")
            tools.append(_current_time_tool(ZoneInfo(definition.timezone)))
    return tools
