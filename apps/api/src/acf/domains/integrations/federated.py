"""Azure and Google Cloud read-only connectors via workload identity federation (UNVERIFIED).

The platform acts as an OIDC issuer (``ACF_CLOUD_OIDC_ISSUER``) and signs a short-lived assertion
with ``ACF_CLOUD_OIDC_PRIVATE_KEY``; the customer's cloud trusts that issuer for one subject per
connection. No customer secret is ever stored. These paths are exercised only against mocked HTTP in
tests and have not been run against a real Azure tenant or GCP project — they are labelled unverified.
"""

from __future__ import annotations

import base64
import time
import uuid
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from acf.config import Settings
from acf.domains.review.analyzers.base import RawFinding

transport: httpx.AsyncBaseTransport | None = None  # tests inject a MockTransport
AZURE_AUDIENCE = "api://AzureADTokenExchange"
AZURE_LOGIN = "https://login.microsoftonline.com"
AZURE_ARM = "https://management.azure.com"
GCP_STS = "https://sts.googleapis.com/v1/token"
GCP_IAMCRED = "https://iamcredentials.googleapis.com/v1"
GCP_ASSET = "https://cloudasset.googleapis.com/v1"


class FederationError(Exception):
    pass


def configured(settings: Settings) -> bool:
    return bool(settings.cloud_oidc_issuer and settings.cloud_oidc_private_key)


def subject(integration_id: uuid.UUID | str) -> str:
    return f"acf:integration:{integration_id}"


def _key(settings: Settings) -> RSAPrivateKey:
    if not configured(settings):
        raise FederationError("Cloud federation is not configured by the platform owner")
    assert settings.cloud_oidc_private_key is not None
    k = load_pem_private_key(settings.cloud_oidc_private_key.get_secret_value().encode(), password=None)
    if not isinstance(k, RSAPrivateKey):
        raise FederationError("ACF_CLOUD_OIDC_PRIVATE_KEY must be an RSA key")
    return k


def assertion(settings: Settings, audience: str, sub: str) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "iss": settings.cloud_oidc_issuer,
            "sub": sub,
            "aud": audience,
            "iat": now,
            "nbf": now - 30,
            "exp": now + 300,
            "jti": uuid.uuid4().hex,
        },
        _key(settings),
        algorithm="RS256",
        headers={"kid": settings.cloud_oidc_key_id},
    )


