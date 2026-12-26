"""Built-in tools, enabled by name in an agent's definition and adjusted by the organization's
settings (tools/builtins.py)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from livekit.agents import llm
from livekit.agents.beta.tools import EndCallTool

from voice_platform.agent_definitions.definition import AgentDefinition, ToolName
from voice_platform.tools.builtins import BUILTINS_BY_KEY, BuiltinToolSettings


def spoken_time(now: datetime, tz: ZoneInfo) -> str:
    """`now` (in `tz`) as the tool reports it to the model."""
    # 12-hour clock with AM/PM: models misread 24-hour times when speaking them.
    return f"{now:%A, %d %B %Y}, {now.hour % 12 or 12}:{now:%M %p} ({tz.key})"


def _current_time_tool(tz: ZoneInfo, settings: BuiltinToolSettings) -> llm.Tool:
    tool = BUILTINS_BY_KEY["current_time"]

    async def get_current_time() -> str:
        return spoken_time(datetime.now(tz), tz)

    return llm.function_tool(
        get_current_time, name=tool.function_name, description=settings.description_for(tool)
    )


def _end_call_tool(settings: BuiltinToolSettings) -> EndCallTool:
    # Lets the model say goodbye, waits for playout, then ends the session and deletes the room
    # so every participant (web or SIP) is disconnected.
    if settings.end_instructions is None:  # LiveKit's own default
        return EndCallTool(delete_room=True, extra_description=settings.instructions or "")
    return EndCallTool(
        delete_room=True,
        extra_description=settings.instructions or "",
        end_instructions=settings.end_instructions,
    )


def build_tools(
    definition: AgentDefinition, settings: dict[ToolName, BuiltinToolSettings]
) -> list[llm.Tool | llm.Toolset]:
    """The enabled built-in tools; `settings` are the organization's (missing: defaults)."""
    tools: list[llm.Tool | llm.Toolset] = []
    for name in definition.tools:
        tool_settings = settings.get(name, BuiltinToolSettings())
        if name == "end_call":
            tools.append(_end_call_tool(tool_settings))
        elif name == "current_time":
            if definition.timezone is None:  # AgentDefinition refuses this; checked for typing
                raise ValueError("The current_time tool needs a timezone")
            tools.append(_current_time_tool(ZoneInfo(definition.timezone), tool_settings))
    return tools
