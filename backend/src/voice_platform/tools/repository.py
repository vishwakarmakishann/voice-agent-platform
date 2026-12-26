"""An organization's tools, plus the worker's lookup of the tools a call may use."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from voice_platform.db.base import utcnow
from voice_platform.db.models import AgentVersion, Tool
from voice_platform.enums import AgentVersionStatus
from voice_platform.tools.builtins import RESERVED_NAMES
from voice_platform.tools.spec import HttpToolSpec


class ToolConflict(Exception):
    """A tool change refused by a naming rule. The message is safe to show."""


@dataclass(frozen=True)
class ToolSnapshot:
    """A tool as an agent version freezes it: everything except secrets."""

    id: uuid.UUID
    name: str
    revision: int
    spec: HttpToolSpec

    @classmethod
    def of(cls, tool: Tool) -> ToolSnapshot:
        return cls(tool.id, tool.name, tool.revision, HttpToolSpec.model_validate(tool.spec))

    def to_json(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "revision": self.revision,
            "spec": self.spec.model_dump(mode="json"),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> ToolSnapshot:
        return cls(
            uuid.UUID(data["id"]),
            data["name"],
            int(data["revision"]),
            HttpToolSpec.model_validate(data["spec"]),
        )


class ToolRepository:
    def __init__(self, session: AsyncSession, organization_id: uuid.UUID) -> None:
        self.db = session
        self.organization_id = organization_id

    @property
    def _in_org(self) -> ColumnElement[bool]:
        return Tool.organization_id == self.organization_id

    async def list_tools(self, *, include_archived: bool = False) -> list[Tool]:
        statement = select(Tool).where(self._in_org)
        if not include_archived:
            statement = statement.where(Tool.archived_at.is_(None))
        return list((await self.db.scalars(statement.order_by(Tool.name))).all())

    async def get(self, tool_id: uuid.UUID) -> Tool | None:
        return await self.db.scalar(select(Tool).where(Tool.id == tool_id, self._in_org))

    async def active(self, tool_ids: list[uuid.UUID]) -> dict[uuid.UUID, Tool]:
        """The organization's active tools among `tool_ids`."""
        if not tool_ids:
            return {}
        rows = await self.db.scalars(
            select(Tool).where(self._in_org, Tool.id.in_(tool_ids), Tool.archived_at.is_(None))
        )
        return {tool.id: tool for tool in rows.all()}

    async def create(
        self, name: str, spec: HttpToolSpec, secret_ciphertext: str | None, user_id: uuid.UUID
    ) -> Tool:
        _check_name(name)
        tool = Tool(
            organization_id=self.organization_id,
            name=name,
            spec=spec.model_dump(mode="json"),
            revision=1,
            secret_ciphertext=secret_ciphertext,
            created_by_user_id=user_id,
        )
        self.db.add(tool)
        await self._flush_unique(name)
        return tool

    async def update(self, tool: Tool, *, name: str | None, spec: HttpToolSpec | None) -> None:
        """Change the name or spec; each change is a new revision of the tool."""
        changed = False
        if name is not None and name != tool.name:
            _check_name(name)
            tool.name = name
            changed = True
        if spec is not None and spec.model_dump(mode="json") != tool.spec:
            tool.spec = spec.model_dump(mode="json")
            changed = True
        if changed:
            tool.revision += 1
            await self._flush_unique(tool.name)

    async def set_secret(self, tool: Tool, secret_ciphertext: str | None) -> None:
        tool.secret_ciphertext = secret_ciphertext
        await self.db.flush()

    async def set_archived(self, tool: Tool, archived: bool) -> None:
        tool.archived_at = utcnow() if archived else None
        await self._flush_unique(tool.name)

    async def _flush_unique(self, name: str) -> None:
        try:
            async with self.db.begin_nested():
                await self.db.flush()
        except IntegrityError as exc:
            raise ToolConflict(f"A tool named {name!r} already exists") from exc


def _check_name(name: str) -> None:
    if name in RESERVED_NAMES:
        raise ToolConflict(f"{name!r} is the name of a built-in tool")


@dataclass(frozen=True)
class CallTool:
    snapshot: ToolSnapshot
    secret_ciphertext: str | None


async def load_call_tools(
    db: AsyncSession,
    organization_id: uuid.UUID,
    version: AgentVersion,
    tool_ids: list[uuid.UUID],
) -> list[CallTool]:
    """The HTTP tools a call uses: frozen in a published version, current for a draft.

    Secrets are always the tools' current ones, so rotating a credential needs no republish.
    """
    if version.status is AgentVersionStatus.PUBLISHED and version.tool_snapshots is not None:
        snapshots = [ToolSnapshot.from_json(item) for item in version.tool_snapshots]
    else:
        current = await ToolRepository(db, organization_id).active(tool_ids)
        snapshots = [ToolSnapshot.of(current[i]) for i in tool_ids if i in current]
    if not snapshots:
        return []
    rows = await db.execute(
        select(Tool.id, Tool.secret_ciphertext).where(
            Tool.organization_id == organization_id, Tool.id.in_([s.id for s in snapshots])
        )
    )
    secrets = {tool_id: ciphertext for tool_id, ciphertext in rows}
    return [CallTool(s, secrets.get(s.id)) for s in snapshots]
