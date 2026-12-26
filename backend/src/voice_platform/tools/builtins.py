"""Tools built into the platform, listed alongside an organization's own tools.

An organization can add instructions to a built-in tool (and, for End call, say what the agent
does before hanging up). Agent versions freeze these settings at publication, like other tools.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Self, get_args

from livekit.agents.beta.tools import EndCallTool
from livekit.agents.beta.tools.end_call import END_CALL_DESCRIPTION
from pydantic import BaseModel, ConfigDict, Field, field_validator

from voice_platform.agent_definitions.definition import ToolName

CURRENT_TIME_DESCRIPTION = (
    "Get the current local date and time. Use when the user asks for the time, day or date."
)


@dataclass(frozen=True)
class BuiltinTool:
    key: ToolName  # how an agent definition enables it
    function_name: str  # what the model calls
    title: str
    summary: str  # for people choosing tools
    description: str  # what the model is told, before the organization's instructions
    # What the model is told to do once the tool has run, when the organization sets nothing.
    default_end_instructions: str | None = None


def _livekit_default_end_instructions() -> str | None:
    default = inspect.signature(EndCallTool.__init__).parameters["end_instructions"].default
    return default if isinstance(default, str) else None


BUILTIN_TOOLS: tuple[BuiltinTool, ...] = (
    BuiltinTool(
        key="end_call",
        function_name="end_call",
        title="End call",
        summary="Lets the agent hang up when the caller is done.",
        description=END_CALL_DESCRIPTION.strip(),
        default_end_instructions=_livekit_default_end_instructions(),
    ),
    BuiltinTool(
        key="current_time",
        function_name="get_current_time",
        title="Current time",
        summary="Lets the agent tell the date and time in the agent's timezone.",
        description=CURRENT_TIME_DESCRIPTION,
    ),
)
BUILTINS_BY_KEY = {tool.key: tool for tool in BUILTIN_TOOLS}
BUILTIN_KEYS: tuple[str, ...] = get_args(ToolName)

# An organization's tool cannot take a built-in's name: the model would see two tools with it.
RESERVED_NAMES = frozenset(tool.function_name for tool in BUILTIN_TOOLS)


class BuiltinToolSettings(BaseModel):
    """An organization's settings for one built-in tool; empty means the defaults."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Added to what the model is told, e.g. "Only end the call after confirming the booking."
    instructions: str | None = Field(default=None, max_length=1000)
    # End call only: what the agent does before hanging up, e.g. "thank them and say goodbye".
    end_instructions: str | None = Field(default=None, max_length=500)

    @field_validator("instructions", "end_instructions", mode="before")
    @classmethod
    def _strip(cls, value: object) -> object:
        return (value.strip() or None) if isinstance(value, str) else value

    def check_for(self, key: ToolName) -> Self:
        if self.end_instructions is not None and key != "end_call":
            raise ValueError("Only End call has instructions for before hanging up")
        return self

    def description_for(self, tool: BuiltinTool) -> str:
        """The full description the model sees."""
        if self.instructions is None:
            return tool.description
        return f"{tool.description}\n\n{self.instructions}"
