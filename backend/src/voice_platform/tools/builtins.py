"""Tools built into the platform, listed alongside an organization's own tools."""

from __future__ import annotations

from dataclasses import dataclass

from voice_platform.agent_definitions.definition import ToolName


@dataclass(frozen=True)
class BuiltinTool:
    key: ToolName  # how an agent definition enables it
    function_name: str  # what the model calls
    title: str
    description: str


BUILTIN_TOOLS: tuple[BuiltinTool, ...] = (
    BuiltinTool(
        key="end_call",
        function_name="end_call",
        title="End call",
        description="Lets the agent hang up when the caller is done.",
    ),
    BuiltinTool(
        key="current_time",
        function_name="get_current_time",
        title="Current time",
        description="Lets the agent tell the date and time in the agent's timezone.",
    ),
)

# An organization's tool cannot take a built-in's name: the model would see two tools with it.
RESERVED_NAMES = frozenset(tool.function_name for tool in BUILTIN_TOOLS)
