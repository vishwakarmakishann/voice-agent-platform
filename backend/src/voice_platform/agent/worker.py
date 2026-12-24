"""LiveKit agent worker: process setup, per-call entrypoint and end-of-session hook.

LiveKit runs each job in a separate child process and passes these functions to it by reference,
so they must be module-level (closures cannot be pickled). Settings are re-read in the child from
the same environment and cached per process.
"""

from __future__ import annotations

import logging
import sys

from livekit.agents import AgentServer, JobContext, JobProcess, cli

from voice_platform.agent.call import CallController
from voice_platform.config import get_agent_settings
from voice_platform.logging_setup import install_call_id_filter
from voice_platform.providers import plugin_modules
from voice_platform.storage import build_storage

logger = logging.getLogger(__name__)

# One controller per running job, keyed by job id, so the end-of-session hook can find it.
_controllers: dict[str, CallController] = {}


def prewarm(proc: JobProcess) -> None:
    """Runs once per job process before it accepts a job. Load heavy models here only."""
    from livekit.plugins import silero

    proc.userdata["vad"] = silero.VAD.load()


async def entrypoint(ctx: JobContext) -> None:
    install_call_id_filter()
    settings = get_agent_settings()
    controller = CallController(ctx, settings, build_storage(settings))
    _controllers[ctx.job.id] = controller
    await controller.start()


async def on_session_end(ctx: JobContext) -> None:
    controller = _controllers.pop(ctx.job.id, None)
    if controller is not None:
        await controller.finalize()


def run(argv: list[str]) -> None:
    """Run the LiveKit worker CLI (`dev`, `start`, ...). Settings are validated first."""
    settings = get_agent_settings()
    server = AgentServer(
        setup_fnc=prewarm,
        ws_url=settings.livekit_url,
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret.get_secret_value(),
        preload_modules=plugin_modules(settings),
        prometheus_port=settings.agent_metrics_port,
    )
    # Explicit dispatch: the agent only joins rooms that request it by name (see api/routers/calls).
    server.rtc_session(entrypoint, agent_name=settings.agent_name, on_session_end=on_session_end)
    sys.argv = ["voice-platform agent", *argv]
    cli.run_app(server)
