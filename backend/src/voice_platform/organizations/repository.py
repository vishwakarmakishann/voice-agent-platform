"""Organizations and memberships, including the rules for changing who belongs to one."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from voice_platform.db.models import Organization, OrganizationMember, User, UserSession
from voice_platform.enums import MemberRole

_MANAGERS = (MemberRole.OWNER, MemberRole.ADMIN)


class OrganizationError(Exception):
    """A change refused by an organization rule. The message is safe to show to the user."""


class PermissionDenied(OrganizationError):
    pass


class Conflict(OrganizationError):
    pass


class RuleViolation(OrganizationError):
    pass


@dataclass(frozen=True)
class Actor:
    """Who is making a change, as seen from one organization."""

    role: MemberRole | None  # None: not a member of this organization
    is_platform_admin: bool

    @property
    def can_manage_members(self) -> bool:
        return self.is_platform_admin or self.role in _MANAGERS

    @property
    def can_manage_owners(self) -> bool:
        return self.is_platform_admin or self.role is MemberRole.OWNER


class OrganizationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.db = session

    # -- organizations ------------------------------------------------------

    async def get(self, organization_id: uuid.UUID) -> Organization | None:
        return await self.db.get(Organization, organization_id)

    async def list_with_member_counts(self) -> list[tuple[Organization, int]]:
        member_count = (
            select(func.count())
            .where(OrganizationMember.organization_id == Organization.id)
            .scalar_subquery()
        )
        rows = await self.db.execute(
            select(Organization, member_count).order_by(func.lower(Organization.name))
        )
        return [(org, count) for org, count in rows]

    async def create(self, name: str, slug: str, created_by_user_id: uuid.UUID) -> Organization:
        organization = Organization(name=name, slug=slug, created_by_user_id=created_by_user_id)
        self.db.add(organization)
        try:
            async with self.db.begin_nested():
                await self.db.flush()
        except IntegrityError as exc:
            raise Conflict(f"The short name {slug!r} is already taken") from exc
        return organization

    # -- memberships --------------------------------------------------------

    async def memberships_of(self, user_id: uuid.UUID) -> list[OrganizationMember]:
        rows = await self.db.scalars(
            select(OrganizationMember)
            .join(Organization, Organization.id == OrganizationMember.organization_id)
            .where(OrganizationMember.user_id == user_id)
            .order_by(func.lower(Organization.name))
        )
        return list(rows.all())

    async def membership(
        self, organization_id: uuid.UUID, user_id: uuid.UUID
    ) -> OrganizationMember | None:
        return await self.db.get(OrganizationMember, (organization_id, user_id))

    async def members(self, organization_id: uuid.UUID) -> list[OrganizationMember]:
        rows = await self.db.scalars(
            select(OrganizationMember)
            .where(OrganizationMember.organization_id == organization_id)
            .order_by(OrganizationMember.created_at)
        )
        return list(rows.all())

    async def add_member(
        self, organization_id: uuid.UUID, user: User, role: MemberRole, *, actor: Actor
    ) -> OrganizationMember:
        _require_manager(actor)
        if role is MemberRole.OWNER and not actor.can_manage_owners:
            raise PermissionDenied("Only an owner can add another owner")
        if await self.membership(organization_id, user.id) is not None:
            raise Conflict(f"{user.email} is already a member")
        member = OrganizationMember(organization_id=organization_id, user_id=user.id, role=role)
        self.db.add(member)
        await self.db.flush()
        return member

    async def change_role(
        self, member: OrganizationMember, role: MemberRole, *, actor: Actor
    ) -> None:
        _require_manager(actor)
        if MemberRole.OWNER in (member.role, role) and not actor.can_manage_owners:
            raise PermissionDenied("Only an owner can grant or change the owner role")
        if member.role is MemberRole.OWNER and role is not MemberRole.OWNER:
            await self._keep_an_owner(member.organization_id)
        member.role = role

    async def remove_member(self, member: OrganizationMember, *, actor: Actor) -> None:
        _require_manager(actor)
        if member.role is MemberRole.OWNER:
            if not actor.can_manage_owners:
                raise PermissionDenied("Only an owner can remove an owner")
            await self._keep_an_owner(member.organization_id)
        # Sessions working in this organization lose it at once (deps re-check membership anyway).
        await self.db.execute(
            update(UserSession)
            .where(
                UserSession.user_id == member.user_id,
                UserSession.organization_id == member.organization_id,
            )
            .values(organization_id=None)
        )
        await self.db.delete(member)
        await self.db.flush()

    async def _keep_an_owner(self, organization_id: uuid.UUID) -> None:
        """Refuse a change that would leave the organization without an owner."""
        # Lock the organization row first, so concurrent changes are counted one after another.
        await self.db.execute(
            select(Organization.id).where(Organization.id == organization_id).with_for_update()
        )
        owners = await self.db.scalar(
            select(func.count()).where(
                OrganizationMember.organization_id == organization_id,
                OrganizationMember.role == MemberRole.OWNER,
            )
        )
        if (owners or 0) <= 1:
            raise RuleViolation("An organization needs at least one owner")


def _require_manager(actor: Actor) -> None:
    if not actor.can_manage_members:
        raise PermissionDenied("Admin role required")
