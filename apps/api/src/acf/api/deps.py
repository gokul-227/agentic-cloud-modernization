"""Request dependencies: one DB transaction per request, authentication, tenant binding and
permission checks.

Organization-scoped endpoints take the tenant from the `X-Organization-Id` header (API keys are
bound to exactly one organization and may omit it). The tenant is set on the transaction before
any tenant table is touched, so row-level security applies to every query.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from acf.auth import Identity, authenticate_bearer
from acf.config import Settings, get_settings
from acf.db import sessionmaker
from acf.domains.audit.service import Actor
from acf.domains.tenancy.models import Membership, Organization, Role, RoleAssignment
from acf.errors import Forbidden, NotFound, ProblemError, Unauthorized
from acf.logging import org_id_var
from acf.rbac import role_permissions


async def get_session() -> AsyncIterator[AsyncSession]:
    async with sessionmaker()() as session, session.begin():
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


async def _bind(session: AsyncSession, *, org: uuid.UUID | None, user: uuid.UUID | None, principal: str) -> None:
    await session.execute(
        text(
            "SELECT set_config('app.org_id', :o, true), set_config('app.user_id', :u, true), "
            "set_config('app.principal', :p, true)"
        ),
        {"o": str(org) if org else "", "u": str(user) if user else "", "p": principal},
    )


async def get_identity(request: Request, session: SessionDep, settings: SettingsDep) -> Identity:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise Unauthorized()
    identity = await authenticate_bearer(settings, session, token.strip())
    await _bind(session, org=identity.api_key_org_id, user=identity.user_id, principal=identity.principal)
    return identity


IdentityDep = Annotated[Identity, Depends(get_identity)]


@dataclass
class OrgContext:
    session: AsyncSession
    identity: Identity
    org_id: uuid.UUID
    role_key: str
    permissions: frozenset[str]
    ip: str | None
    _custom_roles: dict[str, frozenset[str]] = field(default_factory=dict)

    @property
    def actor(self) -> Actor:
        if self.identity.kind == "user":
            return Actor("user", str(self.identity.user_id))
        return Actor("api_key", str(self.identity.api_key_id))

    def require(self, permission: str) -> None:
        if permission not in self.permissions:
            raise Forbidden(permission)

    async def require_scoped(
        self, permission: str, *, workspace_id: uuid.UUID | None = None, project_id: uuid.UUID | None = None
    ) -> None:
        """Org role ∪ roles assigned on the workspace (and project) that contain the resource."""
        if permission in self.permissions:
            return
        if self.identity.kind != "user" or (workspace_id is None and project_id is None):
            raise Forbidden(permission)
        scopes = [s for s in (workspace_id, project_id) if s is not None]
        rows = (
            await self.session.execute(
                select(RoleAssignment.role_key).where(
                    RoleAssignment.user_id == self.identity.user_id, RoleAssignment.scope_id.in_(scopes)
                )
            )
        ).scalars()
        for role_key in rows:
            if permission in role_permissions(role_key, self._custom_roles):
                return
        raise Forbidden(permission)


async def _custom_roles(session: AsyncSession) -> dict[str, frozenset[str]]:
    rows = (await session.execute(select(Role.key, Role.permissions))).all()
    return {k: frozenset(p) for k, p in rows}


async def member_context(
    session: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, ip: str | None = None
) -> OrgContext | None:
    """The context a member of `org_id` acts with (membership role + custom roles; scoped roles are
    resolved by `require_scoped`). None when the user is not a member or the organization is gone.
    The tenant must already be bound on the session."""
    membership = (
        await session.execute(
            select(Membership).where(Membership.organization_id == org_id, Membership.user_id == user_id)
        )
    ).scalar_one_or_none()
    if membership is None:
        return None
    org = (await session.execute(select(Organization).where(Organization.id == org_id))).scalar_one_or_none()
    if org is None or org.deleted_at is not None:
        return None
    custom = await _custom_roles(session)
    return OrgContext(
        session=session,
        identity=Identity(kind="user", user_id=user_id),
        org_id=org_id,
        role_key=membership.role_key,
        permissions=role_permissions(membership.role_key, custom),
        ip=ip,
        _custom_roles=custom,
    )


async def get_org_context(
    request: Request,
    session: SessionDep,
    identity: IdentityDep,
    x_organization_id: Annotated[uuid.UUID | None, Header()] = None,
) -> OrgContext:
    if identity.kind == "api_key":
        assert identity.api_key_org_id is not None
        if x_organization_id and x_organization_id != identity.api_key_org_id:
            raise Forbidden("organization:access")
        org_id = identity.api_key_org_id
        role_key = identity.api_key_role or "read_only"
    else:
        if x_organization_id is None:
            raise ProblemError(400, "organization_required", "X-Organization-Id header is required")
        org_id = x_organization_id
        await _bind(session, org=org_id, user=identity.user_id, principal=identity.principal)
        assert identity.user_id is not None
        ctx = await member_context(
            session, org_id=org_id, user_id=identity.user_id, ip=request.client.host if request.client else None
        )
        if ctx is None:
            raise NotFound("Organization")  # do not reveal that the organization exists
        ctx.identity = identity
        org_id_var.set(str(org_id))
        return ctx
    org = (await session.execute(select(Organization).where(Organization.id == org_id))).scalar_one_or_none()
    if org is None or org.deleted_at is not None:
        raise NotFound("Organization")
    custom = await _custom_roles(session)
    org_id_var.set(str(org_id))
    return OrgContext(
        session=session,
        identity=identity,
        org_id=org_id,
        role_key=role_key,
        permissions=role_permissions(role_key, custom),
        ip=request.client.host if request.client else None,
        _custom_roles=custom,
    )


OrgDep = Annotated[OrgContext, Depends(get_org_context)]
