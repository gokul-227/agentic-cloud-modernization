"""Ticket trackers: Jira (Atlassian Cloud, OAuth 2.0 3LO) and Linear (OAuth 2).

Tokens are returned to the caller, which seals them with `secrets_box` before storage; this module
never logs or persists them. Ticket content built from findings is untrusted data: it is sent as
plain text/ADF, never interpreted.

Verification status: implemented against the providers' public API documentation and exercised
with mocked transports only; not yet verified against live Atlassian/Linear tenants."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlencode

import httpx

from acf.config import Settings

# Tests inject an httpx.MockTransport here; production uses the network.
transport: httpx.AsyncBaseTransport | None = None

Provider = Literal["jira", "linear"]
PROVIDERS: tuple[Provider, ...] = ("jira", "linear")

JIRA_AUTHORIZE = "https://auth.atlassian.com/authorize"
JIRA_GRANT_URL = "https://auth.atlassian.com/oauth/token"
JIRA_RESOURCES = "https://api.atlassian.com/oauth/token/accessible-resources"
JIRA_API = "https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/3"
JIRA_SCOPES = "read:jira-work write:jira-work offline_access"

LINEAR_AUTHORIZE = "https://linear.app/oauth/authorize"
LINEAR_GRANT_URL = "https://api.linear.app/oauth/token"
LINEAR_GRAPHQL = "https://api.linear.app/graphql"
LINEAR_SCOPES = "read,write"

# Refresh a little before expiry so a request never starts with a token about to lapse.
EXPIRY_SKEW = 60


class TrackerError(RuntimeError):
    """The provider rejected a request or returned something unusable (message is safe to show)."""


class ReauthRequired(TrackerError):
    """The stored grant is no longer valid; the organization must reconnect."""


def configured(settings: Settings, provider: Provider) -> bool:
    if settings.encryption_key is None:
        return False
    if provider == "jira":
        return bool(settings.jira_client_id and settings.jira_client_secret)
    return bool(settings.linear_client_id and settings.linear_client_secret)


def redirect_uri(settings: Settings, provider: Provider) -> str:
    return f"{settings.public_api_url.rstrip('/')}/api/v1/integrations/{provider}/callback"


def _client(token: str | None = None) -> httpx.AsyncClient:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.AsyncClient(headers=headers, timeout=30, transport=transport, follow_redirects=False)


def _creds(settings: Settings, provider: Provider) -> tuple[str, str]:
    cid = settings.jira_client_id if provider == "jira" else settings.linear_client_id
    secret = settings.jira_client_secret if provider == "jira" else settings.linear_client_secret
    if not cid or secret is None:
        raise TrackerError(f"{provider} OAuth app is not registered")
    return cid, secret.get_secret_value()


def authorize_url(settings: Settings, provider: Provider, state: str) -> str:
    cid, _ = _creds(settings, provider)
    if provider == "jira":
        q = {
            "audience": "api.atlassian.com",
            "client_id": cid,
            "scope": JIRA_SCOPES,
            "redirect_uri": redirect_uri(settings, provider),
            "state": state,
            "response_type": "code",
            "prompt": "consent",
        }
        return f"{JIRA_AUTHORIZE}?{urlencode(q)}"
    q = {
        "client_id": cid,
        "redirect_uri": redirect_uri(settings, provider),
        "response_type": "code",
        "scope": LINEAR_SCOPES,
        "state": state,
        "prompt": "consent",
    }
    return f"{LINEAR_AUTHORIZE}?{urlencode(q)}"


def _token_bundle(data: dict[str, Any], previous_refresh: str | None = None) -> dict[str, Any]:
    if not data.get("access_token"):
        raise TrackerError("token response did not include an access token")
    bundle: dict[str, Any] = {"access_token": data["access_token"]}
    refresh = data.get("refresh_token") or previous_refresh
    if refresh:
        bundle["refresh_token"] = refresh
    if data.get("expires_in"):
        bundle["expires_at"] = int(time.time()) + int(data["expires_in"])
    return bundle


async def _token_request(settings: Settings, provider: Provider, grant: dict[str, str]) -> dict[str, Any]:
    cid, secret = _creds(settings, provider)
    body = {"client_id": cid, "client_secret": secret, **grant}
    async with _client() as c:
        if provider == "jira":
            r = await c.post(JIRA_GRANT_URL, json=body)
        else:
            r = await c.post(LINEAR_GRANT_URL, data=body)
    if r.status_code in (400, 401, 403):
        raise ReauthRequired(f"{provider} rejected the authorization grant")
    r.raise_for_status()
    return r.json()


async def exchange_code(settings: Settings, provider: Provider, code: str) -> dict[str, Any]:
    data = await _token_request(
        settings,
        provider,
        {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(settings, provider)},
    )
    return _token_bundle(data)


def needs_refresh(bundle: dict[str, Any]) -> bool:
    exp = bundle.get("expires_at")
    return bool(exp and bundle.get("refresh_token") and int(exp) - EXPIRY_SKEW <= time.time())


async def refresh(settings: Settings, provider: Provider, bundle: dict[str, Any]) -> dict[str, Any]:
    """Exchange the refresh token. Atlassian rotates refresh tokens: the new one replaces the old."""
    if not bundle.get("refresh_token"):
        raise ReauthRequired(f"{provider} access expired and no refresh token is stored")
    data = await _token_request(
        settings, provider, {"grant_type": "refresh_token", "refresh_token": bundle["refresh_token"]}
    )
    return _token_bundle(data, previous_refresh=bundle["refresh_token"])


# ---- Account discovery (install callback)


@dataclass(frozen=True)
class Account:
    external_id: str
    display_name: str
    config: dict[str, Any]


async def accounts(provider: Provider, token: str) -> list[Account]:
    """Every account the grant reaches. Jira: one per accessible site (owner decision: one connection
    per Jira site, all sharing the same OAuth grant). Linear: the workspace of the grant."""
    if provider == "jira":
        async with _client(token) as c:
            r = await c.get(JIRA_RESOURCES)
        r.raise_for_status()
        sites = [s for s in r.json() if isinstance(s, dict) and s.get("id")]
        if not sites:
            raise TrackerError("the Atlassian grant gives access to no Jira site")
        seen: dict[str, Account] = {}
        for s in sites:
            sid = str(s["id"])
            seen.setdefault(sid, Account(sid, str(s.get("name") or s.get("url") or sid), {"site_url": s.get("url")}))
        return list(seen.values())
    data = await _graphql(token, "query { viewer { id name } organization { id name urlKey } }")
    org = data.get("organization") or {}
    if not org.get("id"):
        raise TrackerError("Linear did not return an organization")
    return [Account(str(org["id"]), str(org.get("name") or org["id"]), {"url_key": org.get("urlKey")})]


async def _graphql(token: str, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    async with _client(token) as c:
        r = await c.post(LINEAR_GRAPHQL, json={"query": query, "variables": variables or {}})
    if r.status_code == 401:
        raise ReauthRequired("linear rejected the access token")
    r.raise_for_status()
    body = r.json()
    if body.get("errors"):
        raise TrackerError("Linear request failed: " + "; ".join(str(e.get("message"))[:200] for e in body["errors"]))
    return body.get("data") or {}


# ---- Targets (projects / teams)


async def targets(provider: Provider, token: str, external_id: str) -> list[dict[str, str]]:
    if provider == "jira":
        out: list[dict[str, str]] = []
        async with _client(token) as c:
            for start in range(0, 1000, 50):
                r = await c.get(
                    JIRA_API.format(cloud_id=external_id) + "/project/search",
                    params={"startAt": start, "maxResults": 50, "orderBy": "name"},
                )
                if r.status_code == 401:
                    raise ReauthRequired("jira rejected the access token")
                r.raise_for_status()
                page = r.json()
                out += [{"id": p["key"], "key": p["key"], "name": p.get("name", p["key"])} for p in page["values"]]
                if page.get("isLast", True):
                    break
        return out
    data = await _graphql(token, "query { teams(first: 250) { nodes { id key name } } }")
    return [{"id": t["id"], "key": t.get("key", ""), "name": t.get("name", "")} for t in data["teams"]["nodes"]]


async def issue_types(token: str, cloud_id: str, project_key: str) -> list[dict[str, str]]:
    """Issue types a Jira project accepts for new issues (sub-tasks excluded: they need a parent)."""
    out: list[dict[str, str]] = []
    async with _client(token) as c:
        for start in range(0, 500, 50):
            r = await c.get(
                JIRA_API.format(cloud_id=cloud_id) + f"/issue/createmeta/{project_key}/issuetypes",
                params={"startAt": start, "maxResults": 50},
            )
            if r.status_code == 401:
                raise ReauthRequired("jira rejected the access token")
            if r.status_code == 404:
                raise TrackerError(f"Jira project {project_key} was not found or is not visible")
            r.raise_for_status()
            page = r.json()
            items = page.get("issueTypes", page.get("values")) or []
            out += [
                {"id": str(t["id"]), "name": str(t.get("name") or t["id"])}
                for t in items
                if t.get("id") and not t.get("subtask")
            ]
            total = page.get("total")
            if not items or (isinstance(total, int) and start + len(items) >= total) or page.get("isLast", False):
                break
    return out


DEFAULT_ISSUE_TYPES = ("Task", "Bug")


def pick_issue_type(available: list[dict[str, str]], requested: str | None) -> dict[str, str]:
    """The requested type (by name or id, case-insensitive), else Task, else Bug, else the first one."""
    if not available:
        raise TrackerError("the Jira project offers no issue type for new issues")
    by_name = {t["name"].lower(): t for t in available}
    if requested:
        hit = by_name.get(requested.lower()) or next((t for t in available if t["id"] == requested), None)
        if hit is None:
            raise ValueError(requested)
        return hit
    for name in DEFAULT_ISSUE_TYPES:
        if name.lower() in by_name:
            return by_name[name.lower()]
    return available[0]


# ---- Ticket creation

PRIORITY_LINEAR = {"critical": 1, "high": 2, "medium": 3, "low": 4, "info": 0}


@dataclass(frozen=True)
class TicketContent:
    title: str
    severity: str
    area: str
    description: str
    recommendation: str
    evidence: list[str]
    report_url: str


@dataclass(frozen=True)
class Created:
    external_key: str
    url: str


def markdown(t: TicketContent) -> str:
    lines = [
        f"**Severity:** {t.severity} · **Area:** {t.area}",
        "",
        t.description,
        "",
        "**Recommendation**",
        "",
        t.recommendation,
    ]
    if t.evidence:
        lines += ["", "**Evidence**", ""] + [f"- `{e}`" for e in t.evidence]
    lines += ["", f"[View the review report]({t.report_url})"]
    return "\n".join(lines)


def _text(s: str, **marks: Any) -> dict[str, Any]:
    node: dict[str, Any] = {"type": "text", "text": s}
    if marks.get("strong"):
        node["marks"] = [{"type": "strong"}]
    if marks.get("code"):
        node["marks"] = [{"type": "code"}]
    if marks.get("href"):
        node["marks"] = [{"type": "link", "attrs": {"href": marks["href"]}}]
    return node


def _para(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"type": "paragraph", "content": [n for n in nodes if n.get("text")]}


def adf(t: TicketContent) -> dict[str, Any]:
    """Atlassian Document Format body (Jira Cloud REST v3 requires ADF, not markdown)."""
    content: list[dict[str, Any]] = [
        _para(_text("Severity: ", strong=True), _text(t.severity), _text("  Area: ", strong=True), _text(t.area)),
        _para(_text(t.description)),
        {"type": "heading", "attrs": {"level": 3}, "content": [_text("Recommendation")]},
        _para(_text(t.recommendation)),
    ]
    if t.evidence:
        content.append({"type": "heading", "attrs": {"level": 3}, "content": [_text("Evidence")]})
        content.append(
            {
                "type": "bulletList",
                "content": [{"type": "listItem", "content": [_para(_text(e, code=True))]} for e in t.evidence],
            }
        )
    content.append(_para(_text("View the review report", href=t.report_url)))
    return {"type": "doc", "version": 1, "content": [c for c in content if c.get("content")]}


def _label(s: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in s.lower())[:50]


async def create_ticket(
    provider: Provider,
    token: str,
    external_id: str,
    config: dict[str, Any],
    target: str,
    t: TicketContent,
    issue_type_id: str | None = None,
) -> Created:
    if provider == "jira":
        fields = {
            "project": {"key": target},
            "summary": t.title[:250],
            "description": adf(t),
            "issuetype": {"id": issue_type_id} if issue_type_id else {"name": "Task"},
            "labels": ["acf-finding", _label(f"severity-{t.severity}"), _label(f"area-{t.area}")],
        }
        async with _client(token) as c:
            r = await c.post(JIRA_API.format(cloud_id=external_id) + "/issue", json={"fields": fields})
        if r.status_code == 401:
            raise ReauthRequired("jira rejected the access token")
        if r.status_code in (400, 403, 404):
            errs = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            detail = "; ".join([*errs.get("errorMessages", []), *map(str, (errs.get("errors") or {}).values())])
            raise TrackerError(f"Jira refused the issue: {detail[:300] or r.status_code}")
        r.raise_for_status()
        key = str(r.json()["key"])
        site = str(config.get("site_url") or "").rstrip("/")
        return Created(key, f"{site}/browse/{key}" if site else str(r.json().get("self", "")))
    data = await _graphql(
        token,
        "mutation($input: IssueCreateInput!) { issueCreate(input: $input) { success issue { id identifier url } } }",
        {
            "input": {
                "teamId": target,
                "title": f"[{t.severity}] {t.title}"[:255],
                "description": markdown(t),
                "priority": PRIORITY_LINEAR.get(t.severity, 0),
            }
        },
    )
    res = data.get("issueCreate") or {}
    if not res.get("success") or not res.get("issue"):
        raise TrackerError("Linear did not create the issue")
    return Created(str(res["issue"]["identifier"]), str(res["issue"]["url"]))
