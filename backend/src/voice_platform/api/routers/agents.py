"""Agents of the active organization: reading is open to members, changes need an owner or
admin. A draft is edited freely; publishing makes it the numbered version calls use."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from voice_platform.agent_definitions.definition import AgentDefinition
from voice_platform.agent_definitions.repository import (
    AgentError,
    AgentRepository,
    Conflict,
)
from voice_platform.api.deps import CatalogDep, OrgCtx, OrgManager, SessionDep, SettingsDep
from voice_platform.api.schemas import (
    AgentCreate,
    AgentDetail,
    AgentDraftOut,
    AgentSummary,
    AgentUpdate,
    AgentVersionOut,
    AgentVersionSummary,
    DraftSave,
    ModelListOut,
    ModelOut,
    ProvidersOut,
    PublishRequest,
    RestoreRequest,
)
from voice_platform.config import ApiSettings
from voice_platform.db.models import Agent, AgentVersion, User
from voice_platform.providers import LLM_BUILDERS, STT_BUILDERS, TTS_BUILDERS
from voice_platform.providers.catalog import CatalogError, ModelKind
from voice_platform.tools.repository import ToolRepository, ToolSnapshot

router = APIRouter(tags=["agents"])


@contextmanager
def _rules() -> Iterator[None]:
    """Turn a refused agent change into an HTTP error with the rule's message."""
    try:
        yield
    except AgentError as exc:
        code = (
            status.HTTP_409_CONFLICT if isinstance(exc, Conflict) else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(code, str(exc)) from exc


def _check_deployment(definition: AgentDefinition, settings: ApiSettings) -> None:
    """Refuse settings this installation cannot run: providers without a key, cloud-only modes."""
    missing = sorted(definition.providers - settings.configured_providers)
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"No API key is configured for: {', '.join(missing)}",
        )
    cloud_only = definition.turn_handling.interruption_mode == "adaptive"
    if cloud_only and not settings.livekit_cloud_inference:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Adaptive interruptions need LiveKit Cloud inference, which is not enabled here",
        )


async def _resolve_tools(repo: AgentRepository, definition: AgentDefinition) -> list[ToolSnapshot]:
    """The definition's HTTP tools as they are now; 422 if any is gone or archived."""
    tools = await ToolRepository(repo.db, repo.organization_id).active(definition.http_tools)
    if any(tool_id not in tools for tool_id in definition.http_tools):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Some selected tools no longer exist or are archived: remove them from the agent",
        )
    return [ToolSnapshot.of(tools[tool_id]) for tool_id in definition.http_tools]


async def _outdated_tools(repo: AgentRepository, published: AgentVersion | None) -> list[uuid.UUID]:
    """Tools the published version froze that have changed (or were archived) since."""
    if published is None or not published.tool_snapshots:
        return []
    frozen = [ToolSnapshot.from_json(item) for item in published.tool_snapshots]
    current = await ToolRepository(repo.db, repo.organization_id).active([t.id for t in frozen])
    return [t.id for t in frozen if t.id not in current or current[t.id].revision != t.revision]


async def _agent(repo: AgentRepository, agent_id: uuid.UUID) -> Agent:
    agent = await repo.get(agent_id)
    if agent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
    return agent


async def _publisher(repo: AgentRepository, version: AgentVersion) -> str | None:
    if version.published_by_user_id is None:
        return None
    user = await repo.db.get(User, version.published_by_user_id)
    return (user.display_name or user.email) if user else None


async def _version_out(repo: AgentRepository, version: AgentVersion) -> AgentVersionOut:
    return AgentVersionOut(
        **(await _version_summary(repo, version)).model_dump(),
        definition=AgentDefinition.model_validate(version.definition),
    )


async def _version_summary(repo: AgentRepository, version: AgentVersion) -> AgentVersionSummary:
    if version.version_number is None or version.published_at is None:
        raise ValueError("Not a published version")
    return AgentVersionSummary(
        version_number=version.version_number,
        notes=version.notes,
        published_at=version.published_at,
        published_by=await _publisher(repo, version),
    )


def _draft_out(draft: AgentVersion) -> AgentDraftOut:
    return AgentDraftOut(
        revision=draft.revision,
        definition=AgentDefinition.model_validate(draft.definition),
        updated_at=draft.updated_at,
    )


