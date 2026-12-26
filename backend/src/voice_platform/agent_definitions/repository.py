"""Agents and their versions, as one organization sees them, plus the worker's version lookup.

Versioning rules: an agent has at most one editable draft; publishing freezes the draft as the
next numbered version and makes it what calls use; published versions never change. Concurrent
edits are detected with the draft's `revision`, and the agent row is locked while drafts are
created or published, so version numbers and the one-draft rule hold under concurrency.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from voice_platform.agent_definitions.definition import AgentDefinition
from voice_platform.db.base import utcnow
from voice_platform.db.models import Agent, AgentVersion
from voice_platform.enums import AgentVersionStatus


class AgentError(Exception):
    """A request refused by an agent rule. The message is safe to show to the user."""


class Conflict(AgentError):
    pass


class StaleDraft(Conflict):
    def __init__(self) -> None:
        super().__init__("Someone else changed this draft. Reload to see their changes.")


class AgentRepository:
    def __init__(self, session: AsyncSession, organization_id: uuid.UUID) -> None:
        self.db = session
        self.organization_id = organization_id

    @property
    def _in_org(self) -> ColumnElement[bool]:
        return Agent.organization_id == self.organization_id

    # -- agents -------------------------------------------------------------

    async def list_agents(self, *, include_archived: bool = False) -> list[Agent]:
        statement = select(Agent).where(self._in_org)
        if not include_archived:
            statement = statement.where(Agent.archived_at.is_(None))
        rows = await self.db.scalars(statement.order_by(func.lower(Agent.name)))
        return list(rows.all())

    async def get(self, agent_id: uuid.UUID, *, for_update: bool = False) -> Agent | None:
        statement = select(Agent).where(Agent.id == agent_id, self._in_org)
        if for_update:
            statement = statement.with_for_update()
        return await self.db.scalar(statement)

    async def create(
        self, name: str, definition: AgentDefinition, created_by_user_id: uuid.UUID
    ) -> Agent:
        agent = Agent(
            organization_id=self.organization_id, name=name, created_by_user_id=created_by_user_id
        )
        self.db.add(agent)
        await self._flush_unique_name(name)
        self.db.add(
            AgentVersion(
                agent_id=agent.id,
                status=AgentVersionStatus.DRAFT,
                definition=definition.model_dump(mode="json"),
                revision=1,
                created_by_user_id=created_by_user_id,
            )
        )
        await self.db.flush()
        return agent

    async def rename(self, agent: Agent, name: str) -> None:
        agent.name = name
        await self._flush_unique_name(name)

    async def set_archived(self, agent: Agent, archived: bool) -> None:
        agent.archived_at = utcnow() if archived else None
        await self._flush_unique_name(agent.name)

    async def _flush_unique_name(self, name: str) -> None:
        try:
            async with self.db.begin_nested():
                await self.db.flush()
        except IntegrityError as exc:
            raise Conflict(f"An agent named {name!r} already exists") from exc

    # -- versions -----------------------------------------------------------

    async def draft(self, agent: Agent) -> AgentVersion | None:
        return await self.db.scalar(
            select(AgentVersion).where(
                AgentVersion.agent_id == agent.id, AgentVersion.status == AgentVersionStatus.DRAFT
            )
        )

    async def published(self, agent: Agent) -> AgentVersion | None:
        if agent.published_version_id is None:
            return None
        return await self.db.get(AgentVersion, agent.published_version_id)

    async def versions(self, agent: Agent) -> list[AgentVersion]:
        """Published versions, newest first."""
        rows = await self.db.scalars(
            select(AgentVersion)
            .where(
                AgentVersion.agent_id == agent.id,
                AgentVersion.status == AgentVersionStatus.PUBLISHED,
            )
            .order_by(AgentVersion.version_number.desc())
        )
        return list(rows.all())

    async def version(self, agent: Agent, number: int) -> AgentVersion | None:
        return await self.db.scalar(
            select(AgentVersion).where(
                AgentVersion.agent_id == agent.id, AgentVersion.version_number == number
            )
        )

    async def save_draft(
        self,
        agent: Agent,
        definition: AgentDefinition,
        *,
        expected_revision: int | None,
        user_id: uuid.UUID,
    ) -> AgentVersion:
        """Create or replace the draft. `expected_revision` is the revision the editor started
        from (None when there was no draft); a mismatch means someone else saved meanwhile."""
        await self._lock(agent)
        draft = await self.draft(agent)
        if draft is None:
            if expected_revision is not None:
                raise StaleDraft
            draft = AgentVersion(
                agent_id=agent.id,
                status=AgentVersionStatus.DRAFT,
                definition=definition.model_dump(mode="json"),
                revision=1,
                created_by_user_id=user_id,
            )
            self.db.add(draft)
        else:
            if expected_revision != draft.revision:
                raise StaleDraft
            draft.definition = definition.model_dump(mode="json")
            draft.revision += 1
        await self.db.flush()
        return draft

    async def discard_draft(self, agent: Agent, *, expected_revision: int) -> None:
        await self._lock(agent)
        draft = await self.draft(agent)
        if draft is None or draft.revision != expected_revision:
            raise StaleDraft
        await self.db.delete(draft)
        await self.db.flush()

    async def publish(
        self,
        agent: Agent,
        *,
        expected_revision: int,
        notes: str | None,
        user_id: uuid.UUID,
        tool_snapshots: list[dict[str, Any]],
        builtin_tool_settings: dict[str, Any],
    ) -> AgentVersion:
        """Freeze the draft, with its tools as they are now: `tool_snapshots` (the organization's
        tools) and `builtin_tool_settings` (settings of the built-in tools it enables)."""
        await self._lock(agent)
        draft = await self.draft(agent)
        if draft is None or draft.revision != expected_revision:
            raise StaleDraft
        latest = await self.db.scalar(
            select(func.max(AgentVersion.version_number)).where(AgentVersion.agent_id == agent.id)
        )
        draft.status = AgentVersionStatus.PUBLISHED
        draft.version_number = (latest or 0) + 1
        draft.notes = notes
        draft.published_at = utcnow()
        draft.published_by_user_id = user_id
        draft.tool_snapshots = tool_snapshots
        draft.builtin_tool_settings = builtin_tool_settings
        agent.published_version_id = draft.id
        await self.db.flush()
        return draft

    async def _lock(self, agent: Agent) -> None:
        await self.db.execute(select(Agent.id).where(Agent.id == agent.id).with_for_update())


async def load_version_for_call(
    db: AsyncSession, version_id: uuid.UUID, organization_id: uuid.UUID
) -> tuple[Agent, AgentVersion]:
    """The agent version a job names, verified to belong to the job's organization."""
    version = await db.get(AgentVersion, version_id)
    agent = await db.get(Agent, version.agent_id) if version else None
    if version is None or agent is None or agent.organization_id != organization_id:
        raise LookupError(f"Agent version {version_id} not found in the call's organization")
    return agent, version