def jwks(settings: Settings) -> dict[str, object]:
    pub = _key(settings).public_key().public_numbers()

    def b64(n: int) -> str:
        return base64.urlsafe_b64encode(n.to_bytes((n.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()

    return {
        "keys": [
            {
                "kty": "RSA",
                "use": "sig",
                "alg": "RS256",
                "kid": settings.cloud_oidc_key_id,
                "n": b64(pub.n),
                "e": b64(pub.e),
            }
        ]
    }


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=transport, timeout=30)


def _ev(provider: str, region: str, resource: str, **extra: object) -> list[dict[str, object]]:
    return [
        {"type": "cloud", "provider": provider, "region": region, "resource": resource, "unverified": True, **extra}
    ]


# ---------------------------------------------------------------- Azure


def azure_instructions(settings: Settings, integration_id: uuid.UUID) -> list[str]:
    return [
        "In Microsoft Entra ID, create an app registration (single tenant).",
        "Certificates & secrets → Federated credentials → Add → 'Other issuer': "
        f"issuer = {settings.cloud_oidc_issuer or '<ACF_CLOUD_OIDC_ISSUER not configured>'}, "
        f"subject = {subject(integration_id)}, audience = {AZURE_AUDIENCE}.",
        "In the subscription, Access control (IAM) → Add role assignment → 'Reader' → the app registration.",
        "Enter the directory (tenant) id, application (client) id and subscription id here, then Verify.",
    ]


async def _azure_token(settings: Settings, cfg: dict[str, Any], integration_id: uuid.UUID) -> str:
    async with _client() as c:
        r = await c.post(
            f"{AZURE_LOGIN}/{cfg['tenant_id']}/oauth2/v2.0/token",
            data={
                "client_id": cfg["client_id"],
                "scope": f"{AZURE_ARM}/.default",
                "grant_type": "client_credentials",
                "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                "client_assertion": assertion(settings, AZURE_AUDIENCE, subject(integration_id)),
            },
        )
    if r.status_code != 200:
        raise FederationError(f"Azure token exchange failed (HTTP {r.status_code})")
    return str(r.json()["access_token"])


async def _azure_graph(token: str, subscription: str, query: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    body: dict[str, Any] = {"subscriptions": [subscription], "query": query, "options": {"$top": 1000}}
    async with _client() as c:
        for _ in range(10):
            r = await c.post(
                f"{AZURE_ARM}/providers/Microsoft.ResourceGraph/resources?api-version=2022-10-01",
                json=body,
                headers={"Authorization": f"Bearer {token}"},
            )
            if r.status_code != 200:
                raise FederationError(f"Azure Resource Graph query failed (HTTP {r.status_code})")
            data = r.json()
            rows += data.get("data", [])
            if not data.get("$skipToken"):
                break
            body["options"]["$skipToken"] = data["$skipToken"]
    return rows


async def azure_verify(settings: Settings, cfg: dict[str, Any], integration_id: uuid.UUID) -> None:
    token = await _azure_token(settings, cfg, integration_id)
    await _azure_graph(token, cfg["subscription_id"], "Resources | take 1")


async def azure_scan(
    settings: Settings, cfg: dict[str, Any], integration_id: uuid.UUID
) -> tuple[list[RawFinding], dict[str, object]]:
    token = await _azure_token(settings, cfg, integration_id)
    rows = await _azure_graph(token, cfg["subscription_id"], "Resources | project id, name, type, location, properties")
    out: list[RawFinding] = []
    types: dict[str, int] = {}
    for r in rows:
        t = str(r.get("type", "")).lower()
        types[t] = types.get(t, 0) + 1
        p = r.get("properties") or {}
        loc, rid = str(r.get("location", "")), str(r.get("id", ""))
        if t == "microsoft.storage/storageaccounts":
            if p.get("allowBlobPublicAccess"):
                out.append(
                    RawFinding(
                        "security",
                        "high",
                        f"Storage account {r.get('name')} allows public blob access",
                        "Containers can be made anonymously readable.",
                        "Set allowBlobPublicAccess=false.",
                        "azure.storage.public_blob",
                        _ev("azure", loc, rid),
                        "small",
                    )
                )
            if p.get("supportsHttpsTrafficOnly") is False:
                out.append(
                    RawFinding(
                        "security",
                        "medium",
                        f"Storage account {r.get('name')} accepts plain HTTP",
                        "Data can travel unencrypted.",
                        "Enable 'Secure transfer required'.",
                        "azure.storage.http",
                        _ev("azure", loc, rid),
                        "small",
                    )
                )
        if t == "microsoft.sql/servers" and str(p.get("publicNetworkAccess", "")).lower() == "enabled":
            out.append(
                RawFinding(
                    "security",
                    "high",
                    f"SQL server {r.get('name')} allows public network access",
                    "The database server is reachable from the internet (subject to firewall rules).",
                    "Disable public network access and use private endpoints.",
                    "azure.sql.public",
                    _ev("azure", loc, rid),
                    "medium",
                )
            )
        if t == "microsoft.compute/disks" and str(p.get("diskState", "")).lower() == "unattached":
            out.append(
                RawFinding(
                    "cost",
                    "medium",
                    f"Managed disk {r.get('name')} is unattached",
                    "Unattached disks are billed.",
                    "Snapshot if needed, then delete it.",
                    "azure.disk.unattached",
                    _ev("azure", loc, rid),
                    "small",
                )
            )
    stats: dict[str, object] = {
        "provider": "azure",
        "unverified": True,
        "subscription": cfg["subscription_id"],
        "inventory": types,
        "resources": len(rows),
        "findings": len(out),
    }
    return out, stats


# ---------------------------------------------------------------- Google Cloud


def gcp_audience(cfg: dict[str, Any]) -> str:
    return (
        f"//iam.googleapis.com/projects/{cfg['project_number']}/locations/global/workloadIdentityPools/"
        f"{cfg['pool_id']}/providers/{cfg['provider_id']}"
    )


def gcp_instructions(settings: Settings, integration_id: uuid.UUID) -> list[str]:
    return [
        "Create a workload identity pool and an OIDC provider with issuer "
        f"{settings.cloud_oidc_issuer or '<ACF_CLOUD_OIDC_ISSUER not configured>'}, allowed audience = the provider's "
        "full resource name, attribute mapping google.subject=assertion.sub.",
        "Create a service account and grant it roles/viewer and roles/cloudasset.viewer on the project.",
        "On the service account grant roles/iam.workloadIdentityUser to principal://iam.googleapis.com/projects/"
        f"<PROJECT_NUMBER>/locations/global/workloadIdentityPools/<POOL>/subject/{subject(integration_id)}.",
        "Enable the Cloud Asset API, enter project id/number, pool, provider and service account here; Verify.",
    ]


async def _gcp_token(settings: Settings, cfg: dict[str, Any], integration_id: uuid.UUID) -> str:
    aud = gcp_audience(cfg)
    async with _client() as c:
        r = await c.post(
            GCP_STS,
            json={
                "grantType": "urn:ietf:params:oauth:grant-type:token-exchange",
                "audience": aud,
                "scope": "https://www.googleapis.com/auth/cloud-platform",
                "requestedTokenType": "urn:ietf:params:oauth:token-type:access_token",
                "subjectTokenType": "urn:ietf:params:oauth:token-type:jwt",
                "subjectToken": assertion(settings, "https:" + aud, subject(integration_id)),
            },
        )
        if r.status_code != 200:
            raise FederationError(f"GCP token exchange failed (HTTP {r.status_code})")
        federated = r.json()["access_token"]
        r = await c.post(
            f"{GCP_IAMCRED}/projects/-/serviceAccounts/{cfg['service_account_email']}:generateAccessToken",
            json={"scope": ["https://www.googleapis.com/auth/cloud-platform"], "lifetime": "900s"},
            headers={"Authorization": f"Bearer {federated}"},
        )
    if r.status_code != 200:
        raise FederationError(f"GCP service account impersonation failed (HTTP {r.status_code})")
    return str(r.json()["accessToken"])


async def _gcp_assets(token: str, project: str, limit_pages: int = 20) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    params: dict[str, Any] = {"pageSize": 500}
    async with _client() as c:
        for _ in range(limit_pages):
            r = await c.get(
                f"{GCP_ASSET}/projects/{project}:searchAllResources",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            if r.status_code != 200:
                raise FederationError(f"Cloud Asset Inventory search failed (HTTP {r.status_code})")
            data = r.json()
            out += data.get("results", [])
            if not data.get("nextPageToken"):
                break
            params["pageToken"] = data["nextPageToken"]
    return out


async def gcp_verify(settings: Settings, cfg: dict[str, Any], integration_id: uuid.UUID) -> None:
    token = await _gcp_token(settings, cfg, integration_id)
    await _gcp_assets(token, cfg["project_id"], limit_pages=1)


async def gcp_scan(
    settings: Settings, cfg: dict[str, Any], integration_id: uuid.UUID
) -> tuple[list[RawFinding], dict[str, object]]:
    token = await _gcp_token(settings, cfg, integration_id)
    assets = await _gcp_assets(token, cfg["project_id"])
    out: list[RawFinding] = []
    types: dict[str, int] = {}
    for a in assets:
        t = str(a.get("assetType", ""))
        types[t] = types.get(t, 0) + 1
        attrs = a.get("additionalAttributes") or {}
        loc, name = str(a.get("location", "")), str(a.get("name", ""))
        if t == "compute.googleapis.com/Instance" and attrs.get("externalIPs"):
            out.append(
                RawFinding(
                    "security",
                    "low",
                    f"VM {a.get('displayName')} has an external IP",
                    "Instances reachable from the internet widen the attack surface.",
                    "Use internal IPs with Cloud NAT / IAP TCP forwarding.",
                    "gcp.compute.external_ip",
                    _ev("gcp", loc, name),
                    "small",
                )
            )
        if t == "compute.googleapis.com/Disk" and str(a.get("state", "")).upper() == "READY" and not attrs.get("users"):
            out.append(
                RawFinding(
                    "cost",
                    "medium",
                    f"Disk {a.get('displayName')} is not attached",
                    "Unattached persistent disks are billed.",
                    "Snapshot if needed, then delete it.",
                    "gcp.disk.unattached",
                    _ev("gcp", loc, name),
                    "small",
                )
            )
    stats: dict[str, object] = {
        "provider": "gcp",
        "unverified": True,
        "project": cfg["project_id"],
        "inventory": types,
        "resources": len(assets),
        "findings": len(out),
    }
    return out, stats