async def _summary(repo: AgentRepository, agent: Agent) -> AgentSummary:
    published = await repo.published(agent)
    draft = await repo.draft(agent)
    return AgentSummary(
        id=agent.id,
        name=agent.name,
        archived=agent.archived_at is not None,
        published_version_number=published.version_number if published else None,
        published_at=published.published_at if published else None,
        has_draft=draft is not None,
        updated_at=max(
            [agent.updated_at, *(v.updated_at for v in (published, draft) if v is not None)]
        ),
    )


async def _detail(repo: AgentRepository, agent: Agent) -> AgentDetail:
    published = await repo.published(agent)
    draft = await repo.draft(agent)
    return AgentDetail(
        **(await _summary(repo, agent)).model_dump(),
        draft=_draft_out(draft) if draft else None,
        published=await _version_out(repo, published) if published else None,
        outdated_tools=await _outdated_tools(repo, published),
    )


# -- providers ---------------------------------------------------------------------


@router.get("/api/providers", response_model=ProvidersOut)
async def list_providers(_: OrgCtx, settings: SettingsDep) -> ProvidersOut:
    configured = settings.configured_providers
    return ProvidersOut.model_validate(
        {
            "stt": sorted(p for p in STT_BUILDERS if p in configured),
            "llm": sorted(p for p in LLM_BUILDERS if p in configured),
            "tts": sorted(p for p in TTS_BUILDERS if p in configured),
            "livekit_cloud_inference": settings.livekit_cloud_inference,
        }
    )


@router.get("/api/providers/{kind}/{provider}/models", response_model=ModelListOut)
async def list_models(
    kind: ModelKind,
    provider: str,
    _: OrgCtx,
    settings: SettingsDep,
    catalog: CatalogDep,
) -> ModelListOut:
    """Models the provider currently offers for `kind`, fetched live (cached for a while)."""
    if provider not in settings.configured_providers or not catalog.supports(kind, provider):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No {kind} provider {provider!r}")
    try:
        result = await catalog.models(kind, provider)
    except CatalogError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return ModelListOut(
        models=[
            ModelOut(
                id=m.id,
                label=m.label,
                group=m.group,
                languages=list(m.languages),
                thinking=m.thinking,
            )
            for m in result.models
        ],
        language_names=result.language_names,
    )


# -- agents ------------------------------------------------------------------------


@router.get("/api/agents", response_model=list[AgentSummary])
async def list_agents(
    ctx: OrgCtx, session: SessionDep, include_archived: Annotated[bool, Query()] = False
) -> list[AgentSummary]:
    repo = AgentRepository(session, ctx.organization.id)
    return [
        await _summary(repo, agent)
        for agent in await repo.list_agents(include_archived=include_archived)
    ]


@router.post("/api/agents", response_model=AgentDetail, status_code=status.HTTP_201_CREATED)
async def create_agent(
    body: AgentCreate, ctx: OrgManager, session: SessionDep, settings: SettingsDep
) -> AgentDetail:
    """Create an agent with `definition` as its draft; publish it to take calls."""
    _check_deployment(body.definition, settings)
    repo = AgentRepository(session, ctx.organization.id)
    await _resolve_tools(repo, body.definition)
    with _rules():
        agent = await repo.create(body.name, body.definition, ctx.user.id)
    return await _detail(repo, agent)


@router.get("/api/agents/{agent_id}", response_model=AgentDetail)
async def get_agent(agent_id: uuid.UUID, ctx: OrgCtx, session: SessionDep) -> AgentDetail:
    repo = AgentRepository(session, ctx.organization.id)
    return await _detail(repo, await _agent(repo, agent_id))


@router.patch("/api/agents/{agent_id}", response_model=AgentDetail)
async def update_agent(
    agent_id: uuid.UUID, body: AgentUpdate, ctx: OrgManager, session: SessionDep
) -> AgentDetail:
    """Rename, archive (hide it and stop it taking calls) or unarchive an agent."""
    repo = AgentRepository(session, ctx.organization.id)
    agent = await _agent(repo, agent_id)
    with _rules():
        if body.name is not None:
            await repo.rename(agent, body.name)
        if body.archived is not None:
            await repo.set_archived(agent, body.archived)
    return await _detail(repo, agent)


