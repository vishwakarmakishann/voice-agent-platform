"""The organization's tool library (HTTP and database tools, and the built-in tools' settings):
reading is open to members, changes need an owner or admin. Credentials are write-only: accepted
on create or update, stored encrypted, never returned."""

from __future__ import annotations

import uuid
from typing import Annotated

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, status

from voice_platform.agent_definitions.definition import ToolName
from voice_platform.api.deps import OrgCtx, OrgManager, SessionDep, SettingsDep
from voice_platform.api.schemas import (
    BuiltinToolOut,
    ToolCreate,
    ToolOut,
    ToolTestOut,
    ToolTestRequest,
    ToolUpdate,
)
from voice_platform.db.models import Tool
from voice_platform.tools.builtins import (
    BUILTIN_TOOLS,
    BUILTINS_BY_KEY,
    BuiltinTool,
    BuiltinToolSettings,
)
from voice_platform.tools.repository import (
    DEFAULT_BUILTIN,
    BuiltinSnapshot,
    ToolConflict,
    ToolRepository,
)
from voice_platform.tools.runtime import ToolRuntime
from voice_platform.tools.secrets import SecretBox, SecretsUnavailable
from voice_platform.tools.spec import AnyToolSpec, ToolSecret, parse_spec

router = APIRouter(prefix="/api/tools", tags=["tools"])


def _out(tool: Tool) -> ToolOut:
    return ToolOut(
        id=tool.id,
        name=tool.name,
        spec=parse_spec(tool.spec),
        revision=tool.revision,
        archived=tool.archived_at is not None,
        has_secret=tool.secret_ciphertext is not None,
        created_at=tool.created_at,
        updated_at=tool.updated_at,
    )


def _box(request: Request) -> SecretBox:
    box: SecretBox = request.app.state.secret_box
    return box


def _seal(box: SecretBox, secret: ToolSecret | None, spec: AnyToolSpec) -> str | None:
    """The credentials to store for `spec`, encrypted; 422 if they do not match it."""
    if not spec.secret_fields():
        if secret is not None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "This authentication needs no credentials",
            )
        return None
    if secret is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "This authentication needs credentials"
        )
    try:
        secret.check_for(spec)
        return box.encrypt(secret)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except SecretsUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


async def _tool(repo: ToolRepository, tool_id: uuid.UUID) -> Tool:
    tool = await repo.get(tool_id)
    if tool is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tool not found")
    return tool


def _builtin_out(tool: BuiltinTool, snapshot: BuiltinSnapshot) -> BuiltinToolOut:
    return BuiltinToolOut(
        key=tool.key,
        function_name=tool.function_name,
        title=tool.title,
        summary=tool.summary,
        description=tool.description,
        default_end_instructions=tool.default_end_instructions,
        settings=snapshot.settings,
        revision=snapshot.revision,
    )


@router.get("/builtins", response_model=list[BuiltinToolOut])
async def list_builtin_tools(ctx: OrgCtx, session: SessionDep) -> list[BuiltinToolOut]:
    settings = await ToolRepository(session, ctx.organization.id).builtin_settings()
    return [_builtin_out(t, settings.get(t.key, DEFAULT_BUILTIN)) for t in BUILTIN_TOOLS]


@router.put("/builtins/{key}", response_model=BuiltinToolOut)
async def update_builtin_tool(
    key: ToolName, body: BuiltinToolSettings, ctx: OrgManager, session: SessionDep
) -> BuiltinToolOut:
    """Change the organization's settings of a built-in tool (all fields empty: the defaults).
    Agents already published keep the settings they froze until they are published again."""
    try:
        body.check_for(key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    repo = ToolRepository(session, ctx.organization.id)
    snapshot = await repo.set_builtin_settings(key, body, ctx.user.id)
    return _builtin_out(BUILTINS_BY_KEY[key], snapshot)


@router.get("", response_model=list[ToolOut])
async def list_tools(
    ctx: OrgCtx, session: SessionDep, include_archived: Annotated[bool, Query()] = False
) -> list[ToolOut]:
    repo = ToolRepository(session, ctx.organization.id)
    return [_out(t) for t in await repo.list_tools(include_archived=include_archived)]


@router.post("", response_model=ToolOut, status_code=status.HTTP_201_CREATED)
async def create_tool(
    body: ToolCreate, request: Request, ctx: OrgManager, session: SessionDep
) -> ToolOut:
    ciphertext = _seal(_box(request), body.secret, body.spec)
    repo = ToolRepository(session, ctx.organization.id)
    try:
        tool = await repo.create(body.name, body.spec, ciphertext, ctx.user.id)
    except ToolConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return _out(tool)


@router.get("/{tool_id}", response_model=ToolOut)
async def get_tool(tool_id: uuid.UUID, ctx: OrgCtx, session: SessionDep) -> ToolOut:
    return _out(await _tool(ToolRepository(session, ctx.organization.id), tool_id))


@router.patch("/{tool_id}", response_model=ToolOut)
async def update_tool(
    tool_id: uuid.UUID, body: ToolUpdate, request: Request, ctx: OrgManager, session: SessionDep
) -> ToolOut:
    """Agents already published keep the version of the tool they froze until republished;
    new credentials take effect everywhere at once."""
    repo = ToolRepository(session, ctx.organization.id)
    tool = await _tool(repo, tool_id)
    current = parse_spec(tool.spec)
    spec = body.spec or current
    if spec.kind != current.kind:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "A tool's kind cannot change: create a new tool instead",
        )
    try:
        if spec.secret_fields() != current.secret_fields() or body.secret is not None:
            # Changing what credentials are needed replaces them (or removes them).
            await repo.set_secret(tool, _seal(_box(request), body.secret, spec))
        await repo.update(tool, name=body.name, spec=body.spec)
        if body.archived is not None:
            await repo.set_archived(tool, body.archived)
    except ToolConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return _out(tool)


@router.post("/{tool_id}/test", response_model=ToolTestOut)
async def test_tool(
    tool_id: uuid.UUID,
    body: ToolTestRequest,
    request: Request,
    ctx: OrgManager,
    session: SessionDep,
    settings: SettingsDep,
) -> ToolTestOut:
    """Run the tool once with `arguments`, exactly as a call would (a real request or query)."""
    tool = await _tool(ToolRepository(session, ctx.organization.id), tool_id)
    spec = parse_spec(tool.spec)
    try:
        secret = _box(request).decrypt(tool.secret_ciphertext) if tool.secret_ciphertext else None
    except SecretsUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    client: httpx.AsyncClient = request.app.state.tool_client
    runtime = ToolRuntime(
        http_client=client,
        allow_private_networks=settings.tools_allow_private_networks,
        max_response_bytes=settings.tool_response_max_bytes,
    )
    try:
        result = await runtime.run(str(tool.id), spec, secret, body.arguments)
    finally:
        await runtime.aclose()
    return ToolTestOut(
        ok=result.ok,
        output=result.output,
        http_status=result.http_status,
        duration_ms=result.duration_ms,
    )
