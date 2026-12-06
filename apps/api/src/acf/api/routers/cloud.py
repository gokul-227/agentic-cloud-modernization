"""Read-only cloud connections (AWS verified flow; Azure/GCP unverified) and project selection."""

from __future__ import annotations

import asyncio
import uuid

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from acf.api.deps import OrgDep, SettingsDep
from acf.api.routers.integrations import IntegrationOut
from acf.api.routers.reviews import _project
from acf.domains.audit.service import record
from acf.domains.integrations import aws, federated
from acf.domains.integrations.cloud import PROVIDERS
from acf.domains.integrations.models import Integration
from acf.errors import NotFound, ProblemError
from acf.rbac import P

router = APIRouter(tags=["cloud"])
GUID = r"^[0-9a-fA-F-]{36}$"


class ConnectOut(BaseModel):
    integration: IntegrationOut
    instructions: list[str]
    quick_create_url: str | None = None
    template: str | None = None
    unverified: bool = False


def _require_aws(settings: SettingsDep) -> None:
    if not settings.aws_platform_principal_arn:
        raise ProblemError(
            409,
            "aws_not_configured",
            "AWS connector not configured",
            "The platform owner has not set ACF_AWS_PLATFORM_PRINCIPAL_ARN yet.",
        )


def _require_federation(settings: SettingsDep) -> None:
    if not federated.configured(settings):
        raise ProblemError(
            409,
            "federation_not_configured",
            "Cloud federation not configured",
            "The platform owner has not set ACF_CLOUD_OIDC_ISSUER and ACF_CLOUD_OIDC_PRIVATE_KEY yet.",
        )


async def _create(ctx: OrgDep, provider: str, external_id: str, name: str, config: dict[str, object]) -> Integration:
    ctx.require(P.INTEGRATION_MANAGE)
    i = Integration(
        organization_id=ctx.org_id,
        provider=provider,
        external_id=external_id,
        display_name=name,
        status="pending",
        config=config,
        installed_by=ctx.identity.user_id,
    )
    ctx.session.add(i)
    await ctx.session.flush()
    await ctx.session.refresh(i)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="integration.connect_started",
        resource_type="integration",
        resource_id=i.id,
        details={"provider": provider, "name": name},
        ip_address=ctx.ip,
    )
    return i


@router.get("/api/v1/integrations/aws/template.yaml", response_class=PlainTextResponse)
async def aws_template() -> PlainTextResponse:
    """Public and static: CloudFormation fetches it for quick-create. Contains no customer data."""
    return PlainTextResponse(aws.template(), media_type="application/x-yaml")


class AwsConnectIn(BaseModel):
    account_id: str = Field(pattern=r"^\d{12}$")
    # Omitted: scan every region enabled for the account. Given: scan only these (allow-list).
    regions: list[str] | None = Field(default=None, min_length=1, max_length=20)


@router.post("/api/v1/integrations/aws/connect", status_code=201, response_model=ConnectOut)
async def aws_connect(body: AwsConnectIn, ctx: OrgDep, settings: SettingsDep) -> ConnectOut:
    ctx.require(P.INTEGRATION_MANAGE)
    _require_aws(settings)
    if body.regions is not None and not all(aws.REGION_RE.match(r) for r in body.regions):
        raise ProblemError(422, "invalid_region", "Invalid AWS region name")
    regions = body.regions or ["us-east-1"]
    mode = "allowlist" if body.regions else "all_enabled"
    ext = aws.new_external_id()
    i = await _create(
        ctx,
        "aws",
        ext,
        f"AWS {body.account_id}",
        {"account_id": body.account_id, "regions": regions, "region_mode": mode},
    )
    return ConnectOut(
        integration=IntegrationOut.model_validate(i),
        quick_create_url=aws.quick_create_url(settings, ext, regions[0]),
        template=aws.template(),
        instructions=[
            f"Sign in to AWS account {body.account_id} and open the CloudFormation link.",
            "Acknowledge IAM resource creation and create the stack (read-only: SecurityAudit, ViewOnlyAccess, "
            "ce:GetCostAndUsage).",
            "Copy the RoleArn output and paste it here, then Verify.",
        ],
    )


class AzureConnectIn(BaseModel):
    tenant_id: str = Field(pattern=GUID)
    client_id: str = Field(pattern=GUID)
    subscription_id: str = Field(pattern=GUID)


@router.post("/api/v1/integrations/azure/connect", status_code=201, response_model=ConnectOut)
async def azure_connect(body: AzureConnectIn, ctx: OrgDep, settings: SettingsDep) -> ConnectOut:
    ctx.require(P.INTEGRATION_MANAGE)
    _require_federation(settings)
    cid = uuid.uuid4()
    i = await _create(
        ctx,
        "azure",
        f"{body.subscription_id}:{cid.hex[:8]}",
        f"Azure {body.subscription_id[:8]}",
        {**body.model_dump(), "unverified": True},
    )
    return ConnectOut(
        integration=IntegrationOut.model_validate(i),
        instructions=federated.azure_instructions(settings, i.id),
        unverified=True,
    )