@router.put("/api/agents/{agent_id}/draft", response_model=AgentDraftOut)
async def save_draft(
    agent_id: uuid.UUID,
    body: DraftSave,
    ctx: OrgManager,
    session: SessionDep,
    settings: SettingsDep,
) -> AgentDraftOut:
    _check_deployment(body.definition, settings)
    repo = AgentRepository(session, ctx.organization.id)
    agent = await _agent(repo, agent_id)
    await _resolve_tools(repo, body.definition)
    with _rules():
        draft = await repo.save_draft(
            agent, body.definition, expected_revision=body.revision, user_id=ctx.user.id
        )
    return _draft_out(draft)


@router.delete("/api/agents/{agent_id}/draft", status_code=status.HTTP_204_NO_CONTENT)
async def discard_draft(
    agent_id: uuid.UUID,
    ctx: OrgManager,
    session: SessionDep,
    revision: Annotated[int, Query(description="The revision of the draft being discarded")],
) -> None:
    repo = AgentRepository(session, ctx.organization.id)
    agent = await _agent(repo, agent_id)
    with _rules():
        await repo.discard_draft(agent, expected_revision=revision)


@router.post("/api/agents/{agent_id}/publish", response_model=AgentDetail)
async def publish_draft(
    agent_id: uuid.UUID,
    body: PublishRequest,
    ctx: OrgManager,
    session: SessionDep,
    settings: SettingsDep,
) -> AgentDetail:
    """Freeze the draft as the next version; new calls use it from now on."""
    repo = AgentRepository(session, ctx.organization.id)
    agent = await _agent(repo, agent_id)
    draft = await repo.draft(agent)
    snapshots: list[ToolSnapshot] = []
    if draft is not None:  # keys may have been removed, tools changed, since the draft was saved
        definition = AgentDefinition.model_validate(draft.definition)
        _check_deployment(definition, settings)
        snapshots = await _resolve_tools(repo, definition)
    notes = body.notes.strip() if body.notes and body.notes.strip() else None
    with _rules():
        await repo.publish(
            agent,
            expected_revision=body.revision,
            notes=notes,
            user_id=ctx.user.id,
            tool_snapshots=[snapshot.to_json() for snapshot in snapshots],
        )
    return await _detail(repo, agent)


@router.get("/api/agents/{agent_id}/versions", response_model=list[AgentVersionSummary])
async def list_versions(
    agent_id: uuid.UUID, ctx: OrgCtx, session: SessionDep
) -> list[AgentVersionSummary]:
    repo = AgentRepository(session, ctx.organization.id)
    agent = await _agent(repo, agent_id)
    return [await _version_summary(repo, v) for v in await repo.versions(agent)]


async def _published_version(repo: AgentRepository, agent: Agent, number: int) -> AgentVersion:
    version = await repo.version(agent, number)
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Version not found")
    return version


@router.get("/api/agents/{agent_id}/versions/{number}", response_model=AgentVersionOut)
async def get_version(
    agent_id: uuid.UUID, number: int, ctx: OrgCtx, session: SessionDep
) -> AgentVersionOut:
    repo = AgentRepository(session, ctx.organization.id)
    agent = await _agent(repo, agent_id)
    return await _version_out(repo, await _published_version(repo, agent, number))


@router.post("/api/agents/{agent_id}/versions/{number}/restore", response_model=AgentDraftOut)
async def restore_version(
    agent_id: uuid.UUID,
    number: int,
    body: RestoreRequest,
    ctx: OrgManager,
    session: SessionDep,
    settings: SettingsDep,
) -> AgentDraftOut:
    """Make a published version's definition the draft (publish it to use it again)."""
    repo = AgentRepository(session, ctx.organization.id)
    agent = await _agent(repo, agent_id)
    version = await _published_version(repo, agent, number)
    definition = AgentDefinition.model_validate(version.definition)
    _check_deployment(definition, settings)
    await _resolve_tools(repo, definition)
    with _rules():
        draft = await repo.save_draft(
            agent, definition, expected_revision=body.revision, user_id=ctx.user.id
        )
    return _draft_out(draft)
