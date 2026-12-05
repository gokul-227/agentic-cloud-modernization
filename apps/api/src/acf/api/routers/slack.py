"""Slack app: OAuth v2 install, Events API webhook (the bot), and per-project channel links."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated

import httpx
import jwt
from fastapi import APIRouter, BackgroundTasks, Header, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from acf.api.deps import OrgContext, OrgDep, SessionDep, SettingsDep, _bind
from acf.api.routers.reviews import _project
from acf.domains.audit.service import Actor, record
from acf.domains.integrations import github as gh
from acf.domains.integrations import secrets_box, slack_bot
from acf.domains.integrations import slack as sl
from acf.domains.integrations.models import Integration, SlackLinkNonce, SlackUserLink
from acf.errors import NotFound, ProblemError
from acf.rbac import P

log = logging.getLogger(__name__)
router = APIRouter(tags=["slack"])


def _require_configured(settings) -> None:
    if not sl.configured(settings):
        raise ProblemError(
            409,
            "slack_not_configured",
            "Slack app not registered",
            "The platform owner has not registered the Slack app yet.",
        )


@router.get("/api/v1/integrations/slack/install")
async def install_url(ctx: OrgDep, settings: SettingsDep) -> dict[str, str]:
    ctx.require(P.INTEGRATION_MANAGE)
    _require_configured(settings)
    state = gh.sign_state(settings, str(ctx.org_id), str(ctx.identity.user_id), audience=sl.STATE_AUDIENCE)
    return {"url": sl.authorize_url(settings, state)}


@router.get("/api/v1/integrations/slack/callback", include_in_schema=False)
async def install_callback(
    session: SessionDep,
    settings: SettingsDep,
    state: str = Query(...),
    code: str | None = Query(None, max_length=300),
    error: str | None = Query(None, max_length=100),
) -> RedirectResponse:
    """Slack redirects the browser here after the user approves (or cancels) the install."""
    _require_configured(settings)
    web = settings.public_base_url.rstrip("/") + "/app/integrations/"
    try:
        st = gh.read_state(settings, state, audience=sl.STATE_AUDIENCE)
    except jwt.PyJWTError:
        return RedirectResponse(f"{web}?error=invalid_state", status_code=303)
    if error or not code:
        return RedirectResponse(f"{web}?error=slack_cancelled", status_code=303)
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
        d = await sl.oauth_access(settings, code)
    except (httpx.HTTPError, sl.SlackError):
        return RedirectResponse(f"{web}?error=slack_oauth_failed", status_code=303)
    team = d.get("team") or {}
    team_id, token = team.get("id"), d.get("access_token")
    if not team_id or not token or d.get("token_type", "bot") != "bot":
        return RedirectResponse(f"{web}?error=slack_oauth_failed", status_code=303)
    ref = secrets_box.seal(settings, {"bot_token": str(token)})
    config = {"bot_user_id": d.get("bot_user_id"), "app_id": d.get("app_id"), "scope": d.get("scope")}
    existing = (
        await session.execute(
            select(Integration).where(Integration.provider == "slack", Integration.external_id == str(team_id))
        )
    ).scalar_one_or_none()
    if existing is not None:  # reinstall by the same organization: rotate the stored token
        existing.credential_ref, existing.config, existing.status = ref, config, "active"
        action = "integration.reconnected"
    else:
        session.add(
            Integration(
                organization_id=org,
                provider="slack",
                external_id=str(team_id),
                display_name=str(team.get("name") or team_id)[:200],
                status="active",
                config=config,
                credential_ref=ref,
                installed_by=user,
            )
        )
        action = "integration.connected"
    try:
        await session.flush()
    except IntegrityError:  # the workspace is connected to another organization (invisible under RLS)
        return RedirectResponse(f"{web}?error=already_connected", status_code=303)
    await record(
        session,
        org_id=org,
        actor=Actor("user", str(user)),
        action=action,
        resource_type="integration",
        details={"provider": "slack", "team": team.get("name")},
    )
    return RedirectResponse(f"{web}?connected=slack", status_code=303)


@router.post("/webhooks/slack/events", include_in_schema=False)
async def events(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    background: BackgroundTasks,
    x_slack_request_timestamp: Annotated[str | None, Header()] = None,
    x_slack_signature: Annotated[str | None, Header()] = None,
    x_slack_retry_num: Annotated[str | None, Header()] = None,
) -> Response:
    body = await request.body()
    if not sl.verify_signature(settings, body, x_slack_request_timestamp, x_slack_signature):
        raise ProblemError(401, "invalid_signature", "Invalid request signature")
    payload = json.loads(body)
    if payload.get("type") == "url_verification":
        return JSONResponse({"challenge": payload.get("challenge")})
    if payload.get("type") != "event_callback" or x_slack_retry_num:
        return Response(status_code=200)  # retries are acknowledged, not re-run (no duplicate reviews)
    row = (
        await session.execute(
            text("SELECT id, organization_id FROM acf.find_integration('slack', :e)"),
            {"e": str(payload.get("team_id"))},
        )
    ).first()
    if row is None:
        return Response(status_code=200)
    integration_id, org = row
    await _bind(session, org=org, user=None, principal=slack_bot.PRINCIPAL)
    i = (await session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one()
    i.last_event_at = datetime.now(UTC)
    event = payload.get("event") or {}
    etype = event.get("type")
    if etype in ("app_uninstalled", "tokens_revoked"):
        i.status = "revoked"
        await record(
            session,
            org_id=org,
            actor=Actor("system", "slack"),
            action=f"slack.{etype}",
            resource_type="integration",
            resource_id=integration_id,
        )
        return Response(status_code=200)
    from_bot = event.get("bot_id") or event.get("subtype") or event.get("user") == i.config.get("bot_user_id")
    is_dm = etype == "message" and event.get("channel_type") == "im"
    if (etype == "app_mention" or is_dm) and not from_bot and i.status == "active" and event.get("channel"):
        background.add_task(slack_bot.handle_event, org, integration_id, event)
    return Response(status_code=200)


class SlackLinkIn(BaseModel):
    integration_id: uuid.UUID
    channel: str = Field(pattern=r"^[CG][A-Z0-9]{6,20}$", description="Slack channel id, e.g. C0123456789")


@router.put("/api/v1/projects/{project_id}/slack")
async def link_channel(project_id: uuid.UUID, body: SlackLinkIn, ctx: OrgDep) -> dict[str, str]:
    """Post a summary to this channel whenever a review of the project completes. The bot must be
    a member of the channel (invite it with /invite)."""
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_UPDATE, workspace_id=p.workspace_id, project_id=p.id)
    i = (
        await ctx.session.execute(select(Integration).where(Integration.id == body.integration_id))
    ).scalar_one_or_none()
    if i is None or i.provider != "slack":
        raise NotFound("Integration")
    if i.status != "active":
        raise ProblemError(409, "integration_inactive", "Integration is not active", f"Status: {i.status}")
    link = {"integration_id": str(i.id), "channel": body.channel}
    p.settings = {**(p.settings or {}), "slack": link}
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="project.slack_linked",
        resource_type="project",
        resource_id=p.id,
        details=link,
        ip_address=ctx.ip,
    )
    return link


@router.delete("/api/v1/projects/{project_id}/slack", status_code=204)
async def unlink_channel(project_id: uuid.UUID, ctx: OrgDep) -> None:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_UPDATE, workspace_id=p.workspace_id, project_id=p.id)
    p.settings = {k: v for k, v in (p.settings or {}).items() if k != "slack"}
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="project.slack_unlinked",
        resource_type="project",
        resource_id=p.id,
        ip_address=ctx.ip,
    )


class SlackUserLinkIn(BaseModel):
    token: str = Field(min_length=10, max_length=2000)


class SlackUserLinkOut(BaseModel):
    id: uuid.UUID
    integration_id: uuid.UUID
    slack_user_id: str
    user_id: uuid.UUID
    workspace: str | None = None
    created_at: datetime


def _link_out(link: SlackUserLink, names: dict[uuid.UUID, str]) -> SlackUserLinkOut:
    return SlackUserLinkOut(
        id=link.id,
        integration_id=link.integration_id,
        slack_user_id=link.slack_user_id,
        user_id=link.user_id,
        workspace=names.get(link.integration_id),
        created_at=link.created_at,
    )


async def _workspace_names(ctx: OrgContext) -> dict[uuid.UUID, str]:
    rows = (
        await ctx.session.execute(
            select(Integration.id, Integration.display_name).where(Integration.provider == "slack")
        )
    ).all()
    return {i: n for i, n in rows}


def _invalid_link() -> ProblemError:
    return ProblemError(
        400, "invalid_link_token", "Invalid link", "The link is invalid or has expired. Ask the bot for a new one."
    )


@router.post("/api/v1/integrations/slack/link", response_model=SlackUserLinkOut)
async def link_slack_user(body: SlackUserLinkIn, ctx: OrgDep, settings: SettingsDep) -> SlackUserLinkOut:
    """Link the Slack user named in a bot-issued, one-time token to the calling user. The caller
    must be a member of the token's organization (sent as X-Organization-Id)."""
    if ctx.identity.kind != "user" or ctx.identity.user_id is None:
        raise ProblemError(403, "user_required", "Only a signed-in user can link a Slack account")
    try:
        t = sl.read_link_token(settings, body.token)
        org, integration_id = uuid.UUID(str(t["org"])), uuid.UUID(str(t["iid"]))
        slack_user, nonce = str(t["suid"]), str(t["nonce"])
    except (jwt.PyJWTError, ValueError) as exc:
        raise _invalid_link() from exc
    if org != ctx.org_id:  # a token for another organization (that the caller may not belong to)
        raise _invalid_link()
    if not slack_bot.SLACK_USER.match(slack_user) or len(nonce) > 64:
        raise _invalid_link()
    i = (await ctx.session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
    if i is None or i.provider != "slack" or i.status != "active":
        raise _invalid_link()
    try:
        async with ctx.session.begin_nested():
            ctx.session.add(SlackLinkNonce(nonce=nonce, organization_id=org))
            await ctx.session.flush()
    except IntegrityError as exc:
        raise ProblemError(409, "link_token_used", "Link already used", "Ask the bot for a new link.") from exc
    link = (
        await ctx.session.execute(
            select(SlackUserLink).where(
                SlackUserLink.integration_id == integration_id, SlackUserLink.slack_user_id == slack_user
            )
        )
    ).scalar_one_or_none()
    previous = None
    if link is None:
        link = SlackUserLink(
            organization_id=org, integration_id=integration_id, slack_user_id=slack_user, user_id=ctx.identity.user_id
        )
        ctx.session.add(link)
    elif link.user_id != ctx.identity.user_id:  # the Slack user proved control again: re-point the link
        previous, link.user_id = link.user_id, ctx.identity.user_id
    await ctx.session.flush()
    await ctx.session.refresh(link)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="slack.user_linked",
        resource_type="integration",
        resource_id=integration_id,
        details={"slack_user_id": slack_user, **({"previous_user_id": str(previous)} if previous else {})},
        ip_address=ctx.ip,
    )
    return _link_out(link, {i.id: i.display_name})


