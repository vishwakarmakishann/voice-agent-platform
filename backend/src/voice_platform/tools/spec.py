"""What a tool is: the parameters the model fills in, and what they become: an HTTP request or a
read-only database query written by the tool's owner (the model never writes SQL).

A spec never contains secret values: those are stored encrypted on the tool (see secrets.py), so
specs can be frozen into agent versions and call records safely.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    field_validator,
    model_validator,
)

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


class _ToolSpecBase(_Strict):
    # Tells the model when to use the tool, e.g. "Look up an order's delivery status".
    description: str = Field(min_length=1, max_length=1000)
    parameters: list[ToolParameter] = Field(default_factory=list, max_length=20)
    # Said while the tool runs, e.g. "One moment, let me check that."
    filler_message: str | None = Field(default=None, max_length=300)

    @field_validator("filler_message", mode="before")
    @classmethod
    def _strip_filler(cls, value: object) -> object:
        return (value.strip() or None) if isinstance(value, str) else value

    @model_validator(mode="after")
    def _check_parameter_names(self) -> Self:
        names = [p.name for p in self.parameters]
        if len(set(names)) != len(names):
            raise ValueError("Parameter names must be unique")
        return self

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


class HttpToolSpec(_ToolSpecBase):
    kind: Literal["http"]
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

    @model_validator(mode="after")
    def _check(self) -> Self:
        names = [p.name for p in self.parameters]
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

    def secret_fields(self) -> frozenset[str]:
        """The ToolSecret fields this spec needs."""
        return _AUTH_SECRET_FIELDS[self.auth.type]


_AUTH_SECRET_FIELDS: dict[AuthType, frozenset[str]] = {
    "none": frozenset(),
    "bearer": frozenset({"token"}),
    "api_key_header": frozenset({"api_key"}),
    "basic": frozenset({"username", "password"}),
}


# -- database tools ----------------------------------------------------------------

_HOST = re.compile(r"^[A-Za-z0-9.\-:\[\]]+$")
_READ_START = re.compile(r"^\s*(select|with|values|table)\b", re.IGNORECASE)
_WRITE_START = re.compile(r"^\s*(select|with|insert|update|delete)\b", re.IGNORECASE)


class DatabaseConnection(_Strict):
    """Where a database tool connects. The password is the tool's secret."""

    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=63)
    username: str = Field(min_length=1, max_length=63)
    # TLS: require (encrypted), verify-full (encrypted, server certificate checked), or disable.
    ssl: Literal["disable", "require", "verify-full"] = "require"

    @field_validator("host")
    @classmethod
    def _check_host(cls, value: str) -> str:
        if not _HOST.match(value):
            raise ValueError("Enter a host name or IP address, without a scheme or path")
        return value


@dataclass(frozen=True)
class _SqlScan:
    # The query with every {parameter} outside quotes and comments replaced by $1, $2, ...
    sql: str
    # The parameter bound to $1, $2, ... in order.
    order: tuple[str, ...]


def _scan_sql(query: str, parameters: set[str]) -> _SqlScan:
    """Find {parameter} placeholders outside string literals, quoted identifiers and comments,
    and check the query is one statement. Raises ValueError with a message for the editor."""
    out: list[str] = []
    order: list[str] = []
    i, n = 0, len(query)
    while i < n:
        ch = query[i]
        if ch in ("'", '"'):  # string literal or quoted identifier; doubled quote escapes
            end = i + 1
            while end < n and not (query[end] == ch and query[end + 1 : end + 2] != ch):
                end += 2 if query[end] == ch else 1
            literal = query[i : end + 1]
            for name in PLACEHOLDER.findall(literal):
                if name in parameters:
                    raise ValueError(
                        f"{{{name}}} is inside quotes, where it would be read as text: write it"
                        f" without quotes, e.g. name ILIKE '%' || {{{name}}} || '%'"
                    )
            out.append(literal)
            i = end + 1
        elif query.startswith("--", i):
            end = query.find("\n", i)
            end = n if end == -1 else end
            out.append(query[i:end])
            i = end
        elif query.startswith("/*", i):
            end = query.find("*/", i + 2)
            end = n if end == -1 else end + 2
            out.append(query[i:end])
            i = end
        elif ch == "$" and (match := re.match(r"\$([A-Za-z_]\w*)?\$", query[i:])):
            tag = match.group(0)  # dollar-quoted string: $$...$$ or $tag$...$tag$
            end = query.find(tag, i + len(tag))
            end = n if end == -1 else end + len(tag)
            out.append(query[i:end])
            i = end
        elif ch == "$" and query[i + 1 : i + 2].isdigit():
            raise ValueError("Use {parameter} placeholders instead of $1, $2, ...")
        elif ch == "{" and (match := PLACEHOLDER.match(query, i)):
            name = match.group(1)
            if name not in parameters:
                raise ValueError(f"Unknown placeholder: {{{name}}}")
            if name not in order:
                order.append(name)
            out.append(f"${order.index(name) + 1}")
            i = match.end()
        elif ch == ";":
            if query[i + 1 :].strip():
                raise ValueError("Use a single statement, without ; between statements")
            i = n  # a trailing semicolon is dropped
        else:
            out.append(ch)
            i += 1
    return _SqlScan("".join(out).strip(), tuple(order))


