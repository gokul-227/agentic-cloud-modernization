"""Workspaces, projects, environments, scoped role assignments and the audit log."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from acf.api.common import Page, idempotent, paginate
from acf.api.deps import OrgDep
from acf.api.routers.access import _check_grant
from acf.domains.audit.models import AuditEvent
from acf.domains.audit.service import record, verify_chain
from acf.domains.tenancy.models import Membership, RoleAssignment
from acf.domains.workspace.models import Environment, Project, Workspace
from acf.errors import Conflict, NotFound
from acf.rbac import P

router = APIRouter(prefix="/api/v1")
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$")]
DEFAULT_ENVIRONMENTS = [
    ("dev", "Development", "non_production"),
    ("staging", "Staging", "non_production"),
    ("production", "Production", "production"),
]


# ------------------------------------------------------------------ workspaces
class WorkspaceIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    slug: Slug
    description: str | None = Field(default=None, max_length=2000)


class WorkspacePatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    archived: bool | None = None


class WorkspaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    created_at: datetime
    archived_at: datetime | None


async def _workspace(ctx: OrgDep, workspace_id: uuid.UUID) -> Workspace:
    ws = (await ctx.session.execute(select(Workspace).where(Workspace.id == workspace_id))).scalar_one_or_none()
    if ws is None:
        raise NotFound("Workspace")
    return ws


@router.post("/workspaces", status_code=201, response_model=WorkspaceOut, tags=["workspaces"])
async def create_workspace(body: WorkspaceIn, request: Request, ctx: OrgDep):
    ctx.require(P.WORKSPACE_CREATE)

    async def handler() -> tuple[int, WorkspaceOut]:
        ws = Workspace(
            organization_id=ctx.org_id, name=body.name, slug=body.slug, description=body.description, settings={}
        )
        ctx.session.add(ws)
        try:
            await ctx.session.flush()
        except IntegrityError as exc:
            raise Conflict("A workspace with this slug already exists") from exc
        await ctx.session.refresh(ws)
        await record(
            ctx.session,
            org_id=ctx.org_id,
            actor=ctx.actor,
            action="workspace.created",
            resource_type="workspace",
            resource_id=ws.id,
            details={"slug": ws.slug},
            ip_address=ctx.ip,
        )
        return 201, WorkspaceOut.model_validate(ws)

    return await idempotent(
        request, ctx.session, principal=ctx.identity.principal, org_id=ctx.org_id, body=body, handler=handler
    )


@router.get("/workspaces", response_model=Page[WorkspaceOut], tags=["workspaces"])
async def list_workspaces(
    ctx: OrgDep,
    cursor: str | None = None,
    limit: int = Query(50, le=200),
    include_archived: bool = False,
    q: str | None = None,
):
    ctx.require(P.WORKSPACE_READ)
    stmt = select(Workspace)
    if not include_archived:
        stmt = stmt.where(Workspace.archived_at.is_(None))
    if q:
        stmt = stmt.where(Workspace.name.ilike(f"%{q}%"))
    items, nxt = await paginate(ctx.session, stmt, Workspace, cursor=cursor, limit=limit)
    return Page[WorkspaceOut](items=[WorkspaceOut.model_validate(w) for w in items], next_cursor=nxt)


@router.get("/workspaces/{workspace_id}", response_model=WorkspaceOut, tags=["workspaces"])
async def get_workspace(workspace_id: uuid.UUID, ctx: OrgDep) -> WorkspaceOut:
    ctx.require(P.WORKSPACE_READ)
    return WorkspaceOut.model_validate(await _workspace(ctx, workspace_id))


@router.patch("/workspaces/{workspace_id}", response_model=WorkspaceOut, tags=["workspaces"])
async def update_workspace(workspace_id: uuid.UUID, body: WorkspacePatch, ctx: OrgDep) -> WorkspaceOut:
    await ctx.require_scoped(P.WORKSPACE_UPDATE, workspace_id=workspace_id)
    ws = await _workspace(ctx, workspace_id)
    changes = body.model_dump(exclude_unset=True)
    if "archived" in changes:
        ws.archived_at = datetime.now(UTC) if changes.pop("archived") else None
    for k, v in changes.items():
        setattr(ws, k, v)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="workspace.updated",
        resource_type="workspace",
        resource_id=ws.id,
        details=body.model_dump(exclude_unset=True),
        ip_address=ctx.ip,
    )
    await ctx.session.flush()
    await ctx.session.refresh(ws)
    return WorkspaceOut.model_validate(ws)


@router.delete("/workspaces/{workspace_id}", status_code=204, tags=["workspaces"])
async def delete_workspace(workspace_id: uuid.UUID, ctx: OrgDep) -> None:
    ctx.require(P.WORKSPACE_DELETE)
    ws = await _workspace(ctx, workspace_id)
    await ctx.session.delete(ws)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="workspace.deleted",
        resource_type="workspace",
        resource_id=workspace_id,
        details={"slug": ws.slug},
        ip_address=ctx.ip,
    )


# ------------------------------------------------------------------ scoped role assignments
class AssignmentIn(BaseModel):
    user_id: uuid.UUID
    role_key: str


class AssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    user_id: uuid.UUID
    scope_type: str
    scope_id: uuid.UUID
    role_key: str


async def _assign(
    ctx: OrgDep, scope_type: Literal["workspace", "project"], scope_id: uuid.UUID, body: AssignmentIn
) -> AssignmentOut:
    _check_grant(ctx, body.role_key)
    member = (
        await ctx.session.execute(
            select(Membership).where(Membership.organization_id == ctx.org_id, Membership.user_id == body.user_id)
        )
    ).scalar_one_or_none()
    if member is None:
        raise NotFound("Member")
    ra = RoleAssignment(
        organization_id=ctx.org_id,
        user_id=body.user_id,
        scope_type=scope_type,
        scope_id=scope_id,
        role_key=body.role_key,
    )
    ctx.session.add(ra)
    try:
        await ctx.session.flush()
    except IntegrityError as exc:
        raise Conflict("The member already has a role on this scope") from exc
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="role_assignment.created",
        resource_type=scope_type,
        resource_id=scope_id,
        details={"user_id": str(body.user_id), "role": body.role_key},
        ip_address=ctx.ip,
    )
    return AssignmentOut.model_validate(ra)


@router.post(
    "/workspaces/{workspace_id}/role-assignments", status_code=201, response_model=AssignmentOut, tags=["access"]
)
async def assign_workspace_role(workspace_id: uuid.UUID, body: AssignmentIn, ctx: OrgDep) -> AssignmentOut:
    ctx.require(P.MEMBERS_MANAGE)
    await _workspace(ctx, workspace_id)
    return await _assign(ctx, "workspace", workspace_id, body)


@router.get("/role-assignments", response_model=list[AssignmentOut], tags=["access"])
async def list_assignments(ctx: OrgDep, scope_id: uuid.UUID | None = None) -> list[AssignmentOut]:
    ctx.require(P.MEMBERS_READ)
    stmt = select(RoleAssignment)
    if scope_id:
        stmt = stmt.where(RoleAssignment.scope_id == scope_id)
    return [AssignmentOut.model_validate(r) for r in (await ctx.session.execute(stmt)).scalars()]


@router.delete("/role-assignments/{assignment_id}", status_code=204, tags=["access"])
async def delete_assignment(assignment_id: uuid.UUID, ctx: OrgDep) -> None:
    ctx.require(P.MEMBERS_MANAGE)
    ra = (
        await ctx.session.execute(select(RoleAssignment).where(RoleAssignment.id == assignment_id))
    ).scalar_one_or_none()
    if ra is None:
        raise NotFound("Role assignment")
    _check_grant(ctx, ra.role_key)
    await ctx.session.delete(ra)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="role_assignment.deleted",
        resource_type=ra.scope_type,
        resource_id=ra.scope_id,
        details={"user_id": str(ra.user_id)},
        ip_address=ctx.ip,
    )


# ------------------------------------------------------------------ projects
PUBLIC_PROJECT_SETTINGS = ("github", "slack", "cloud")


class ProjectIn(BaseModel):
    workspace_id: uuid.UUID
    name: str = Field(min_length=2, max_length=200)
    slug: Slug
    description: str | None = Field(default=None, max_length=2000)
    create_default_environments: bool = True


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    archived: bool | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    slug: str
    description: str | None
    created_at: datetime
    archived_at: datetime | None
    # Only integration link keys are exposed; anything else in settings stays server-side.
    settings: dict[str, object] = {}

    @field_validator("settings", mode="before")
    @classmethod
    def _public_settings(cls, v: object) -> dict[str, object]:
        return {k: x for k, x in (v or {}).items() if k in PUBLIC_PROJECT_SETTINGS} if isinstance(v, dict) else {}


async def _project(ctx: OrgDep, project_id: uuid.UUID) -> Project:
    p = (await ctx.session.execute(select(Project).where(Project.id == project_id))).scalar_one_or_none()
    if p is None:
        raise NotFound("Project")
    return p


@router.post("/projects", status_code=201, response_model=ProjectOut, tags=["projects"])
async def create_project(body: ProjectIn, request: Request, ctx: OrgDep):
    await ctx.require_scoped(P.PROJECT_CREATE, workspace_id=body.workspace_id)
    await _workspace(ctx, body.workspace_id)

    async def handler() -> tuple[int, ProjectOut]:
        p = Project(
            organization_id=ctx.org_id,
            workspace_id=body.workspace_id,
            name=body.name,
            slug=body.slug,
            description=body.description,
            settings={},
        )
        ctx.session.add(p)
        try:
            await ctx.session.flush()
        except IntegrityError as exc:
            raise Conflict("A project with this slug already exists in the workspace") from exc
        if body.create_default_environments:
            for key, name, tier in DEFAULT_ENVIRONMENTS:
                ctx.session.add(
                    Environment(organization_id=ctx.org_id, project_id=p.id, key=key, name=name, tier=tier, settings={})
                )
        await ctx.session.flush()
        await ctx.session.refresh(p)
        await record(
            ctx.session,
            org_id=ctx.org_id,
            actor=ctx.actor,
            action="project.created",
            resource_type="project",
            resource_id=p.id,
            details={"slug": p.slug, "workspace_id": str(p.workspace_id)},
            ip_address=ctx.ip,
        )
        return 201, ProjectOut.model_validate(p)

    return await idempotent(
        request, ctx.session, principal=ctx.identity.principal, org_id=ctx.org_id, body=body, handler=handler
    )


@router.get("/projects", response_model=Page[ProjectOut], tags=["projects"])
async def list_projects(
    ctx: OrgDep,
    workspace_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: int = Query(50, le=200),
    include_archived: bool = False,
    q: str | None = None,
):
    ctx.require(P.PROJECT_READ)
    stmt = select(Project)
    if workspace_id:
        stmt = stmt.where(Project.workspace_id == workspace_id)
    if not include_archived:
        stmt = stmt.where(Project.archived_at.is_(None))
    if q:
        stmt = stmt.where(Project.name.ilike(f"%{q}%"))
    items, nxt = await paginate(ctx.session, stmt, Project, cursor=cursor, limit=limit)
    return Page[ProjectOut](items=[ProjectOut.model_validate(p) for p in items], next_cursor=nxt)


@router.get("/projects/{project_id}", response_model=ProjectOut, tags=["projects"])
async def get_project(project_id: uuid.UUID, ctx: OrgDep) -> ProjectOut:
    ctx.require(P.PROJECT_READ)
    return ProjectOut.model_validate(await _project(ctx, project_id))


@router.patch("/projects/{project_id}", response_model=ProjectOut, tags=["projects"])
async def update_project(project_id: uuid.UUID, body: ProjectPatch, ctx: OrgDep) -> ProjectOut:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_UPDATE, workspace_id=p.workspace_id, project_id=p.id)
    changes = body.model_dump(exclude_unset=True)
    if "archived" in changes:
        p.archived_at = datetime.now(UTC) if changes.pop("archived") else None
    for k, v in changes.items():
        setattr(p, k, v)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="project.updated",
        resource_type="project",
        resource_id=p.id,
        details=body.model_dump(exclude_unset=True),
        ip_address=ctx.ip,
    )
    await ctx.session.flush()
    await ctx.session.refresh(p)
    return ProjectOut.model_validate(p)


@router.delete("/projects/{project_id}", status_code=204, tags=["projects"])
async def delete_project(project_id: uuid.UUID, ctx: OrgDep) -> None:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_DELETE, workspace_id=p.workspace_id, project_id=p.id)
    await ctx.session.delete(p)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="project.deleted",
        resource_type="project",
        resource_id=project_id,
        details={"slug": p.slug},
        ip_address=ctx.ip,
    )


@router.post("/projects/{project_id}/role-assignments", status_code=201, response_model=AssignmentOut, tags=["access"])
async def assign_project_role(project_id: uuid.UUID, body: AssignmentIn, ctx: OrgDep) -> AssignmentOut:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.MEMBERS_MANAGE, workspace_id=p.workspace_id, project_id=p.id)
    return await _assign(ctx, "project", project_id, body)


# ------------------------------------------------------------------ environments
class EnvironmentIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9-]{1,31}$")
    name: str = Field(min_length=2, max_length=100)
    tier: Literal["non_production", "production"]


class EnvironmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    key: str
    name: str
    tier: str
    created_at: datetime


@router.get("/projects/{project_id}/environments", response_model=list[EnvironmentOut], tags=["projects"])
async def list_environments(project_id: uuid.UUID, ctx: OrgDep) -> list[EnvironmentOut]:
    ctx.require(P.PROJECT_READ)
    await _project(ctx, project_id)
    rows = (
        await ctx.session.execute(
            select(Environment).where(Environment.project_id == project_id).order_by(Environment.created_at)
        )
    ).scalars()
    return [EnvironmentOut.model_validate(e) for e in rows]


@router.post("/projects/{project_id}/environments", status_code=201, response_model=EnvironmentOut, tags=["projects"])
async def create_environment(project_id: uuid.UUID, body: EnvironmentIn, ctx: OrgDep) -> EnvironmentOut:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.ENVIRONMENT_MANAGE, workspace_id=p.workspace_id, project_id=p.id)
    env = Environment(
        organization_id=ctx.org_id, project_id=project_id, key=body.key, name=body.name, tier=body.tier, settings={}
    )
    ctx.session.add(env)
    try:
        await ctx.session.flush()
    except IntegrityError as exc:
        raise Conflict("Environment key already exists in this project") from exc
    await ctx.session.refresh(env)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="environment.created",
        resource_type="environment",
        resource_id=env.id,
        details={"key": env.key, "tier": env.tier},
        ip_address=ctx.ip,
    )
    return EnvironmentOut.model_validate(env)


@router.delete("/environments/{environment_id}", status_code=204, tags=["projects"])
async def delete_environment(environment_id: uuid.UUID, ctx: OrgDep) -> None:
    env = (await ctx.session.execute(select(Environment).where(Environment.id == environment_id))).scalar_one_or_none()
    if env is None:
        raise NotFound("Environment")
    p = await _project(ctx, env.project_id)
    await ctx.require_scoped(P.ENVIRONMENT_MANAGE, workspace_id=p.workspace_id, project_id=p.id)
    await ctx.session.delete(env)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="environment.deleted",
        resource_type="environment",
        resource_id=environment_id,
        details={"key": env.key},
        ip_address=ctx.ip,
    )


# ------------------------------------------------------------------ audit
class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    occurred_at: datetime
    actor_type: str
    actor_id: str
    on_behalf_of: uuid.UUID | None
    action: str
    resource_type: str
    resource_id: str | None
    request_id: str | None
    details: dict[str, object]
    hash: str


class AuditPage(BaseModel):
    items: list[AuditOut]
    next_cursor: int | None


@router.get("/audit-events", response_model=AuditPage, tags=["audit"])
async def list_audit(
    ctx: OrgDep,
    cursor: int | None = None,
    limit: int = Query(50, ge=1, le=200),
    action: str | None = None,
    resource_type: str | None = None,
    actor_id: str | None = None,
):
    ctx.require(P.AUDIT_READ)
    stmt = select(AuditEvent)
    if cursor:
        stmt = stmt.where(AuditEvent.id < cursor)
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    if resource_type:
        stmt = stmt.where(AuditEvent.resource_type == resource_type)
    if actor_id:
        stmt = stmt.where(AuditEvent.actor_id == actor_id)
    rows = (await ctx.session.execute(stmt.order_by(AuditEvent.id.desc()).limit(limit + 1))).scalars().all()
    nxt = rows[limit - 1].id if len(rows) > limit else None
    return AuditPage(items=[AuditOut.model_validate(r) for r in rows[:limit]], next_cursor=nxt)


class ChainOut(BaseModel):
    valid: bool
    events_checked: int
    first_broken_event_id: int | None


@router.get("/audit-events/verify", response_model=ChainOut, tags=["audit"])
async def verify_audit(ctx: OrgDep) -> ChainOut:
    ctx.require(P.AUDIT_READ)
    valid, checked, broken = await verify_chain(ctx.session, ctx.org_id)
    return ChainOut(valid=valid, events_checked=checked, first_broken_event_id=broken)
