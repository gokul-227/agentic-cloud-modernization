"""Integrations hub: connector catalogue and installed connectors for the organization."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from acf.api.deps import OrgDep, SettingsDep
from acf.config import Settings
from acf.domains.audit.service import record
from acf.domains.integrations.models import Integration
from acf.domains.integrations.registry import BY_KEY, CATALOGUE
from acf.errors import NotFound
from acf.rbac import P

router = APIRouter(prefix="/api/v1", tags=["integrations"])


def _effective_status(key: str, status: str, settings: Settings) -> str:
    c = BY_KEY[key]
    if status == "needs_platform_setup" and all(
        getattr(settings, s.removeprefix("ACF_").lower(), None) for s in c.platform_settings
    ):
        return "available"
    return status


@router.get("/integrations/catalogue")
async def catalogue(ctx: OrgDep, settings: SettingsDep) -> list[dict[str, object]]:
    ctx.require(P.INTEGRATION_READ)
    return [{**asdict(c), "status": _effective_status(c.key, c.status, settings)} for c in CATALOGUE]


class IntegrationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    provider: str
    external_id: str
    display_name: str
    status: str
    config: dict[str, object]
    created_at: datetime
    last_event_at: datetime | None


@router.get("/integrations", response_model=list[IntegrationOut])
async def installed(ctx: OrgDep) -> list[IntegrationOut]:
    ctx.require(P.INTEGRATION_READ)
    rows = (await ctx.session.execute(select(Integration).order_by(Integration.created_at.desc()))).scalars()
    return [IntegrationOut.model_validate(r) for r in rows]


@router.delete("/integrations/{integration_id}", status_code=204)
async def disconnect(integration_id: uuid.UUID, ctx: OrgDep) -> None:
    ctx.require(P.INTEGRATION_MANAGE)
    i = (await ctx.session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
    if i is None:
        raise NotFound("Integration")
    await ctx.session.delete(i)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="integration.disconnected",
        resource_type="integration",
        resource_id=integration_id,
        details={"provider": i.provider},
        ip_address=ctx.ip,
    )
