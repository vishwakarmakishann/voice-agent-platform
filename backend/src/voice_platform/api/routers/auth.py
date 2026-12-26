from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from voice_platform.api.deps import (
    CurrentSession,
    SessionDep,
    SettingsDep,
    client_ip,
)
from voice_platform.api.schemas import (
    ActiveOrganizationRequest,
    LoginRequest,
    MembershipOut,
    MeOut,
    PasswordChange,
    UserOut,
)
from voice_platform.auth.passwords import hash_password, needs_rehash, verify_password
from voice_platform.auth.sessions import (
    create_session,
    revoke_session,
    revoke_user_sessions,
)
from voice_platform.db.models import OrganizationMember, User
from voice_platform.organizations.repository import OrganizationRepository

router = APIRouter(prefix="/api/auth", tags=["auth"])


async def _me(session: AsyncSession, user: User, active: OrganizationMember | None) -> MeOut:
    memberships = await OrganizationRepository(session).memberships_of(user.id)
    return MeOut(
        **UserOut.model_validate(user).model_dump(),
        organizations=[MembershipOut.model_validate(m) for m in memberships],
        active_organization_id=active.organization_id if active else None,
    )


def _opening_membership(
    user: User, memberships: list[OrganizationMember]
) -> OrganizationMember | None:
    """The organization a new login opens in: the last one used, else the first by name."""
    for member in memberships:
        if member.organization_id == user.last_organization_id:
            return member
    return memberships[0] if memberships else None


@router.post("/login", response_model=MeOut)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
) -> MeOut:
    email = body.email.lower()
    request.app.state.login_limiter.check(f"{client_ip(request, settings)}:{email}")
    user = await session.scalar(select(User).where(func.lower(User.email) == email))
    valid = verify_password(user.password_hash if user else None, body.password)
    if user is None or not valid or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    memberships = await OrganizationRepository(session).memberships_of(user.id)
    active = _opening_membership(user, memberships)
    ttl = timedelta(hours=settings.session_ttl_hours)
    token = await create_session(
        session,
        user,
        ttl,
        request.headers.get("user-agent"),
        active.organization_id if active else None,
    )
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=int(ttl.total_seconds()),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return await _me(session, user, active)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request, response: Response, session: SessionDep, settings: SettingsDep
) -> None:
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        await revoke_session(session, token)
    response.delete_cookie(settings.session_cookie_name, path="/")


@router.get("/me", response_model=MeOut)
async def me(user_session: CurrentSession, session: SessionDep) -> MeOut:
    active = (
        await OrganizationRepository(session).membership(
            user_session.organization_id, user_session.user_id
        )
        if user_session.organization_id
        else None
    )
    return await _me(session, user_session.user, active)


@router.post("/active-organization", response_model=MeOut)
async def set_active_organization(
    body: ActiveOrganizationRequest,
    user_session: CurrentSession,
    session: SessionDep,
) -> MeOut:
    """Switch the organization this session works in; the next login opens in it too."""
    user = user_session.user
    member = await OrganizationRepository(session).membership(body.organization_id, user.id)
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    user_session.organization_id = member.organization_id
    user.last_organization_id = member.organization_id
    return await _me(session, user, member)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChange,
    request: Request,
    user_session: CurrentSession,
    session: SessionDep,
    settings: SettingsDep,
) -> None:
    """Change your own password. Signs out every other session of the account."""
    user = user_session.user
    request.app.state.login_limiter.check(f"{client_ip(request, settings)}:{user.email}")
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    await revoke_user_sessions(session, user.id, keep_token_hash=user_session.token_hash)
