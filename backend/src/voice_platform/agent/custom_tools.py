"""An organization's own tools (HTTP and database) as LiveKit function tools for one call."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from livekit.agents import RunContext, llm

from voice_platform.tools.repository import CallTool
from voice_platform.tools.runtime import ToolRuntime
from voice_platform.tools.secrets import SecretBox, SecretsUnavailable
from voice_platform.tools.spec import AnyToolSpec, ToolSecret

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolRun:
    """Measurements of one tool call, recorded with it."""

    duration_ms: float
    http_status: int | None


def _function_tool(
    call_tool: CallTool,
    secret: ToolSecret | None,
    runtime: ToolRuntime,
    runs: dict[str, ToolRun],
    filler_delay: float,
) -> llm.Tool:
    snapshot = call_tool.snapshot
    spec: AnyToolSpec = snapshot.spec

    async def run(raw_arguments: dict[str, object], context: RunContext) -> str:
        work = asyncio.ensure_future(runtime.run(spec, secret, dict(raw_arguments)))
        try:
            if spec.filler_message:
                done, _ = await asyncio.wait({work}, timeout=filler_delay)
                if not done:
                    # Still running: say something rather than leave the caller in silence.
                    # Not part of the conversation the model sees.
                    context.session.say(spec.filler_message, add_to_chat_ctx=False)
            outcome = await work
        except asyncio.CancelledError:
            work.cancel()  # the turn was interrupted: stop the tool too, as before
            raise
        runs[context.function_call.call_id] = ToolRun(outcome.duration_ms, outcome.http_status)
        if not outcome.ok:
            # The model receives this as the tool's error and can tell the caller or retry.
            raise llm.ToolError(outcome.output)
        return outcome.output

    return llm.function_tool(
        run,
        raw_schema={
            "name": snapshot.name,
            "description": spec.description,
            "parameters": spec.parameters_schema(),
        },
    )


def build_custom_tools(
    call_tools: list[CallTool],
    *,
    secrets: SecretBox,
    runtime: ToolRuntime,
    runs: dict[str, ToolRun],
    filler_delay: float,
) -> list[llm.Tool]:
    tools = []
    for call_tool in call_tools:
        secret = None
        if call_tool.secret_ciphertext is not None:
            try:
                secret = secrets.decrypt(call_tool.secret_ciphertext)
            except SecretsUnavailable:
                # The tool still exists for the model; its calls report missing credentials.
                logger.exception("Credentials of tool %s cannot be read", call_tool.snapshot.name)
        tools.append(_function_tool(call_tool, secret, runtime, runs, filler_delay))
    return tools
