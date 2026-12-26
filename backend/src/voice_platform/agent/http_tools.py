"""An agent's HTTP tools as LiveKit function tools for one call."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx
from livekit.agents import RunContext, llm

from voice_platform.config import AgentSettings
from voice_platform.tools.http import execute
from voice_platform.tools.repository import CallTool
from voice_platform.tools.secrets import SecretBox, SecretsUnavailable
from voice_platform.tools.spec import HttpToolSpec, ToolSecret

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolRun:
    """Measurements of one tool call, recorded with it."""

    duration_ms: float
    http_status: int | None


def _function_tool(
    name: str,
    spec: HttpToolSpec,
    secret: ToolSecret | None,
    client: httpx.AsyncClient,
    settings: AgentSettings,
    runs: dict[str, ToolRun],
) -> llm.Tool:
    async def run(raw_arguments: dict[str, object], context: RunContext) -> str:
        if spec.filler_message:
            # Spoken while the request runs; not part of the conversation the model sees.
            context.session.say(spec.filler_message, add_to_chat_ctx=False)
        outcome = await execute(
            spec,
            secret,
            dict(raw_arguments),
            client=client,
            allow_private_networks=settings.tools_allow_private_networks,
            max_response_bytes=settings.tool_response_max_bytes,
        )
        runs[context.function_call.call_id] = ToolRun(outcome.duration_ms, outcome.http_status)
        if not outcome.ok:
            # The model receives this as the tool's error and can tell the caller or retry.
            raise llm.ToolError(outcome.output)
        return outcome.output

    return llm.function_tool(
        run,
        raw_schema={
            "name": name,
            "description": spec.description,
            "parameters": spec.parameters_schema(),
        },
    )


def build_http_tools(
    call_tools: list[CallTool],
    *,
    secrets: SecretBox,
    client: httpx.AsyncClient,
    settings: AgentSettings,
    runs: dict[str, ToolRun],
) -> list[llm.Tool]:
    tools = []
    for call_tool in call_tools:
        snapshot = call_tool.snapshot
        secret = None
        if call_tool.secret_ciphertext is not None:
            try:
                secret = secrets.decrypt(call_tool.secret_ciphertext)
            except SecretsUnavailable:
                # The tool still exists for the model; its calls report missing credentials.
                logger.exception("Credentials of tool %s cannot be read", snapshot.name)
        tools.append(_function_tool(snapshot.name, snapshot.spec, secret, client, settings, runs))
    return tools
