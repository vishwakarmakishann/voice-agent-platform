"""FastAPI dependencies: settings, database session, current user, organization, role checks."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from voice_platform.auth.sessions import resolve_session
from voice_platform.config import ApiSettings
from voice_platform.db.engine import Database
from voice_platform.db.models import Organization, User, UserSession
from voice_platform.enums import MemberRole
from voice_platform.organizations.repository import OrganizationRepository
from voice_platform.providers.catalog import ModelCatalog
from voice_platform.storage import Storage

# The dashboard reacts to this exact detail by asking the user to pick an organization.
NO_ACTIVE_ORGANIZATION = "No active organization"


def get_settings(request: Request) -> ApiSettings:
    settings: ApiSettings = request.app.state.settings
    return settings


def get_database(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


def get_model_catalog(request: Request) -> ModelCatalog:
    catalog: ModelCatalog = request.app.state.model_catalog
    return catalog


def get_storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


async def get_session(
    db: Annotated[Database, Depends(get_database)],
) -> AsyncIterator[AsyncSession]:
    async with db.session() as session:
        yield session


async def get_user_session(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[ApiSettings, Depends(get_settings)],
) -> UserSession:
    token = request.cookies.get(settings.session_cookie_name)
    user_session = await resolve_session(session, token) if token else None
    if user_session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    return user_session


async def get_current_user(
    user_session: Annotated[UserSession, Depends(get_user_session)],
) -> User:
    return user_session.user


@dataclass(frozen=True)
class OrgContext:
    """The signed-in user, working in their session's active organization."""

    user: User
    organization: Organization
    role: MemberRole

    @property
    def can_manage(self) -> bool:
        return self.role in (MemberRole.OWNER, MemberRole.ADMIN)


async def get_org_context(
    user_session: Annotated[UserSession, Depends(get_user_session)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> OrgContext:
    if user_session.organization_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, NO_ACTIVE_ORGANIZATION)
    member = await OrganizationRepository(session).membership(
        user_session.organization_id, user_session.user_id
    )
    if member is None:  # removed since the session chose this organization
        raise HTTPException(status.HTTP_403_FORBIDDEN, NO_ACTIVE_ORGANIZATION)
    return OrgContext(user=user_session.user, organization=member.organization, role=member.role)


async def require_org_manager(ctx: Annotated[OrgContext, Depends(get_org_context)]) -> OrgContext:
    if not ctx.can_manage:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required")
    return ctx


async def require_platform_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    if not user.is_platform_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Platform admin required")
    return user


def client_ip(request: Request, settings: ApiSettings) -> str:
    if settings.trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


SettingsDep = Annotated[ApiSettings, Depends(get_settings)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
StorageDep = Annotated[Storage, Depends(get_storage)]
CatalogDep = Annotated[ModelCatalog, Depends(get_model_catalog)]
CurrentSession = Annotated[UserSession, Depends(get_user_session)]
CurrentUser = Annotated[User, Depends(get_current_user)]
OrgCtx = Annotated[OrgContext, Depends(get_org_context)]
OrgManager = Annotated[OrgContext, Depends(require_org_manager)]
PlatformAdmin = Annotated[User, Depends(require_platform_admin)]
