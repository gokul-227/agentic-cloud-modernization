"""GitHub App: install flow, repository listing, private-repo snapshots and webhooks."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import httpx
import jwt
from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from acf.api.deps import IdentityDep, OrgDep, SessionDep, SettingsDep, _bind
from acf.api.routers.reviews import SourceOut, _project, _store_archive
from acf.domains.audit.service import Actor, record
from acf.domains.integrations import github as gh
from acf.domains.integrations import pr_review
from acf.domains.integrations.models import Integration
from acf.domains.workspace.models import Project
from acf.errors import Forbidden, NotFound, ProblemError
from acf.rbac import P

log = logging.getLogger(__name__)
router = APIRouter(tags=["github"])


def _require_configured(settings) -> None:
    if not gh.configured(settings):
        raise ProblemError(
            409,
            "github_not_configured",
            "GitHub App not registered",
            "The platform owner has not registered the GitHub App yet.",
        )


@router.get("/api/v1/integrations/github/install")
async def install_url(ctx: OrgDep, settings: SettingsDep) -> dict[str, str]:
    ctx.require(P.INTEGRATION_MANAGE)
    _require_configured(settings)
    state = gh.sign_state(settings, str(ctx.org_id), str(ctx.identity.user_id))
    return {"url": f"https://github.com/apps/{settings.github_app_slug}/installations/new?state={state}"}


@router.get("/api/v1/integrations/github/callback", include_in_schema=False)
async def install_callback(
    session: SessionDep,
    settings: SettingsDep,
    installation_id: int = Query(...),
    state: str = Query(...),
    setup_action: str | None = None,
) -> RedirectResponse:
    """GitHub redirects the browser here after installation. The signed state carries the org and user."""
    _require_configured(settings)
    web = settings.public_base_url.rstrip("/") + "/app/integrations/"
    try:
        st = gh.read_state(settings, state)
    except jwt.PyJWTError:
        return RedirectResponse(f"{web}?error=invalid_state", status_code=303)
    org, user = uuid.UUID(st["org"]), uuid.UUID(st["sub"])
    await _bind(session, org=org, user=user, principal=f"user:{user}")
    member = (
        await session.execute(
            text("SELECT 1 FROM memberships WHERE organization_id = :o AND user_id = :u"), {"o": org, "u": user}
        )
    ).first()
    if not member:
        return RedirectResponse(f"{web}?error=not_a_member", status_code=303)
    try:
        info = await gh.installation(settings, installation_id)
    except httpx.HTTPError:
        return RedirectResponse(f"{web}?error=github_unreachable", status_code=303)
    account = info.get("account") or {}
    existing = (
        await session.execute(
            select(Integration).where(Integration.provider == "github", Integration.external_id == str(installation_id))
        )
    ).scalar_one_or_none()
    if existing is None:
        session.add(
            Integration(
                organization_id=org,
                provider="github",
                external_id=str(installation_id),
                display_name=account.get("login", f"installation {installation_id}"),
                status="active",
                config={"account_type": account.get("type"), "repository_selection": info.get("repository_selection")},
                installed_by=user,
            )
        )
        try:
            await session.flush()
        except IntegrityError:
            return RedirectResponse(f"{web}?error=already_connected", status_code=303)
        await record(
            session,
            org_id=org,
            actor=Actor("user", str(user)),
            action="integration.connected",
            resource_type="integration",
            details={"provider": "github", "account": account.get("login")},
        )
    return RedirectResponse(f"{web}?connected=github", status_code=303)


async def _integration(ctx: OrgDep, integration_id: uuid.UUID) -> Integration:
    i = (await ctx.session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
    if i is None or i.provider != "github":
        raise NotFound("Integration")
    if i.status != "active":
        raise ProblemError(409, "integration_inactive", "Integration is not active", f"Status: {i.status}")
    return i


@router.get("/api/v1/integrations/{integration_id}/repositories")
async def list_repositories(integration_id: uuid.UUID, ctx: OrgDep, settings: SettingsDep) -> list[dict[str, object]]:
    ctx.require(P.INTEGRATION_READ)
    _require_configured(settings)
    i = await _integration(ctx, integration_id)
    try:
        return await gh.repositories(settings, int(i.external_id))
    except httpx.HTTPError as exc:
        raise ProblemError(502, "github_error", "GitHub request failed") from exc


class GitHubSourceIn(BaseModel):
    integration_id: uuid.UUID
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    ref: str | None = Field(default=None, max_length=200, pattern=r"^[\w./-]+$")


@router.post("/api/v1/projects/{project_id}/sources/github", status_code=201, response_model=SourceOut)
async def add_github_source(
    project_id: uuid.UUID, body: GitHubSourceIn, ctx: OrgDep, settings: SettingsDep
) -> SourceOut:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.REPO_ANALYZE, workspace_id=p.workspace_id, project_id=p.id)
    _require_configured(settings)
    i = await _integration(ctx, body.integration_id)
    try:
        allowed = {r["full_name"] for r in await gh.repositories(settings, int(i.external_id))}
        if body.repository not in allowed:
            raise Forbidden("repository not included in this GitHub installation")
        data = await gh.snapshot(settings, int(i.external_id), body.repository, body.ref)
    except httpx.HTTPError as exc:
        raise ProblemError(502, "github_error", "Could not download the repository") from exc
    except ValueError as exc:
        raise ProblemError(413, "too_large", str(exc)) from exc
    return await _store_archive(
        ctx,
        settings,
        p,
        body.repository + (f"@{body.ref}" if body.ref else ""),
        data,
        f"https://github.com/{body.repository}",
        "github",
    )


@router.post("/webhooks/github", include_in_schema=False)
async def webhook(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    x_github_event: Annotated[str | None, Header()] = None,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> Response:
    body = await request.body()
    if not gh.verify_signature(settings, body, x_hub_signature_256):
        raise ProblemError(401, "invalid_signature", "Invalid webhook signature")
    payload = json.loads(body)
    inst = (payload.get("installation") or {}).get("id")
    if not inst:
        return Response(status_code=204)
    row = (
        await session.execute(
            text("SELECT id, organization_id FROM acf.find_integration('github', :e)"), {"e": str(inst)}
        )
    ).first()
    if row is None:
        return Response(status_code=204)  # not connected to any organization (yet)
    integration_id, org = row
    await _bind(session, org=org, user=None, principal="system:github")
    i = (await session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one()
    action = payload.get("action")
    i.last_event_at = datetime.now(UTC)
    if x_github_event == "installation" and action == "deleted":
        i.status = "revoked"
    elif x_github_event == "installation" and action == "suspend":
        i.status = "suspended"
    elif x_github_event == "installation" and action == "unsuspend":
        i.status = "active"
    details: dict[str, object] = {"event": x_github_event, "action": action}
    if x_github_event == "pull_request":
        pr = payload.get("pull_request") or {}
        repo = (payload.get("repository") or {}).get("full_name")
        details |= {"repository": repo, "number": pr.get("number")}
        if (
            action in ("opened", "synchronize", "reopened", "ready_for_review")
            and i.status == "active"
            and not pr.get("draft")
        ):
            linked = (
                (
                    await session.execute(
                        select(Project).where(
                            Project.settings["github"]["repository"].astext == repo,
                            Project.settings["github"]["integration_id"].astext == str(integration_id),
                            Project.settings["github"]["review_prs"].astext == "true",
                            Project.archived_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for p in linked:
                pr_review.schedule(org, p.id, integration_id, int(inst), payload)
            details["reviews_started"] = len(linked)
    await record(
        session,
        org_id=org,
        actor=Actor("system", "github"),
        action=f"github.{x_github_event}",
        resource_type="integration",
        resource_id=integration_id,
        details=details,
    )
    return Response(status_code=204)


# ---- Platform owner: one-click registration from a manifest (development only)


@router.get("/api/v1/integrations/github/manifest")
async def registration_manifest(
    identity: IdentityDep, settings: SettingsDep, name: str = Query(min_length=3, max_length=34)
):
    if identity.kind != "user" or settings.environment != "development":
        raise Forbidden("platform:github_registration")
    return {"post_to": "https://github.com/settings/apps/new", "manifest": gh.manifest(settings, name)}


@router.get("/api/v1/integrations/github/manifest-callback", include_in_schema=False)
async def manifest_callback(settings: SettingsDep, code: str = Query(..., max_length=100)) -> Response:
    """Exchange the one-time code for the new app's credentials and write them to a local file
    readable only by the owner, who then moves them into Infisical. Never logged or returned."""
    if settings.environment != "development":
        raise Forbidden("platform:github_registration")
    async with httpx.AsyncClient(base_url=settings.github_api_url, timeout=30, transport=gh.transport) as c:
        r = await c.post(f"/app-manifests/{code}/conversions", headers={"Accept": "application/vnd.github+json"})
    if r.status_code != 201:
        raise ProblemError(502, "github_error", "Manifest conversion failed")
    d = r.json()
    out = Path(settings.data_dir) / "github-app.credentials.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(
            {
                "ACF_GITHUB_APP_ID": str(d["id"]),
                "ACF_GITHUB_APP_SLUG": d["slug"],
                "ACF_GITHUB_PRIVATE_KEY": d["pem"],
                "ACF_GITHUB_WEBHOOK_SECRET": d.get("webhook_secret"),
            },
            f,
        )
    await asyncio.sleep(0)
    return Response(
        f"GitHub App '{d['slug']}' registered. Credentials written to {out.resolve()} (owner-only). "
        "Move them into Infisical, delete the file, and restart the API.",
        media_type="text/plain",
    )


class GitHubLinkIn(BaseModel):
    integration_id: uuid.UUID
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    review_prs: bool = False


@router.put("/api/v1/projects/{project_id}/github")
async def link_repository(
    project_id: uuid.UUID, body: GitHubLinkIn, ctx: OrgDep, settings: SettingsDep
) -> dict[str, object]:
    """Link a project to one repository of a GitHub installation and opt in to pull-request reviews."""
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_UPDATE, workspace_id=p.workspace_id, project_id=p.id)
    _require_configured(settings)
    i = await _integration(ctx, body.integration_id)
    try:
        allowed = {r["full_name"] for r in await gh.repositories(settings, int(i.external_id))}
    except httpx.HTTPError as exc:
        raise ProblemError(502, "github_error", "GitHub request failed") from exc
    if body.repository not in allowed:
        raise Forbidden("repository not included in this GitHub installation")
    link = {"integration_id": str(i.id), "repository": body.repository, "review_prs": body.review_prs}
    p.settings = {**(p.settings or {}), "github": link}
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="project.github_linked",
        resource_type="project",
        resource_id=p.id,
        details=link,
        ip_address=ctx.ip,
    )
    return link


@router.delete("/api/v1/projects/{project_id}/github", status_code=204)
async def unlink_repository(project_id: uuid.UUID, ctx: OrgDep) -> None:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_UPDATE, workspace_id=p.workspace_id, project_id=p.id)
    p.settings = {k: v for k, v in (p.settings or {}).items() if k != "github"}
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="project.github_unlinked",
        resource_type="project",
        resource_id=p.id,
        ip_address=ctx.ip,
    )
