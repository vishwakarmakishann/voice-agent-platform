from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from voice_platform.api.deps import CurrentUser, PlatformAdmin, SessionDep
from voice_platform.api.schemas import (
    MemberAdd,
    MemberOut,
    MemberUpdate,
    OrganizationCreate,
    OrganizationOut,
    OrganizationSummary,
    OrganizationUpdate,
)
from voice_platform.auth.passwords import hash_password
from voice_platform.db.models import Organization, OrganizationMember, User
from voice_platform.organizations.repository import (
    Actor,
    Conflict,
    OrganizationError,
    OrganizationRepository,
    PermissionDenied,
)

router = APIRouter(prefix="/api/organizations", tags=["organizations"])

_ERROR_STATUS: dict[type[OrganizationError], int] = {
    PermissionDenied: status.HTTP_403_FORBIDDEN,
    Conflict: status.HTTP_409_CONFLICT,
}


@contextmanager
def _rules() -> Iterator[None]:
    """Turn a refused organization change into an HTTP error with the rule's message."""
    try:
        yield
    except OrganizationError as exc:
        code = _ERROR_STATUS.get(type(exc), status.HTTP_400_BAD_REQUEST)
        raise HTTPException(code, str(exc)) from exc


def _member_out(member: OrganizationMember) -> MemberOut:
    return MemberOut(
        user_id=member.user_id,
        email=member.user.email,
        display_name=member.user.display_name,
        role=member.role,
        is_active=member.user.is_active,
        last_login_at=member.user.last_login_at,
        joined_at=member.created_at,
    )


async def _visible(
    repo: OrganizationRepository, organization_id: uuid.UUID, user: User
) -> tuple[Organization, Actor]:
    """The organization and the user's standing in it; 404 unless a member or platform admin."""
    organization = await repo.get(organization_id)
    member = await repo.membership(organization_id, user.id) if organization else None
    if organization is None or (member is None and not user.is_platform_admin):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    return organization, Actor(
        role=member.role if member else None, is_platform_admin=user.is_platform_admin
    )


# -- organizations (platform admins) ---------------------------------------------


@router.get("", response_model=list[OrganizationSummary])
async def list_organizations(_: PlatformAdmin, session: SessionDep) -> list[OrganizationSummary]:
    rows = await OrganizationRepository(session).list_with_member_counts()
    return [
        OrganizationSummary(**OrganizationOut.model_validate(org).model_dump(), member_count=count)
        for org, count in rows
    ]


@router.post("", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
async def create_organization(
    body: OrganizationCreate, admin: PlatformAdmin, session: SessionDep
) -> Organization:
    """Create an empty organization; add its first owner through the members endpoint."""
    with _rules():
        return await OrganizationRepository(session).create(body.name, body.slug, admin.id)


@router.get("/{organization_id}", response_model=OrganizationOut)
async def get_organization(
    organization_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> Organization:
    organization, _ = await _visible(OrganizationRepository(session), organization_id, user)
    return organization


@router.patch("/{organization_id}", response_model=OrganizationOut)
async def rename_organization(
    organization_id: uuid.UUID, body: OrganizationUpdate, user: CurrentUser, session: SessionDep
) -> Organization:
    organization, actor = await _visible(OrganizationRepository(session), organization_id, user)
    if not actor.can_manage_owners:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an owner can rename the organization")
    organization.name = body.name
    return organization


# -- members -----------------------------------------------------------------------


@router.get("/{organization_id}/members", response_model=list[MemberOut])
async def list_members(
    organization_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> list[MemberOut]:
    repo = OrganizationRepository(session)
    _, actor = await _visible(repo, organization_id, user)
    if not actor.can_manage_members:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required")
    return [_member_out(m) for m in await repo.members(organization_id)]


@router.post(
    "/{organization_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED
)
async def add_member(
    organization_id: uuid.UUID, body: MemberAdd, user: CurrentUser, session: SessionDep
) -> MemberOut:
    """Add an existing account by email, or create the account (then `password` is required)."""
    repo = OrganizationRepository(session)
    _, actor = await _visible(repo, organization_id, user)
    email = body.email.lower()
    account = await session.scalar(select(User).where(func.lower(User.email) == email))
    with _rules():
        if account is None:
            if not actor.can_manage_members:  # checked before creating anything
                raise PermissionDenied("Admin role required")
            if body.password is None:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "A password is required to create a new account",
                )
            account = User(
                email=email,
                display_name=body.display_name,
                password_hash=hash_password(body.password),
                is_active=True,
            )
            session.add(account)
            await session.flush()
        member = await repo.add_member(organization_id, account, body.role, actor=actor)
    return _member_out(member)


async def _member(
    repo: OrganizationRepository, organization_id: uuid.UUID, user_id: uuid.UUID
) -> OrganizationMember:
    member = await repo.membership(organization_id, user_id)
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    return member


@router.patch("/{organization_id}/members/{user_id}", response_model=MemberOut)
async def change_member_role(
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    body: MemberUpdate,
    user: CurrentUser,
    session: SessionDep,
) -> MemberOut:
    repo = OrganizationRepository(session)
    _, actor = await _visible(repo, organization_id, user)
    member = await _member(repo, organization_id, user_id)
    with _rules():
        await repo.change_role(member, body.role, actor=actor)
    return _member_out(member)


@router.delete("/{organization_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    organization_id: uuid.UUID, user_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> None:
    repo = OrganizationRepository(session)
    _, actor = await _visible(repo, organization_id, user)
    member = await _member(repo, organization_id, user_id)
    with _rules():
        await repo.remove_member(member, actor=actor)
