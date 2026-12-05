"""Ticket trackers (Jira, Linear): OAuth install, target pickers, and findings → tickets."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Literal

import httpx
import jwt
from fastapi import APIRouter, Query, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from acf.api.deps import OrgDep, SessionDep, SettingsDep, _bind
from acf.api.routers.reviews import _project, get_review
from acf.config import Settings
from acf.db import sessionmaker
from acf.domains.audit.service import Actor, record
from acf.domains.integrations import oauth_state, secrets_box, trackers
from acf.domains.integrations.models import FindingTicket, Integration
from acf.domains.review.models import Finding, Review
from acf.errors import NotFound, ProblemError
from acf.rbac import P

log = logging.getLogger(__name__)
router = APIRouter(tags=["tickets"])
TrackerKey = Literal["jira", "linear"]


def _audience(provider: str) -> str:
    return f"{provider}-install"


def _require_configured(settings: Settings, provider: trackers.Provider) -> None:
    if not trackers.configured(settings, provider):
        raise ProblemError(
            409,
            f"{provider}_not_configured",
            f"{provider.title()} is not set up",
            f"The platform owner has not registered the {provider.title()} OAuth app (or the encryption key) yet.",
        )


@router.get("/api/v1/integrations/{provider}/install")
async def install_url(provider: TrackerKey, ctx: OrgDep, settings: SettingsDep) -> dict[str, str]:
    ctx.require(P.INTEGRATION_MANAGE)
    _require_configured(settings, provider)
    state = oauth_state.sign_state(settings, str(ctx.org_id), str(ctx.identity.user_id), _audience(provider))
    return {"url": trackers.authorize_url(settings, provider, state)}


@router.get("/api/v1/integrations/{provider}/callback", include_in_schema=False)
async def install_callback(
    provider: TrackerKey,
    session: SessionDep,
    settings: SettingsDep,
    state: str = Query(...),
    code: str | None = Query(default=None, max_length=2000),
    error: str | None = Query(default=None, max_length=200),
) -> RedirectResponse:
    """The provider redirects the browser here after consent. The signed state carries org and user."""
    web = settings.public_base_url.rstrip("/") + "/app/integrations/"

    def fail(reason: str) -> RedirectResponse:
        return RedirectResponse(f"{web}?error={reason}", status_code=303)

    _require_configured(settings, provider)
    try:
        st = oauth_state.read_state(settings, state, _audience(provider))
    except jwt.PyJWTError:
        return fail("invalid_state")
    if error or not code:
        return fail("access_denied")
    org, user = uuid.UUID(st["org"]), uuid.UUID(st["sub"])
    await _bind(session, org=org, user=user, principal=f"user:{user}")
    member = (
        await session.execute(
            text("SELECT 1 FROM memberships WHERE organization_id = :o AND user_id = :u"), {"o": org, "u": user}
        )
    ).first()
    if not member:
        return fail("not_a_member")
    try:
        bundle = await trackers.exchange_code(settings, provider, code)
        acct = await trackers.account(provider, bundle["access_token"])
    except trackers.TrackerError:
        return fail(f"{provider}_rejected")
    except httpx.HTTPError:
        return fail(f"{provider}_unreachable")
    sealed = secrets_box.seal(settings, bundle)
    existing = (
        await session.execute(
            select(Integration).where(Integration.provider == provider, Integration.external_id == acct.external_id)
        )
    ).scalar_one_or_none()
    if existing is not None:  # reconnect: replace the grant
        existing.credential_ref, existing.status, existing.display_name = sealed, "active", acct.display_name
        existing.config = {**(existing.config or {}), **acct.config}
        action = "integration.reconnected"
    else:
        try:
            async with session.begin_nested():
                session.add(
                    Integration(
                        organization_id=org,
                        provider=provider,
                        external_id=acct.external_id,
                        display_name=acct.display_name,
                        status="active",
                        config=acct.config,
                        credential_ref=sealed,
                        installed_by=user,
                    )
                )
        except IntegrityError:
            return fail("already_connected")  # one site / workspace belongs to one organization
        action = "integration.connected"
    await record(
        session,
        org_id=org,
        actor=Actor("user", str(user)),
        action=action,
        resource_type="integration",
        details={"provider": provider, "account": acct.display_name},
    )
    return RedirectResponse(f"{web}?connected={provider}", status_code=303)


async def _tracker_integration(ctx: OrgDep, integration_id: uuid.UUID) -> Integration:
    i = (await ctx.session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
    if i is None or i.provider not in trackers.PROVIDERS:
        raise NotFound("Integration")
    if i.status != "active":
        raise ProblemError(409, "integration_inactive", "Integration is not active", f"Status: {i.status}")
    return i


async def _persist_refresh(settings: Settings, i: Integration, org: uuid.UUID) -> dict[str, Any]:
    """Refresh in its own committed transaction: Atlassian rotates refresh tokens, so the new token
    must survive even if the caller's request later fails. The row lock serialises concurrent refreshes."""
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org, user=None, principal=f"system:{i.provider}")
        row = (await s.execute(select(Integration).where(Integration.id == i.id).with_for_update())).scalar_one()
        bundle = secrets_box.open_sealed(settings, row.credential_ref)
        if trackers.needs_refresh(bundle):  # another request may have refreshed while we waited
            bundle = await trackers.refresh(settings, i.provider, bundle)  # type: ignore[arg-type]
            row.credential_ref = secrets_box.seal(settings, bundle)
        sealed = row.credential_ref
    i.credential_ref = sealed
    return bundle


