"""What every kind of tool shares: checking the model's arguments, refusing internal network
addresses, and the outcome the model receives."""

from __future__ import annotations

import asyncio
import ipaddress
from dataclasses import dataclass
from typing import Any

from voice_platform.tools.spec import AnyToolSpec


class ToolInputError(Exception):
    """The tool cannot run with these arguments or this setup. The message is meant for the
    model (and the dashboard's test panel)."""


@dataclass(frozen=True)
class ToolOutcome:
    output: str  # what the model receives
    ok: bool
    http_status: int | None
    duration_ms: float


_PYTHON_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "number": (int, float),
    "integer": (int,),
    "boolean": (bool,),
}


def validate_arguments(spec: AnyToolSpec, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments the tool accepts, type-checked; optional ones not given are left out."""
    known = {p.name: p for p in spec.parameters}
    if unknown := sorted(set(arguments) - set(known)):
        raise ToolInputError(f"Unknown arguments: {', '.join(unknown)}")
    values: dict[str, Any] = {}
    for parameter in spec.parameters:
        value = arguments.get(parameter.name)
        if value is None:
            if parameter.required:
                raise ToolInputError(f"Missing required argument: {parameter.name}")
            continue
        # bool is an int in Python: a boolean is never accepted for a number, and vice versa.
        is_bool = isinstance(value, bool)
        if is_bool != (parameter.type == "boolean") or not isinstance(
            value, _PYTHON_TYPES[parameter.type]
        ):
            raise ToolInputError(f"{parameter.name} must be a {parameter.type}")
        if parameter.enum is not None and value not in parameter.enum:
            raise ToolInputError(f"{parameter.name} must be one of: {', '.join(parameter.enum)}")
        values[parameter.name] = value
    return values


async def check_destination(host: str, port: int, allow_private: bool) -> None:
    """Refuse hosts that are (or resolve to) private or internal addresses: a tool must not
    reach the platform's own network."""
    if allow_private:
        return
    try:
        addresses = [ipaddress.ip_address(host.strip("[]"))]
    except ValueError:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, port)
        except OSError as exc:  # the host name does not resolve
            raise ToolInputError("The service could not be reached") from exc
        addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    if not addresses or any(not address.is_global for address in addresses):
        raise ToolInputError("The tool's address is a private or internal network address")


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + " …(truncated)"
