"""An organization's tools, plus the worker's lookup of the tools a call may use."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy import ColumnElement, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from voice_platform.agent_definitions.definition import AgentDefinition, ToolName
from voice_platform.db.base import utcnow
from voice_platform.db.models import AgentVersion, BuiltinToolSetting, Tool
from voice_platform.enums import AgentVersionStatus
from voice_platform.tools.builtins import RESERVED_NAMES, BuiltinToolSettings
from voice_platform.tools.spec import HttpToolSpec

_TOOL_NAME: TypeAdapter[ToolName] = TypeAdapter(ToolName)


class ToolConflict(Exception):
    """A tool change refused by a naming rule. The message is safe to show."""


class ToolsUnavailable(Exception):
    """An agent refers to tools that no longer exist or are archived."""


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


@dataclass(frozen=True)
class BuiltinSnapshot:
    """A built-in tool's settings as an agent version freezes them (revision 0: defaults)."""

    revision: int
    settings: BuiltinToolSettings

    def to_json(self) -> dict[str, Any]:
        return {"revision": self.revision, "settings": self.settings.model_dump(mode="json")}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> BuiltinSnapshot:
        return cls(int(data["revision"]), BuiltinToolSettings.model_validate(data["settings"]))


DEFAULT_BUILTIN = BuiltinSnapshot(0, BuiltinToolSettings())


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

    async def builtin_settings(self) -> dict[ToolName, BuiltinSnapshot]:
        """The organization's settings of every built-in tool it has changed."""
        rows = await self.db.scalars(
            select(BuiltinToolSetting).where(
                BuiltinToolSetting.organization_id == self.organization_id
            )
        )
        return {
            _TOOL_NAME.validate_python(row.key): BuiltinSnapshot(
                row.revision, BuiltinToolSettings.model_validate(row.settings)
            )
            for row in rows.all()
        }

    async def set_builtin_settings(
        self, key: ToolName, settings: BuiltinToolSettings, user_id: uuid.UUID
    ) -> BuiltinSnapshot:
        """Store new settings; a change is a new revision."""
        where = (
            BuiltinToolSetting.organization_id == self.organization_id,
            BuiltinToolSetting.key == key,
        )
        if await self.db.scalar(select(BuiltinToolSetting.id).where(*where)) is None:
            if settings == BuiltinToolSettings():
                return DEFAULT_BUILTIN
            # Revision 0 (the defaults) until the update below; safe if two admins race here.
            await self.db.execute(
                insert(BuiltinToolSetting)
                .values(
                    id=uuid.uuid4(),
                    organization_id=self.organization_id,
                    key=key,
                    settings=BuiltinToolSettings().model_dump(mode="json"),
                    revision=0,
                )
                .on_conflict_do_nothing(index_elements=["organization_id", "key"])
            )
        row = await self.db.scalar(select(BuiltinToolSetting).where(*where).with_for_update())
        if row is None:
            raise RuntimeError("The settings row exists after the insert")
        stored = settings.model_dump(mode="json")
        if row.settings != stored or row.revision == 0:
            row.settings = stored
            row.revision += 1
            row.updated_by_user_id = user_id
            await self.db.flush()
        return BuiltinSnapshot(row.revision, settings)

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
class FrozenTools:
    """What publishing an agent version freezes: its tools as they are now (never secrets)."""

    custom: list[ToolSnapshot]
    builtins: dict[ToolName, BuiltinSnapshot]

    def custom_json(self) -> list[dict[str, Any]]:
        return [snapshot.to_json() for snapshot in self.custom]

    def builtins_json(self) -> dict[str, Any]:
        return {key: snapshot.to_json() for key, snapshot in self.builtins.items()}


async def current_tools(
    db: AsyncSession, organization_id: uuid.UUID, definition: AgentDefinition
) -> FrozenTools:
    """The definition's tools as they are now. Raises ToolsUnavailable if any is gone."""
    repo = ToolRepository(db, organization_id)
    active = await repo.active(definition.http_tools)
    if any(tool_id not in active for tool_id in definition.http_tools):
        raise ToolsUnavailable
    builtins = await repo.builtin_settings()
    return FrozenTools(
        custom=[ToolSnapshot.of(active[tool_id]) for tool_id in definition.http_tools],
        builtins={key: builtins.get(key, DEFAULT_BUILTIN) for key in definition.tools},
    )


def frozen_tools(version: AgentVersion) -> FrozenTools | None:
    """The tools a published version froze; None for a draft, which uses current tools."""
    if version.status is not AgentVersionStatus.PUBLISHED:
        return None
    return FrozenTools(
        custom=[ToolSnapshot.from_json(item) for item in version.tool_snapshots or []],
        builtins={
            _TOOL_NAME.validate_python(key): BuiltinSnapshot.from_json(item)
            for key, item in (version.builtin_tool_settings or {}).items()
        },
    )


async def outdated_tools(
    db: AsyncSession, organization_id: uuid.UUID, version: AgentVersion | None
) -> tuple[list[uuid.UUID], list[ToolName]]:
    """Tools a published version froze that changed (or were archived) since: its custom tools
    and its built-ins."""
    frozen = frozen_tools(version) if version is not None else None
    if frozen is None:
        return [], []
    repo = ToolRepository(db, organization_id)
    current = await repo.active([t.id for t in frozen.custom])
    custom = [
        t.id for t in frozen.custom if t.id not in current or current[t.id].revision != t.revision
    ]
    settings = await repo.builtin_settings()
    builtins = [
        key
        for key, snapshot in frozen.builtins.items()
        if settings.get(key, DEFAULT_BUILTIN).revision != snapshot.revision
    ]
    return custom, builtins


@dataclass(frozen=True)
class CallTool:
    snapshot: ToolSnapshot
    secret_ciphertext: str | None


@dataclass(frozen=True)
class CallTools:
    custom: list[CallTool]
    builtins: dict[ToolName, BuiltinToolSettings]


async def load_call_tools(
    db: AsyncSession,
    organization_id: uuid.UUID,
    version: AgentVersion,
    definition: AgentDefinition,
) -> CallTools:
    """The tools a call uses: frozen in a published version, current for a draft.

    Secrets are always the tools' current ones, so rotating a credential needs no republish.
    A draft whose tools were archived since it was saved runs without them.
    """
    frozen = frozen_tools(version)
    if frozen is None:
        repo = ToolRepository(db, organization_id)
        active = await repo.active(definition.http_tools)
        settings = await repo.builtin_settings()
        frozen = FrozenTools(
            custom=[ToolSnapshot.of(active[i]) for i in definition.http_tools if i in active],
            builtins={key: settings.get(key, DEFAULT_BUILTIN) for key in definition.tools},
        )
    secrets: dict[uuid.UUID, str | None] = {}
    if frozen.custom:
        rows = await db.execute(
            select(Tool.id, Tool.secret_ciphertext).where(
                Tool.organization_id == organization_id,
                Tool.id.in_([s.id for s in frozen.custom]),
            )
        )
        secrets = {tool_id: ciphertext for tool_id, ciphertext in rows}
    return CallTools(
        custom=[CallTool(s, secrets.get(s.id)) for s in frozen.custom],
        builtins={key: snapshot.settings for key, snapshot in frozen.builtins.items()},
    )