async def _access_token(ctx: OrgDep, settings: Settings, i: Integration) -> str:
    try:
        bundle = secrets_box.open_sealed(settings, i.credential_ref)
        if trackers.needs_refresh(bundle):
            bundle = await _persist_refresh(settings, i, ctx.org_id)
    except secrets_box.SecretsBoxError as exc:
        log.warning("tracker credential unusable", extra={"integration_id": str(i.id), "reason": str(exc)})
        raise ProblemError(409, "reauth_required", "Reconnect this integration", "Stored credentials unusable") from exc
    except trackers.ReauthRequired as exc:
        raise ProblemError(409, "reauth_required", "Reconnect this integration", str(exc)) from exc
    except httpx.HTTPError as exc:
        raise ProblemError(502, f"{i.provider}_error", f"{i.provider.title()} request failed") from exc
    return str(bundle["access_token"])


@router.get("/api/v1/integrations/{integration_id}/targets")
async def list_targets(integration_id: uuid.UUID, ctx: OrgDep, settings: SettingsDep) -> list[dict[str, str]]:
    """Jira projects or Linear teams, for the ticket target picker."""
    ctx.require(P.INTEGRATION_READ)
    i = await _tracker_integration(ctx, integration_id)
    _require_configured(settings, i.provider)  # type: ignore[arg-type]
    token = await _access_token(ctx, settings, i)
    try:
        return await trackers.targets(i.provider, token, i.external_id)  # type: ignore[arg-type]
    except trackers.ReauthRequired as exc:
        raise ProblemError(409, "reauth_required", "Reconnect this integration", str(exc)) from exc
    except (trackers.TrackerError, httpx.HTTPError, KeyError) as exc:
        raise ProblemError(502, f"{i.provider}_error", f"{i.provider.title()} request failed") from exc


class TicketIn(BaseModel):
    integration_id: uuid.UUID
    project_key: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{0,49}$")
    team_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{1,64}$")


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    finding_id: uuid.UUID
    integration_id: uuid.UUID
    provider: str
    target: str
    external_key: str
    url: str
    created_at: datetime
    created: bool = False


def _evidence(items: list[dict[str, object]]) -> list[str]:
    out: list[str] = []
    for e in items[:20]:
        if e.get("url"):
            s = str(e["url"])
        elif e.get("path") or e.get("source"):
            s = str(e.get("path") or e.get("source")) + (f":{e['line']}" if e.get("line") else "")
            if e.get("snippet"):
                s += f" — {e['snippet']}"
        elif e.get("id"):
            s = str(e["id"])
        else:
            continue
        out.append(s[:300])
    return out


