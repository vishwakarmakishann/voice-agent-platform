"""LiveKit agent worker: process setup, per-call entrypoint and end-of-session hook.

LiveKit runs each job in a separate child process and passes these functions to it by reference,
so they must be module-level (closures cannot be pickled). Settings are re-read in the child from
the same environment and cached per process.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any

from livekit.agents import AgentServer, JobContext, JobProcess, cli

from voice_platform.agent.call import CallController, parse_job_metadata
from voice_platform.agent.heartbeat import WorkerHeartbeat
from voice_platform.config import get_agent_settings
from voice_platform.logging_setup import install_call_id_filter
from voice_platform.providers import plugin_modules
from voice_platform.providers.warmup import warm_providers
from voice_platform.storage import build_storage

logger = logging.getLogger(__name__)

# The agent's own code and the database driver used by the call writer (LiveKit reported the
# driver as a blocking import during calls).
_PRELOAD_MODULES = ["voice_platform.agent.call", "asyncpg"]

# One controller per running job, keyed by job id, so the end-of-session hook can find it.
_controllers: dict[str, CallController] = {}


def prewarm(proc: JobProcess) -> None:
    """Runs once per job process before it accepts a job: load heavy things here, not in a call."""
    import anyio
    from livekit.plugins import silero

    proc.userdata["vad"] = silero.VAD.load()
    # anyio (used by the providers' HTTP clients) loads its asyncio backend on first use. Using
    # it once here moves that import out of the call, where it would block the event loop.
    anyio.run(anyio.sleep, 0)
    # Same for the provider SDKs' first-use costs (client setup, request types).
    warm_providers(get_agent_settings().configured_providers)


async def entrypoint(ctx: JobContext) -> None:
    install_call_id_filter()
    metadata = parse_job_metadata(ctx.job.metadata)
    if metadata is None:
        # Nothing can be recorded for a call that belongs to no organization.
        logger.error("Refusing job %s: its metadata names no call and organization", ctx.job.id)
        ctx.shutdown(reason="job metadata names no call and organization")
        return
    settings = get_agent_settings()
    controller = CallController(ctx, settings, build_storage(settings), metadata)
    _controllers[ctx.job.id] = controller
    await controller.start()


async def on_session_end(ctx: JobContext) -> None:
    controller = _controllers.pop(ctx.job.id, None)
    if controller is not None:
        await controller.finalize()


def run(argv: list[str]) -> None:
    """Run the LiveKit worker CLI (`dev`, `start`, ...). Settings are validated first."""
    settings = get_agent_settings()
    options: dict[str, Any] = {}
    if settings.agent_idle_processes is not None:
        options["num_idle_processes"] = settings.agent_idle_processes
    server = AgentServer(
        setup_fnc=prewarm,
        ws_url=settings.livekit_url,
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret.get_secret_value(),
        # Imported once in the parent so job processes start with everything already loaded
        # (otherwise these imports block the event loop just as a call's audio starts).
        preload_modules=[*plugin_modules(settings), *_PRELOAD_MODULES],
        prometheus_port=settings.agent_metrics_port,
        **options,
    )
    # Explicit dispatch: the agent only joins rooms that request it by name (see api/routers/calls).
    server.rtc_session(entrypoint, agent_name=settings.agent_name, on_session_end=on_session_end)
    heartbeat = WorkerHeartbeat(settings)
    server.on("worker_registered", heartbeat.on_registered)
    sys.argv = ["voice-platform agent", *argv]
    try:
        cli.run_app(server)
    finally:
        try:
            asyncio.run(heartbeat.remove_record())
        except Exception:
            # Not fatal: the record goes stale on its own within AGENT_STALE_AFTER_SECONDS.
            logger.warning("Could not remove the worker heartbeat", exc_info=True)
