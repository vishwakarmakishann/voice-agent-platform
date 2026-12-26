"""User accounts across all organizations: platform admins only. Organization membership is
managed per organization (see organizations.py)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from voice_platform.api.deps import PlatformAdmin, SessionDep
from voice_platform.api.schemas import UserOut, UserUpdate
from voice_platform.auth.passwords import hash_password
from voice_platform.auth.sessions import revoke_user_sessions
from voice_platform.db.models import User

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=list[UserOut])
async def list_users(_: PlatformAdmin, session: SessionDep) -> list[User]:
    return list((await session.scalars(select(User).order_by(User.created_at))).all())


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID, body: UserUpdate, admin: PlatformAdmin, session: SessionDep
) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    deactivating = body.is_active is False
    revoking_admin = body.is_platform_admin is False
    if user.is_platform_admin and (deactivating or revoking_admin):
        if user.id == admin.id:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "You cannot deactivate yourself or revoke your access"
            )
        admins = await session.scalar(
            select(func.count()).where(User.is_platform_admin, User.is_active.is_(True))
        )
        if (admins or 0) <= 1:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "At least one active platform admin is required"
            )
    if body.display_name is not None:
        user.display_name = body.display_name
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.is_platform_admin is not None:
        user.is_platform_admin = body.is_platform_admin
    if body.password is not None:
        user.password_hash = hash_password(body.password)
    if deactivating or body.password is not None:
        await revoke_user_sessions(session, user.id)
    return user
