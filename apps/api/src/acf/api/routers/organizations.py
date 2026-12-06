from __future__ import annotations

import hmac
import logging
import re
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from acf.api.common import idempotent
from acf.api.deps import IdentityDep, OrgDep, SessionDep, SettingsDep, _bind
from acf.auth import issue_dev_token
from acf.domains.audit.service import Actor, record
from acf.domains.identity.models import User
from acf.domains.tenancy.models import Membership, Organization
from acf.errors import Conflict, Forbidden, ProblemError
from acf.rbac import BUILTIN_ROLES, P

router = APIRouter(prefix="/api/v1", tags=["organizations"])

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$")]


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:63].strip("-")
    return s if len(s) >= 3 else f"{s or 'org'}-{uuid.uuid4().hex[:6]}"


class DevTokenIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret


@router.post("/auth/dev-token", response_model=TokenOut, tags=["auth"])
async def dev_token(body: DevTokenIn, settings: SettingsDep) -> TokenOut:
    """Development-only sign-in. Disabled unless ACF_AUTH_MODE=dev (refused in production)."""
    if settings.auth_mode != "dev" or settings.environment not in ("development", "test"):
        raise ProblemError(404, "not_found", "Not found")
    return TokenOut(
        access_token=issue_dev_token(
            settings, subject=f"dev|{body.email.lower()}", email=str(body.email), name=body.name
        )
    )


class DemoTokenIn(DevTokenIn):
    passcode: str = Field(min_length=1, max_length=500)


class AuthConfigOut(BaseModel):
    mode: str


_log = logging.getLogger("acf.auth")


@router.get("/auth/config", response_model=AuthConfigOut, tags=["auth"])
async def auth_config(settings: SettingsDep) -> AuthConfigOut:
    """Public: which sign-in flow the web app should show."""
    return AuthConfigOut(mode=settings.auth_mode)


@router.post("/auth/demo-token", response_model=TokenOut, tags=["auth"])
async def demo_token(body: DemoTokenIn, settings: SettingsDep) -> TokenOut:
    """Passcode sign-in for public demo deployments. 404 unless ACF_AUTH_MODE=demo."""
    if settings.auth_mode != "demo" or settings.demo_passcode is None:
        raise ProblemError(404, "not_found", "Not found")
    expected = settings.demo_passcode.get_secret_value().encode()
    if not hmac.compare_digest(body.passcode.encode(), expected):
        _log.warning("demo sign-in rejected: wrong passcode")
        raise ProblemError(401, "unauthorized", "Invalid passcode")
    email = str(body.email).lower()
    return TokenOut(access_token=issue_dev_token(settings, subject=f"demo|{email}", email=email, name=body.name))


class OrgOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    slug: str
    created_at: datetime


class MembershipOut(BaseModel):
    organization: OrgOut
    role_key: str
    role_name: str


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    memberships: list[MembershipOut]


@router.get("/me", response_model=MeOut, tags=["auth"])
async def me(session: SessionDep, identity: IdentityDep) -> MeOut:
    if identity.kind != "user":
        raise Forbidden("user_session")
    user = (await session.execute(select(User).where(User.id == identity.user_id))).scalar_one()
    rows = (
        await session.execute(
            select(Membership, Organization)
            .join(Organization, Organization.id == Membership.organization_id)
            .where(Membership.user_id == identity.user_id, Organization.deleted_at.is_(None))
            .order_by(Organization.name)
        )
    ).all()
    return MeOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        memberships=[
            MembershipOut(
                organization=OrgOut.model_validate(o),
                role_key=m.role_key,
                role_name=BUILTIN_ROLES[m.role_key].name if m.role_key in BUILTIN_ROLES else m.role_key,
            )
            for m, o in rows
        ],
    )


class OrgCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    slug: Slug | None = None


@router.post("/organizations", status_code=201, response_model=OrgOut)
async def create_organization(body: OrgCreate, request: Request, session: SessionDep, identity: IdentityDep):
    if identity.kind != "user":
        raise Forbidden("user_session")

    async def handler() -> tuple[int, OrgOut]:
        org_id = uuid.uuid4()
        await _bind(session, org=org_id, user=identity.user_id, principal=identity.principal)
        org = Organization(id=org_id, name=body.name, slug=body.slug or slugify(body.name), settings={})
        session.add(org)
        try:
            await session.flush()
        except IntegrityError as exc:
            raise Conflict("An organization with this slug already exists") from exc
        session.add(Membership(organization_id=org_id, user_id=identity.user_id, role_key="org_owner"))
        await record(
            session,
            org_id=org_id,
            actor=Actor("user", str(identity.user_id)),
            action="organization.created",
            resource_type="organization",
            resource_id=org_id,
            details={"name": org.name, "slug": org.slug},
        )
        await session.flush()
        await session.refresh(org)
        return 201, OrgOut.model_validate(org)

    return await idempotent(request, session, principal=identity.principal, org_id=None, body=body, handler=handler)


@router.get("/organizations/current", response_model=OrgOut)
async def get_current(ctx: OrgDep) -> OrgOut:
    ctx.require(P.ORG_READ)
    org = (await ctx.session.execute(select(Organization).where(Organization.id == ctx.org_id))).scalar_one()
    return OrgOut.model_validate(org)


class OrgUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)


@router.patch("/organizations/current", response_model=OrgOut)
async def update_current(body: OrgUpdate, ctx: OrgDep) -> OrgOut:
    ctx.require(P.ORG_UPDATE)
    org = (await ctx.session.execute(select(Organization).where(Organization.id == ctx.org_id))).scalar_one()
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(org, k, v)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="organization.updated",
        resource_type="organization",
        resource_id=ctx.org_id,
        details=changes,
        ip_address=ctx.ip,
    )
    await ctx.session.flush()
    await ctx.session.refresh(org)
    return OrgOut.model_validate(org)


@router.delete("/organizations/current", status_code=204)
async def delete_current(ctx: OrgDep) -> None:
    """Soft delete. Data is purged by the retention workflow (Phase 13)."""
    ctx.require(P.ORG_DELETE)
    org = (await ctx.session.execute(select(Organization).where(Organization.id == ctx.org_id))).scalar_one()
    org.deleted_at = datetime.now().astimezone()
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="organization.deleted",
        resource_type="organization",
        resource_id=ctx.org_id,
        ip_address=ctx.ip,
    )
