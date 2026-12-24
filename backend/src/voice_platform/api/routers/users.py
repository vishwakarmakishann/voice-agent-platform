from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from voice_platform.api.deps import AdminUser, SessionDep
from voice_platform.api.schemas import UserCreate, UserOut, UserUpdate
from voice_platform.auth.passwords import hash_password
from voice_platform.auth.sessions import revoke_user_sessions
from voice_platform.db.models import User
from voice_platform.enums import UserRole

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=list[UserOut])
async def list_users(_: AdminUser, session: SessionDep) -> list[User]:
    return list((await session.scalars(select(User).order_by(User.created_at))).all())


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, _: AdminUser, session: SessionDep) -> User:
    user = User(
        email=body.email.lower(),
        display_name=body.display_name,
        password_hash=hash_password(body.password),
        role=body.role,
        is_active=True,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A user with this email already exists"
        ) from exc
    return user


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID, body: UserUpdate, admin: AdminUser, session: SessionDep
) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    demoting = body.role is not None and body.role is not UserRole.ADMIN
    deactivating = body.is_active is False
    if user.role is UserRole.ADMIN and (demoting or deactivating):
        if user.id == admin.id:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "You cannot demote or deactivate yourself"
            )
        admins = await session.scalar(
            select(func.count()).where(User.role == UserRole.ADMIN, User.is_active.is_(True))
        )
        if (admins or 0) <= 1:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "At least one active admin is required"
            )
    if body.display_name is not None:
        user.display_name = body.display_name
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password is not None:
        user.password_hash = hash_password(body.password)
    if deactivating or body.password is not None:
        await revoke_user_sessions(session, user.id)
    return user