async def _finding_scope(ctx: OrgDep, finding_id: uuid.UUID) -> tuple[Finding, Review]:
    f = (await ctx.session.execute(select(Finding).where(Finding.id == finding_id))).scalar_one_or_none()
    if f is None:
        raise NotFound("Finding")
    rv = (await ctx.session.execute(select(Review).where(Review.id == f.review_id))).scalar_one()
    p = await _project(ctx, rv.project_id)
    await ctx.require_scoped(P.PR_REVIEW, workspace_id=p.workspace_id, project_id=p.id)
    return f, rv


@router.post("/api/v1/findings/{finding_id}/ticket", response_model=TicketOut)
async def create_ticket(
    finding_id: uuid.UUID, body: TicketIn, ctx: OrgDep, settings: SettingsDep, response: Response
) -> TicketOut:
    """Create a Jira/Linear issue from a finding. Idempotent per finding + integration: a repeat
    call returns the existing ticket (200) instead of creating another (201)."""
    f, rv = await _finding_scope(ctx, finding_id)
    i = await _tracker_integration(ctx, body.integration_id)
    target = body.project_key if i.provider == "jira" else body.team_id
    if not target:
        field = "project_key" if i.provider == "jira" else "team_id"
        raise ProblemError(422, "target_required", f"{field} is required for {i.provider}")
    # Serialise concurrent requests for the same finding + integration before checking for a ticket.
    await ctx.session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"ticket:{f.id}:{i.id}"}
    )
    existing = (
        await ctx.session.execute(
            select(FindingTicket).where(FindingTicket.finding_id == f.id, FindingTicket.integration_id == i.id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        response.status_code = 200
        return TicketOut.model_validate(existing)
    _require_configured(settings, i.provider)  # type: ignore[arg-type]
    token = await _access_token(ctx, settings, i)
    content = trackers.TicketContent(
        title=f.title,
        severity=f.severity,
        area=f.area,
        description=f.description,
        recommendation=f.recommendation,
        evidence=_evidence(f.evidence or []),
        report_url=f"{settings.public_base_url.rstrip('/')}/app/reviews/detail/?id={rv.id}",
    )
    try:
        created = await trackers.create_ticket(
            i.provider,  # type: ignore[arg-type]
            token,
            i.external_id,
            i.config or {},
            target,
            content,
        )
    except trackers.ReauthRequired as exc:
        raise ProblemError(409, "reauth_required", "Reconnect this integration", str(exc)) from exc
    except trackers.TrackerError as exc:
        raise ProblemError(502, f"{i.provider}_error", "Ticket was not created", str(exc)) from exc
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise ProblemError(502, f"{i.provider}_error", "Ticket was not created") from exc
    t = FindingTicket(
        organization_id=ctx.org_id,
        finding_id=f.id,
        integration_id=i.id,
        provider=i.provider,
        target=target,
        external_key=created.external_key[:100],
        url=created.url[:500],
        created_by=ctx.identity.user_id if ctx.identity.kind == "user" else None,
    )
    ctx.session.add(t)
    await ctx.session.flush()
    await ctx.session.refresh(t)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="finding.ticket_created",
        resource_type="finding",
        resource_id=f.id,
        details={"provider": i.provider, "integration_id": str(i.id), "target": target, "key": t.external_key},
        ip_address=ctx.ip,
    )
    response.status_code = 201
    return TicketOut.model_validate(t).model_copy(update={"created": True})


@router.get("/api/v1/reviews/{review_id}/tickets", response_model=list[TicketOut])
async def review_tickets(review_id: uuid.UUID, ctx: OrgDep) -> list[TicketOut]:
    """Tickets already created for this review's findings (shown on the report)."""
    rv = await get_review(review_id, ctx)
    rows = (
        await ctx.session.execute(
            select(FindingTicket)
            .join(Finding, Finding.id == FindingTicket.finding_id)
            .where(Finding.review_id == rv.id)
            .order_by(FindingTicket.created_at)
        )
    ).scalars()
    return [TicketOut.model_validate(r) for r in rows]