class DatabaseToolSpec(_ToolSpecBase):
    """A statement the tool's owner writes; the model only supplies the {parameters}, which are
    sent to the database as bound values, never as SQL."""

    kind: Literal["database"]
    engine: Literal["postgresql"] = "postgresql"
    # read: the statement runs in a read-only transaction. write: it may change data, e.g. call
    # a database function that places an order; give such tools a login limited to that.
    access: Literal["read", "write"] = "read"
    connection: DatabaseConnection
    # e.g. SELECT name, quantity FROM inventory WHERE name ILIKE '%' || {product} || '%'
    query: str = Field(min_length=1, max_length=10_000)
    max_rows: int = Field(default=20, ge=1, le=200)
    # The model receives at most this many characters of the result.
    max_chars: int = Field(default=2000, ge=100, le=20_000)
    timeout_seconds: float = Field(default=5, ge=0.5, le=30)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.access == "read" and not _READ_START.match(self.query):
            raise ValueError(
                "A read-only tool runs a SELECT (or WITH ... SELECT): allow it to change data to"
                " use INSERT, UPDATE or DELETE"
            )
        if self.access == "write" and not _WRITE_START.match(self.query):
            raise ValueError("Use one SELECT, WITH, INSERT, UPDATE or DELETE statement")
        names = {p.name for p in self.parameters}
        scan = _scan_sql(self.query, names)
        if unused := sorted(names - set(scan.order)):
            raise ValueError(f"Parameters not used in the query: {', '.join(unused)}")
        return self

    def compiled(self) -> tuple[str, tuple[str, ...]]:
        """The SQL with $n placeholders, and the parameter bound to each, in order."""
        scan = _scan_sql(self.query, {p.name for p in self.parameters})
        return scan.sql, scan.order

    def secret_fields(self) -> frozenset[str]:
        return frozenset({"password"})


AnyToolSpec = HttpToolSpec | DatabaseToolSpec
# A tool's spec in API bodies and stored JSON, told apart by its "kind".
ToolSpec = Annotated[AnyToolSpec, Field(discriminator="kind")]
_TOOL_SPEC: TypeAdapter[AnyToolSpec] = TypeAdapter(ToolSpec)


def parse_spec(data: object) -> AnyToolSpec:
    return _TOOL_SPEC.validate_python(data)


class ToolSecret(_Strict):
    """Secret values, matching the spec's authentication type. Never part of a spec."""

    token: str | None = Field(default=None, min_length=1, max_length=4000)
    api_key: str | None = Field(default=None, min_length=1, max_length=4000)
    username: str | None = Field(default=None, min_length=1, max_length=500)
    password: str | None = Field(default=None, min_length=1, max_length=4000)

    def check_for(self, spec: AnyToolSpec) -> None:
        required = spec.secret_fields()
        given = {name for name, value in self.model_dump().items() if value is not None}
        if given != required:
            expected = ", ".join(sorted(required)) or "nothing"
            raise ValueError(f"This tool's credentials are: {expected}")
