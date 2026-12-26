"""Server-side login sessions. The browser holds a random token; the database holds its hash."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from voice_platform.db.base import utcnow
from voice_platform.db.models import User, UserSession

_TOUCH_INTERVAL = timedelta(minutes=5)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_session(
    db: AsyncSession,
    user: User,
    ttl: timedelta,
    user_agent: str | None,
    organization_id: uuid.UUID | None,
) -> str:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    db.add(
        UserSession(
            token_hash=_hash(token),
            user_id=user.id,
            created_at=now,
            last_seen_at=now,
            expires_at=now + ttl,
            user_agent=(user_agent or "")[:500] or None,
            organization_id=organization_id,
        )
    )
    user.last_login_at = now
    return token


async def resolve_session(db: AsyncSession, token: str) -> UserSession | None:
    """Return the session (with its user) for a valid, unexpired token of an active user."""
    row = await db.scalar(select(UserSession).where(UserSession.token_hash == _hash(token)))
    now = utcnow()
    if row is None or row.expires_at <= now or not row.user.is_active:
        return None
    if now - row.last_seen_at > _TOUCH_INTERVAL:
        row.last_seen_at = now
    return row


async def revoke_session(db: AsyncSession, token: str) -> None:
    await db.execute(delete(UserSession).where(UserSession.token_hash == _hash(token)))


async def revoke_user_sessions(
    db: AsyncSession, user_id: uuid.UUID, *, keep_token_hash: str | None = None
) -> None:
    """Sign the user out everywhere, except (optionally) the session making the change."""
    statement = delete(UserSession).where(UserSession.user_id == user_id)
    if keep_token_hash is not None:
        statement = statement.where(UserSession.token_hash != keep_token_hash)
    await db.execute(statement)


async def purge_expired_sessions(db: AsyncSession) -> int:
    """Delete expired sessions and return how many were removed."""
    removed = await db.scalars(
        delete(UserSession)
        .where(UserSession.expires_at <= utcnow())
        .returning(UserSession.token_hash)
    )
    return len(removed.all())
