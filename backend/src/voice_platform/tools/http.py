"""Runs an HTTP tool: the model's arguments become a request; the response becomes the text the
model receives. Used by live calls and by the dashboard's "Test tool", so both behave alike.

Safety: arguments are validated against the tool's parameters; path values are URL-encoded;
private and internal addresses are refused unless explicitly allowed (a tool must not reach the
platform's own network); redirects are not followed; time and response size are bounded.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import httpx

from voice_platform.tools.spec import PLACEHOLDER, HttpToolSpec, ToolSecret


class ToolInputError(Exception):
    """The model's arguments do not fit the tool. The message is meant for the model."""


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


def validate_arguments(spec: HttpToolSpec, arguments: dict[str, Any]) -> dict[str, Any]:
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


def _text(value: Any) -> str:
    return ("true" if value else "false") if isinstance(value, bool) else str(value)


def _fill(template: str, values: dict[str, Any], encode: bool) -> str | None:
    """`template` with placeholders replaced; None if a placeholder has no value."""
    missing = [name for name in PLACEHOLDER.findall(template) if name not in values]
    if missing:
        return None

    def replace(match: Any) -> str:
        text = _text(values[match.group(1)])
        return quote(text, safe="") if encode else text

    return PLACEHOLDER.sub(replace, template)


async def _check_destination(host: str, port: int, allow_private: bool) -> None:
    if allow_private:
        return
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, port)
        except OSError as exc:  # the host name does not resolve
            raise ToolInputError("The service could not be reached") from exc
        addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    if not addresses or any(not address.is_global for address in addresses):
        raise ToolInputError("The tool's address is a private or internal network address")


def _extract(body: str, path: str | None) -> str:
    if path is None:
        return body
    try:
        node: Any = json.loads(body)
    except json.JSONDecodeError:
        return "The response is not JSON, so the configured field cannot be read"
    for key in path.split("."):
        if isinstance(node, dict) and key in node:
            node = node[key]
        elif isinstance(node, list) and key.isdigit() and int(key) < len(node):
            node = node[int(key)]
        else:
            return f"The response has no field {path}"
    return node if isinstance(node, str) else json.dumps(node, ensure_ascii=False)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + " …(truncated)"


async def execute(
    spec: HttpToolSpec,
    secret: ToolSecret | None,
    arguments: dict[str, Any],
    *,
    client: httpx.AsyncClient,
    allow_private_networks: bool,
    max_response_bytes: int,
) -> ToolOutcome:
    started = time.monotonic()

    def outcome(output: str, ok: bool, status: int | None = None) -> ToolOutcome:
        return ToolOutcome(output, ok, status, round((time.monotonic() - started) * 1000, 1))

    try:
        values = validate_arguments(spec, arguments)
        parts = urlsplit(spec.url)
        path = _fill(parts.path, values, encode=True)
        if path is None:
            raise ToolInputError("A value needed in the address is missing")
        url = urlunsplit((parts.scheme, parts.netloc, path, "", ""))
        query: list[tuple[str, str | int | float | bool | None]] = []
        for item in spec.query:
            value = _fill(item.value, values, encode=False)
            if value is not None:  # an optional parameter that was not given
                query.append((item.name, value))
        headers = {h.name: h.value for h in spec.headers}
        auth: tuple[str, str] | None = None
        if spec.auth.type != "none":
            if secret is None:
                raise ToolInputError("The tool's credentials are not configured")
            if spec.auth.type == "bearer" and secret.token:
                headers["Authorization"] = f"Bearer {secret.token}"
            elif spec.auth.type == "api_key_header" and spec.auth.header_name and secret.api_key:
                headers[spec.auth.header_name] = secret.api_key
            elif spec.auth.type == "basic" and secret.username and secret.password:
                auth = (secret.username, secret.password)
            else:
                raise ToolInputError("The tool's credentials are incomplete")
        placeholders = spec.placeholders()
        body = {k: v for k, v in values.items() if k not in placeholders}
        port = parts.port or (443 if parts.scheme == "https" else 80)
        await _check_destination(parts.hostname or "", port, allow_private_networks)
    except ToolInputError as exc:
        return outcome(str(exc), ok=False)

    try:
        async with client.stream(
            spec.method,
            url,
            params=query,
            headers=headers,
            auth=auth,
            json=body if spec.body == "json" else None,
            timeout=spec.timeout_seconds,
            follow_redirects=False,
        ) as response:
            chunks: list[bytes] = []
            size = 0
            async for chunk in response.aiter_bytes():
                chunks.append(chunk)
                size += len(chunk)
                if size >= max_response_bytes:
                    break
            text = b"".join(chunks)[:max_response_bytes].decode(
                response.encoding or "utf-8", errors="replace"
            )
    except httpx.TimeoutException:
        return outcome(f"The request timed out after {spec.timeout_seconds:g} seconds", ok=False)
    except httpx.HTTPError:
        return outcome("The service could not be reached", ok=False)

    status = response.status_code
    if 300 <= status < 400:
        return outcome(
            "The service redirected to another address, which is not followed", False, status
        )
    if status >= 400:
        detail = _clip(text.strip(), 300)
        return outcome(f"The request failed with HTTP {status}: {detail}", False, status)
    return outcome(_clip(_extract(text, spec.response.path), spec.response.max_chars), True, status)
