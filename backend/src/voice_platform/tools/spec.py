"""What an HTTP tool is: the parameters the model fills in and the request they become.

A spec never contains secret values: those are stored encrypted on the tool (see secrets.py) and
referenced by the authentication type only, so specs can be frozen into agent versions and call
records safely.
"""

from __future__ import annotations

import re
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# The model calls a tool by name: function names allowed by the LLM providers' tool APIs.
TOOL_NAME_PATTERN = r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$"
_PARAMETER_NAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
# HTTP header field name characters (RFC 9110 token).
_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")

ParameterType = Literal["string", "number", "integer", "boolean"]
AuthType = Literal["none", "bearer", "api_key_header", "basic"]


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ToolParameter(_Strict):
    name: str = Field(min_length=1, max_length=64)
    type: ParameterType = "string"
    # Tells the model what to put here, e.g. "The order number the caller reads out".
    description: str = Field(min_length=1, max_length=500)
    required: bool = True
    # Allowed values (strings only); none: any value of the type.
    enum: list[str] | None = Field(default=None, min_length=1, max_length=50)

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not _PARAMETER_NAME.match(value):
            raise ValueError("Use letters, digits and underscores, starting with a letter")
        return value

    @model_validator(mode="after")
    def _check_enum(self) -> Self:
        if self.enum is not None and self.type != "string":
            raise ValueError("Allowed values are only supported for text parameters")
        return self


class NameValue(_Strict):
    name: str = Field(min_length=1, max_length=200)
    value: str = Field(max_length=2000)


class Header(NameValue):
    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not _HEADER_NAME.match(value):
            raise ValueError(f"{value!r} is not a valid header name")
        if value.lower() == "authorization":
            raise ValueError("Set authorization in the authentication section, not as a header")
        return value

    @field_validator("value")
    @classmethod
    def _no_line_breaks(cls, value: str) -> str:
        if "\r" in value or "\n" in value:
            raise ValueError("Header values cannot contain line breaks")
        return value


class Authentication(_Strict):
    type: AuthType = "none"
    # For api_key_header: the header that carries the key, e.g. X-API-Key.
    header_name: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.type == "api_key_header":
            if not self.header_name or not _HEADER_NAME.match(self.header_name):
                raise ValueError("An API key needs a valid header name")
        elif self.header_name is not None:
            raise ValueError("A header name is only used for API key authentication")
        return self


class ResponseHandling(_Strict):
    # Dot path into a JSON response, e.g. "data.status"; none: the whole response.
    path: str | None = Field(default=None, max_length=200)
    # The model receives at most this many characters of the response.
    max_chars: int = Field(default=2000, ge=100, le=20_000)


class HttpToolSpec(_Strict):
    # Tells the model when to use the tool, e.g. "Look up an order's delivery status".
    description: str = Field(min_length=1, max_length=1000)
    parameters: list[ToolParameter] = Field(default_factory=list, max_length=20)
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    # May contain {parameter} placeholders in the path, e.g. https://api.example.com/orders/{id}.
    url: str = Field(min_length=1, max_length=2000)
    # Values may be a {parameter} placeholder or fixed text.
    query: list[NameValue] = Field(default_factory=list, max_length=20)
    headers: list[Header] = Field(default_factory=list, max_length=20)
    # json: parameters not used in the URL or query are sent as a JSON object.
    body: Literal["none", "json"] = "none"
    auth: Authentication = Authentication()
    response: ResponseHandling = ResponseHandling()
    timeout_seconds: float = Field(default=10, ge=0.5, le=30)
    # Said while the request runs, e.g. "One moment, let me check that."
    filler_message: str | None = Field(default=None, max_length=300)

    @field_validator("filler_message", mode="before")
    @classmethod
    def _strip_filler(cls, value: object) -> object:
        return (value.strip() or None) if isinstance(value, str) else value

    @model_validator(mode="after")
    def _check(self) -> Self:
        names = [p.name for p in self.parameters]
        if len(set(names)) != len(names):
            raise ValueError("Parameter names must be unique")
        parts = urlsplit(self.url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("The URL must start with http:// or https:// and name a host")
        if PLACEHOLDER.search(parts.netloc):
            raise ValueError("Placeholders are only allowed in the URL path, not the host")
        if parts.query or parts.fragment:
            raise ValueError("Put query parameters in the query section")
        used = set(PLACEHOLDER.findall(parts.path))
        for item in self.query:
            used.update(PLACEHOLDER.findall(item.value))
        if unknown := sorted(used - set(names)):
            raise ValueError(f"Unknown placeholders: {', '.join(unknown)}")
        if self.body == "json" and self.method in ("GET", "DELETE"):
            raise ValueError(f"A {self.method} request cannot have a JSON body")
        return self

    def placeholders(self) -> set[str]:
        """Parameters used in the URL path or query (the rest can go into the JSON body)."""
        used = set(PLACEHOLDER.findall(urlsplit(self.url).path))
        for item in self.query:
            used.update(PLACEHOLDER.findall(item.value))
        return used

    def parameters_schema(self) -> dict[str, Any]:
        """The JSON schema of the arguments, as the model sees it."""
        properties: dict[str, Any] = {}
        for p in self.parameters:
            schema: dict[str, Any] = {"type": p.type, "description": p.description}
            if p.enum is not None:
                schema["enum"] = p.enum
            properties[p.name] = schema
        return {
            "type": "object",
            "properties": properties,
            "required": [p.name for p in self.parameters if p.required],
            "additionalProperties": False,
        }


class ToolSecret(_Strict):
    """Secret values, matching the spec's authentication type. Never part of a spec."""

    token: str | None = Field(default=None, min_length=1, max_length=4000)
    api_key: str | None = Field(default=None, min_length=1, max_length=4000)
    username: str | None = Field(default=None, min_length=1, max_length=500)
    password: str | None = Field(default=None, min_length=1, max_length=4000)

    def check_for(self, auth: AuthType) -> None:
        required = {
            "none": set(),
            "bearer": {"token"},
            "api_key_header": {"api_key"},
            "basic": {"username", "password"},
        }[auth]
        given = {name for name, value in self.model_dump().items() if value is not None}
        if given != required:
            expected = ", ".join(sorted(required)) or "nothing"
            raise ValueError(f"This authentication needs {expected}")