class GcpConnectIn(BaseModel):
    project_id: str = Field(pattern=r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
    project_number: str = Field(pattern=r"^\d{6,20}$")
    pool_id: str = Field(pattern=r"^[a-z0-9-]{4,32}$")
    provider_id: str = Field(pattern=r"^[a-z0-9-]{4,32}$")
    service_account_email: str = Field(pattern=r"^[a-z0-9-]+@[a-z0-9-]+\.iam\.gserviceaccount\.com$")


@router.post("/api/v1/integrations/gcp/connect", status_code=201, response_model=ConnectOut)
async def gcp_connect(body: GcpConnectIn, ctx: OrgDep, settings: SettingsDep) -> ConnectOut:
    ctx.require(P.INTEGRATION_MANAGE)
    _require_federation(settings)
    cid = uuid.uuid4()
    i = await _create(
        ctx,
        "gcp",
        f"{body.project_id}:{cid.hex[:8]}",
        f"GCP {body.project_id}",
        {**body.model_dump(), "unverified": True},
    )
    return ConnectOut(
        integration=IntegrationOut.model_validate(i),
        instructions=federated.gcp_instructions(settings, i.id),
        unverified=True,
    )


@router.get("/api/v1/integrations/{integration_id}/setup")
async def setup_instructions(integration_id: uuid.UUID, ctx: OrgDep, settings: SettingsDep) -> dict[str, object]:
    ctx.require(P.INTEGRATION_READ)
    i = await _cloud(ctx, integration_id)
    if i.provider == "aws":
        return {
            "provider": "aws",
            "quick_create_url": aws.quick_create_url(settings, i.external_id),
            "template_url": aws.template_url(settings),
        }
    fn = federated.azure_instructions if i.provider == "azure" else federated.gcp_instructions
    return {"provider": i.provider, "instructions": fn(settings, i.id), "unverified": True}


async def _cloud(ctx: OrgDep, integration_id: uuid.UUID) -> Integration:
    i = (await ctx.session.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
    if i is None or i.provider not in PROVIDERS:
        raise NotFound("Integration")
    return i


class VerifyIn(BaseModel):
    role_arn: str | None = Field(default=None, max_length=600)


@router.post("/api/v1/integrations/{integration_id}/verify", response_model=IntegrationOut)
async def verify(integration_id: uuid.UUID, body: VerifyIn, ctx: OrgDep, settings: SettingsDep) -> IntegrationOut:
    ctx.require(P.INTEGRATION_MANAGE)
    i = await _cloud(ctx, integration_id)
    cfg = dict(i.config)
    try:
        if i.provider == "aws":
            _require_aws(settings)
            m = aws.ROLE_ARN_RE.match(body.role_arn or "")
            if not m:
                raise ProblemError(422, "invalid_role_arn", "Enter the RoleArn output of the CloudFormation stack")
            if m.group(1) != cfg.get("account_id"):
                raise ProblemError(422, "account_mismatch", "The role belongs to a different AWS account")
            seen = await asyncio.to_thread(aws.verify, m.group(0), i.external_id)
            if seen != cfg.get("account_id"):
                raise ProblemError(422, "account_mismatch", "The assumed role reports a different AWS account")
            cfg["role_arn"] = m.group(0)
        elif i.provider == "azure":
            _require_federation(settings)
            await federated.azure_verify(settings, cfg, i.id)
        else:
            _require_federation(settings)
            await federated.gcp_verify(settings, cfg, i.id)
    except (aws.AwsError, federated.FederationError) as exc:
        raise ProblemError(400, "verification_failed", "Could not access the cloud account", str(exc)) from exc
    i.config, i.status = cfg, "active"
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="integration.connected",
        resource_type="integration",
        resource_id=i.id,
        details={"provider": i.provider},
        ip_address=ctx.ip,
    )
    await ctx.session.flush()
    await ctx.session.refresh(i)
    return IntegrationOut.model_validate(i)


class ProjectCloudIn(BaseModel):
    integration_id: uuid.UUID | None


@router.get("/api/v1/projects/{project_id}/cloud")
async def get_project_cloud(project_id: uuid.UUID, ctx: OrgDep) -> dict[str, object]:
    ctx.require(P.PROJECT_READ)
    p = await _project(ctx, project_id)
    return {"cloud": (p.settings or {}).get("cloud")}


@router.put("/api/v1/projects/{project_id}/cloud")
async def set_project_cloud(project_id: uuid.UUID, body: ProjectCloudIn, ctx: OrgDep) -> dict[str, object]:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_UPDATE, workspace_id=p.workspace_id, project_id=p.id)
    settings = dict(p.settings or {})
    if body.integration_id is None:
        settings.pop("cloud", None)
    else:
        i = await _cloud(ctx, body.integration_id)  # RLS: other organizations' rows are invisible
        settings["cloud"] = {"integration_id": str(i.id), "provider": i.provider}
    p.settings = settings
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="project.cloud_set",
        resource_type="project",
        resource_id=p.id,
        details={"integration_id": str(body.integration_id) if body.integration_id else None},
        ip_address=ctx.ip,
    )
    await ctx.session.flush()
    return {"cloud": settings.get("cloud")}


# Set ACF_CLOUD_OIDC_ISSUER to "<public API URL>/oidc/cloud" so these are discoverable at the issuer.
@router.get("/oidc/cloud/.well-known/openid-configuration", include_in_schema=False)
async def oidc_configuration(settings: SettingsDep) -> dict[str, object]:
    _require_federation(settings)
    issuer = str(settings.cloud_oidc_issuer).rstrip("/")
    return {
        "issuer": issuer,
        "jwks_uri": f"{issuer}/jwks.json",
        "response_types_supported": ["id_token"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
    }


@router.get("/oidc/cloud/jwks.json", include_in_schema=False)
async def oidc_jwks(settings: SettingsDep) -> dict[str, object]:
    _require_federation(settings)
    return federated.jwks(settings)
