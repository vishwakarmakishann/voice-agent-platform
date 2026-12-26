"""Exercise each configured provider's SDK once per job process, before it takes a call.

The SDKs build some of their machinery on first use: Google's client setup and its request data
types, the OpenAI-compatible client (Groq). Measured at roughly 50-115 ms per provider, all CPU,
which in a call blocks the event loop while the call starts and on the first reply. The worker's
prewarm hook runs this beforehand, so calls only pay the much smaller per-call costs.

No network requests are made and no model names are needed.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable


def _warm_google() -> None:
    from google import genai
    from google.genai import types

    with genai.Client(api_key="warm-up"):
        pass
    # The request types a call builds (instructions, tools, thinking options, messages).
    types.GenerateContentConfig(
        system_instruction=[types.Part(text="warm-up")],
        tools=[
            types.Tool(
                function_declarations=[
                    types.FunctionDeclaration(
                        name="warm_up",
                        description="warm-up",
                        parameters_json_schema={"type": "object", "properties": {}},
                    )
                ]
            )
        ],
        thinking_config=types.ThinkingConfig(thinking_budget=0),
    )
    types.Content(role="user", parts=[types.Part(text="warm-up")])


def _warm_openai_compatible() -> None:
    import openai

    async def create_and_close() -> None:
        await openai.AsyncClient(api_key="warm-up").close()

    asyncio.run(create_and_close())


_WARMERS: dict[str, Callable[[], None]] = {
    "google": _warm_google,
    "groq": _warm_openai_compatible,
}


def warm_providers(providers: Iterable[str]) -> None:
    """Warm the SDKs of `providers` (those without first-use costs are skipped)."""
    for provider in sorted(set(providers)):
        warmer = _WARMERS.get(provider)
        if warmer is not None:
            warmer()