@router.get("/api/v1/integrations/slack/link", response_model=list[SlackUserLinkOut])
async def my_slack_links(ctx: OrgDep) -> list[SlackUserLinkOut]:
    """The caller's own Slack links in this organization."""
    rows = (
        await ctx.session.execute(select(SlackUserLink).where(SlackUserLink.user_id == ctx.identity.user_id))
    ).scalars()
    names = await _workspace_names(ctx)
    return [_link_out(r, names) for r in rows]


@router.delete("/api/v1/integrations/slack/link", status_code=204)
async def unlink_slack_user(ctx: OrgDep) -> None:
    """Remove the caller's own Slack links in this organization."""
    rows = list(
        (
            await ctx.session.execute(select(SlackUserLink).where(SlackUserLink.user_id == ctx.identity.user_id))
        ).scalars()
    )
    for r in rows:
        await ctx.session.delete(r)
        await record(
            ctx.session,
            org_id=ctx.org_id,
            actor=ctx.actor,
            action="slack.user_unlinked",
            resource_type="integration",
            resource_id=r.integration_id,
            details={"slack_user_id": r.slack_user_id},
            ip_address=ctx.ip,
        )


@router.get("/api/v1/integrations/slack/links", response_model=list[SlackUserLinkOut])
async def list_slack_links(ctx: OrgDep) -> list[SlackUserLinkOut]:
    """All Slack links of the organization (integration managers only: it maps people to Slack ids)."""
    ctx.require(P.INTEGRATION_MANAGE)
    rows = (await ctx.session.execute(select(SlackUserLink).order_by(SlackUserLink.created_at))).scalars()
    names = await _workspace_names(ctx)
    return [_link_out(r, names) for r in rows]
