"""Jira and Linear connectors: OAuth install, sealed tokens, refresh rotation, findings → tickets."""

import json
import uuid
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from acf.config import get_settings
from acf.domains.integrations import secrets_box, trackers
from tests.test_rbac import _invite
from tests.test_review_analyzers import SAMPLE, make_zip
from tests.test_reviews_api import setup_project, wait_review

SITE = {"name": "acme", "url": "https://acme.atlassian.net", "scopes": ["write:jira-work"]}
TEAM = {"id": "team-1", "key": "ENG", "name": "Engineering"}


class Fake:
    """Records every request; answers like Atlassian / Linear documented APIs (never contacted)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object]] = []
        self.issue_seq = 0
        self.site = {**SITE, "id": f"cloud-{uuid.uuid4().hex[:8]}"}
        self.sites = [self.site]
        self.issue_types: list[dict] = [
            {"id": "10001", "name": "Task", "subtask": False},
            {"id": "10002", "name": "Bug", "subtask": False},
            {"id": "10003", "name": "Sub-task", "subtask": True},
        ]
        self.lin_org = f"lin-org-{uuid.uuid4().hex[:8]}"

    def __call__(self, req: httpx.Request) -> httpx.Response:
        host, path = req.url.host, req.url.path
        body: object = None
        if req.content:
            ct = req.headers.get("content-type", "")
            body = json.loads(req.content) if "json" in ct else parse_qs(req.content.decode())
        self.calls.append((host, path, body))
        auth = req.headers.get("authorization", "")
        if host == "auth.atlassian.com" and path == "/oauth/token":
            assert isinstance(body, dict) and body["client_secret"] == "jira-secret"
            if body["grant_type"] == "authorization_code":
                exp = 1 if body["code"] == "expiring" else 3600
                return httpx.Response(
                    200, json={"access_token": "jira-at-1", "refresh_token": "jira-rt-1", "expires_in": exp}
                )
            if body["grant_type"] == "refresh_token" and body["refresh_token"] == "jira-rt-1":
                return httpx.Response(
                    200, json={"access_token": "jira-at-2", "refresh_token": "jira-rt-2", "expires_in": 3600}
                )
            return httpx.Response(403, json={"error": "invalid_grant"})
        if host == "api.atlassian.com":
            if not auth.startswith("Bearer jira-at-"):
                return httpx.Response(401, json={})
            if path == "/oauth/token/accessible-resources":
                return httpx.Response(200, json=self.sites)
            site_paths = {f"/ex/jira/{x['id']}/rest/api/3" for x in self.sites}
            base, _, rest = path.partition("/rest/api/3")
            if base + "/rest/api/3" not in site_paths:
                return httpx.Response(404, json={})
            if rest == "/project/search":
                return httpx.Response(200, json={"values": [{"key": "SHOP", "name": "Shop"}], "isLast": True})
            if rest == "/issue/createmeta/SHOP/issuetypes":
                n = len(self.issue_types)
                return httpx.Response(200, json={"issueTypes": self.issue_types, "startAt": 0, "total": n})
            if rest.startswith("/issue/createmeta/"):
                return httpx.Response(404, json={"errorMessages": ["No project"]})
            if rest == "/issue" and req.method == "POST":
                self.issue_seq += 1
                return httpx.Response(201, json={"id": "1000", "key": f"SHOP-{self.issue_seq}", "self": "x"})
        if host == "api.linear.app" and path == "/oauth/token":
            assert isinstance(body, dict) and body["client_secret"] == ["linear-secret"]
            return httpx.Response(200, json={"access_token": "lin-at-1", "token_type": "Bearer", "scope": "read,write"})
        if host == "api.linear.app" and path == "/graphql":
            if auth != "Bearer lin-at-1":
                return httpx.Response(401, json={})
            q = body["query"]  # type: ignore[index]
            if "organization" in q:
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "viewer": {"id": "u1", "name": "Ann"},
                            "organization": {"id": self.lin_org, "name": "Acme", "urlKey": "acme"},
                        }
                    },
                )
            if "teams" in q:
                return httpx.Response(200, json={"data": {"teams": {"nodes": [TEAM]}}})
            if "issueCreate" in q:
                self.issue_seq += 1
                ident = f"ENG-{self.issue_seq}"
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "issueCreate": {
                                "success": True,
                                "issue": {
                                    "id": "i1",
                                    "identifier": ident,
                                    "url": f"https://linear.app/acme/issue/{ident}",
                                },
                            }
                        }
                    },
                )
        return httpx.Response(404, json={})

    def issue_posts(self) -> list[object]:
        return [
            b
            for h, p, b in self.calls
            if p.endswith("/issue") or (isinstance(b, dict) and "issueCreate" in str(b.get("query", "")))
        ]


@pytest.fixture
def fake():
    s = get_settings()
    saved = (s.jira_client_id, s.jira_client_secret, s.linear_client_id, s.linear_client_secret, s.encryption_key)
    s.jira_client_id, s.jira_client_secret = "jira-client", SecretStr("jira-secret")
    s.linear_client_id, s.linear_client_secret = "linear-client", SecretStr("linear-secret")
    s.encryption_key = SecretStr(Fernet.generate_key().decode())
    f = Fake()
    trackers.transport = httpx.MockTransport(f)
    yield f
    s.jira_client_id, s.jira_client_secret, s.linear_client_id, s.linear_client_secret, s.encryption_key = saved
    trackers.transport = None


async def connect(client, u, provider: str, code: str = "ok") -> dict:
    url = (await client.get(f"/api/v1/integrations/{provider}/install", headers=u.h())).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    r = await client.get(f"/api/v1/integrations/{provider}/callback?code={code}&state={state}")
    assert r.status_code == 303 and f"connected={provider}" in r.headers["location"], r.headers.get("location")
    rows = (await client.get("/api/v1/integrations", headers=u.h())).json()
    return next(i for i in rows if i["provider"] == provider)


async def reviewed(client, u) -> tuple[str, list[dict]]:
    pid = await setup_project(u)
    up = await client.post(
        f"/api/v1/projects/{pid}/sources/archive",
        headers=u.h(),
        files={"file": ("shop.zip", make_zip(SAMPLE), "application/zip")},
    )
    assert up.status_code == 201, up.text
    rv = (await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=u.h())).json()
    rv = await wait_review(u, rv["id"])
    return rv["id"], (await client.get(f"/api/v1/reviews/{rv['id']}/findings", headers=u.h())).json()


async def test_not_configured_is_explicit(client, make_user):
    u = await make_user("tkn")
    await u.create_org()
    cat = {c["key"]: c for c in (await client.get("/api/v1/integrations/catalogue", headers=u.h())).json()}
    assert cat["jira"]["status"] == cat["linear"]["status"] == "needs_platform_setup"
    for p in ("jira", "linear"):
        r = await client.get(f"/api/v1/integrations/{p}/install", headers=u.h())
        assert r.status_code == 409 and r.json()["code"] == f"{p}_not_configured"


def test_secrets_box_roundtrip_and_wrong_key():
    s = get_settings().model_copy(update={"encryption_key": SecretStr(Fernet.generate_key().decode())})
    sealed = secrets_box.seal(s, {"access_token": "plain-token"})
    assert sealed.startswith("enc:v1:") and "plain-token" not in sealed
    assert secrets_box.open_sealed(s, sealed) == {"access_token": "plain-token"}
    other = s.model_copy(update={"encryption_key": SecretStr(Fernet.generate_key().decode())})
    with pytest.raises(secrets_box.SecretsBoxError):
        secrets_box.open_sealed(other, sealed)
    with pytest.raises(secrets_box.SecretsBoxError):
        secrets_box.open_sealed(s, "plain-token")


async def test_jira_install_encrypts_tokens_and_creates_ticket_once(client, make_user, fake, owner_db):
    u = await make_user("jira")
    review_id, findings = await reviewed(client, u)
    cat = {c["key"]: c for c in (await client.get("/api/v1/integrations/catalogue", headers=u.h())).json()}
    assert cat["jira"]["status"] == "available"
    url = (await client.get("/api/v1/integrations/jira/install", headers=u.h())).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert url.startswith(trackers.JIRA_AUTHORIZE) and q["audience"] == ["api.atlassian.com"]
    assert "offline_access" in q["scope"][0] and q["redirect_uri"][0].endswith("/api/v1/integrations/jira/callback")

    integ = await connect(client, u, "jira")
    assert integ["external_id"] == fake.site["id"] and integ["display_name"] == "acme"
    assert "credential_ref" not in integ
    stored = await owner_db.fetchval("SELECT credential_ref FROM integrations WHERE id = $1", uuid.UUID(integ["id"]))
    assert stored.startswith("enc:v1:") and "jira-at-1" not in stored and "jira-rt-1" not in stored
    assert secrets_box.open_sealed(get_settings(), stored)["refresh_token"] == "jira-rt-1"

    targets = (await client.get(f"/api/v1/integrations/{integ['id']}/targets", headers=u.h())).json()
    assert targets == [{"id": "SHOP", "key": "SHOP", "name": "Shop"}]

    f = findings[0]
    missing = await client.post(
        f"/api/v1/findings/{f['id']}/ticket", headers=u.h(), json={"integration_id": integ["id"]}
    )
    assert missing.status_code == 422 and missing.json()["code"] == "target_required"
    body = {"integration_id": integ["id"], "project_key": "SHOP"}
    r = await client.post(f"/api/v1/findings/{f['id']}/ticket", headers=u.h(), json=body)
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["external_key"] == "SHOP-1" and t["url"] == "https://acme.atlassian.net/browse/SHOP-1" and t["created"]

    (payload,) = fake.issue_posts()
    fields = payload["fields"]  # type: ignore[index]
    assert fields["project"] == {"key": "SHOP"} and fields["summary"] == f["title"]
    assert fields["issuetype"] == {"id": "10001"}  # Task by default
    assert f"severity-{f['severity']}" in fields["labels"] and "acf-finding" in fields["labels"]
    doc = json.dumps(fields["description"])
    assert fields["description"]["type"] == "doc" and fields["description"]["version"] == 1
    assert f"/app/reviews/detail/?id={review_id}" in doc and "bulletList" in doc  # report link + evidence

    again = await client.post(f"/api/v1/findings/{f['id']}/ticket", headers=u.h(), json=body)
    assert again.status_code == 200 and again.json()["id"] == t["id"] and not again.json()["created"]
    assert len(fake.issue_posts()) == 1  # idempotent: no second issue at Jira

    listed = (await client.get(f"/api/v1/reviews/{review_id}/tickets", headers=u.h())).json()
    assert [x["external_key"] for x in listed] == ["SHOP-1"]
    audit = (await client.get("/api/v1/audit-events", headers=u.h())).json()["items"]
    created = [e for e in audit if e["action"] == "finding.ticket_created"]
    assert len(created) == 1 and created[0]["details"]["key"] == "SHOP-1"
    assert any(e["action"] == "integration.connected" for e in audit)
    all_details = json.dumps(audit)
    assert "jira-at-1" not in all_details and "jira-rt-1" not in all_details


async def test_jira_refresh_token_rotates_and_persists(client, make_user, fake, owner_db):
    u = await make_user("jrf")
    await u.create_org()
    integ = await connect(client, u, "jira", code="expiring")  # access token expires within the skew
    r = await client.get(f"/api/v1/integrations/{integ['id']}/targets", headers=u.h())
    assert r.status_code == 200, r.text
    refreshes = [b for h, p, b in fake.calls if p == "/oauth/token" and b["grant_type"] == "refresh_token"]
    assert len(refreshes) == 1 and refreshes[0]["refresh_token"] == "jira-rt-1"
    stored = await owner_db.fetchval("SELECT credential_ref FROM integrations WHERE id = $1", uuid.UUID(integ["id"]))
    bundle = secrets_box.open_sealed(get_settings(), stored)
    assert bundle["access_token"] == "jira-at-2" and bundle["refresh_token"] == "jira-rt-2"
    assert "jira-rt-2" not in stored
    await client.get(f"/api/v1/integrations/{integ['id']}/targets", headers=u.h())
    assert len([1 for h, p, b in fake.calls if p == "/oauth/token" and b["grant_type"] == "refresh_token"]) == 1


async def test_jira_revoked_refresh_requires_reconnect(client, make_user, fake, owner_db):
    u = await make_user("jrv")
    await u.create_org()
    integ = await connect(client, u, "jira", code="expiring")
    s = get_settings()
    await owner_db.execute(
        "UPDATE integrations SET credential_ref = $1 WHERE id = $2",
        secrets_box.seal(s, {"access_token": "jira-at-1", "refresh_token": "revoked", "expires_at": 1}),
        uuid.UUID(integ["id"]),
    )
    r = await client.get(f"/api/v1/integrations/{integ['id']}/targets", headers=u.h())
    assert r.status_code == 409 and r.json()["code"] == "reauth_required"


async def test_linear_install_and_ticket(client, make_user, fake, owner_db):
    u = await make_user("lin")
    review_id, findings = await reviewed(client, u)
    url = (await client.get("/api/v1/integrations/linear/install", headers=u.h())).json()["url"]
    assert url.startswith(trackers.LINEAR_AUTHORIZE)
    integ = await connect(client, u, "linear")
    assert integ["external_id"] == fake.lin_org and integ["display_name"] == "Acme"
    stored = await owner_db.fetchval("SELECT credential_ref FROM integrations WHERE id = $1", uuid.UUID(integ["id"]))
    assert stored.startswith("enc:v1:") and "lin-at-1" not in stored

    assert (await client.get(f"/api/v1/integrations/{integ['id']}/targets", headers=u.h())).json() == [TEAM]
    f = findings[0]
    jira_style = await client.post(
        f"/api/v1/findings/{f['id']}/ticket", headers=u.h(), json={"integration_id": integ["id"], "project_key": "SHOP"}
    )
    assert jira_style.status_code == 422
    r = await client.post(
        f"/api/v1/findings/{f['id']}/ticket", headers=u.h(), json={"integration_id": integ["id"], "team_id": "team-1"}
    )
    assert r.status_code == 201, r.text
    assert r.json()["url"].startswith("https://linear.app/acme/issue/ENG-")
    (payload,) = fake.issue_posts()
    inp = payload["variables"]["input"]  # type: ignore[index]
    assert inp["teamId"] == "team-1" and inp["title"] == f"[{f['severity']}] {f['title']}"
    assert inp["priority"] == trackers.PRIORITY_LINEAR[f["severity"]]
    assert f"/app/reviews/detail/?id={review_id}" in inp["description"] and "**Evidence**" in inp["description"]


async def test_read_only_cannot_create_tickets(client, make_user, fake):
    owner, viewer = await make_user("tko"), await make_user("tkv")
    _, findings = await reviewed(client, owner)
    integ = await connect(client, owner, "jira")
    await _invite(client, owner, viewer, "read_only")
    r = await client.post(
        f"/api/v1/findings/{findings[0]['id']}/ticket",
        headers=viewer.h(),
        json={"integration_id": integ["id"], "project_key": "SHOP"},
    )
    assert r.status_code == 403 and r.json()["permission"] == "pr:review"
    assert (await client.get("/api/v1/integrations/jira/install", headers=viewer.h())).status_code == 403
    assert fake.issue_posts() == []


async def test_tickets_are_tenant_isolated(client, make_user, fake, app_db):
    a, b = await make_user("tka"), await make_user("tkb")
    review_id, findings = await reviewed(client, a)
    integ = await connect(client, a, "jira")
    r = await client.post(
        f"/api/v1/findings/{findings[0]['id']}/ticket",
        headers=a.h(),
        json={"integration_id": integ["id"], "project_key": "SHOP"},
    )
    assert r.status_code == 201
    await b.create_org()
    body = {"integration_id": integ["id"], "project_key": "SHOP"}
    assert (
        await client.post(f"/api/v1/findings/{findings[0]['id']}/ticket", headers=b.h(), json=body)
    ).status_code == 404
    assert (await client.get(f"/api/v1/reviews/{review_id}/tickets", headers=b.h())).status_code == 404
    assert (await client.get(f"/api/v1/integrations/{integ['id']}/targets", headers=b.h())).status_code == 404
    # The same Jira site cannot be attached to a second organization.
    url = (await client.get("/api/v1/integrations/jira/install", headers=b.h())).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    stolen = await client.get(f"/api/v1/integrations/jira/callback?code=ok&state={state}")
    assert "error=already_connected" in stolen.headers["location"]
    async with app_db.transaction():
        assert await app_db.fetchval("SELECT count(*) FROM finding_tickets") == 0  # no tenant bound
        await app_db.execute("SELECT set_config('app.org_id', $1, true)", b.org)
        assert await app_db.fetchval("SELECT count(*) FROM finding_tickets") == 0
    async with app_db.transaction():
        await app_db.execute("SELECT set_config('app.org_id', $1, true)", a.org)
        assert await app_db.fetchval("SELECT count(*) FROM finding_tickets") == 1


async def test_state_is_bound_to_provider(client, make_user, fake):
    u = await make_user("tks")
    await u.create_org()
    url = (await client.get("/api/v1/integrations/linear/install", headers=u.h())).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    r = await client.get(f"/api/v1/integrations/jira/callback?code=ok&state={state}")
    assert "error=invalid_state" in r.headers["location"]
    denied = await client.get(f"/api/v1/integrations/linear/callback?error=access_denied&state={state}")
    assert "error=access_denied" in denied.headers["location"]


async def test_jira_one_integration_per_site_sharing_one_grant(client, make_user, fake, owner_db):
    u = await make_user("jms")
    await u.create_org()
    site2 = {"id": f"cloud-{uuid.uuid4().hex[:8]}", "name": "acme-eu", "url": "https://acme-eu.atlassian.net"}
    fake.sites = [fake.site, site2]
    await connect(client, u, "jira", code="expiring")
    rows = [i for i in (await client.get("/api/v1/integrations", headers=u.h())).json() if i["provider"] == "jira"]
    assert sorted(i["external_id"] for i in rows) == sorted([fake.site["id"], site2["id"]])
    db = await owner_db.fetch(
        "SELECT id, credential_ref, config->>'grant_id' AS g FROM integrations WHERE organization_id = $1",
        uuid.UUID(u.org),
    )
    assert len(db) == 2 and db[0]["g"] and db[0]["g"] == db[1]["g"]
    audit = (await client.get("/api/v1/audit-events", headers=u.h())).json()["items"]
    assert len([e for e in audit if e["action"] == "integration.connected"]) == 2

    # Refreshing through one site rotates the shared grant for every site.
    eu = next(i for i in rows if i["external_id"] == site2["id"])
    assert (await client.get(f"/api/v1/integrations/{eu['id']}/targets", headers=u.h())).status_code == 200
    s = get_settings()
    for r in await owner_db.fetch(
        "SELECT credential_ref FROM integrations WHERE organization_id = $1", uuid.UUID(u.org)
    ):
        assert secrets_box.open_sealed(s, r["credential_ref"])["refresh_token"] == "jira-rt-2"
    us = next(i for i in rows if i["external_id"] == fake.site["id"])
    assert (await client.get(f"/api/v1/integrations/{us['id']}/targets", headers=u.h())).status_code == 200
    refreshes = [b for h, p, b in fake.calls if p == "/oauth/token" and b["grant_type"] == "refresh_token"]
    assert len(refreshes) == 1  # the second site did not reuse the rotated-out refresh token

    # Reconnecting does not duplicate sites.
    await connect(client, u, "jira")
    rows2 = [i for i in (await client.get("/api/v1/integrations", headers=u.h())).json() if i["provider"] == "jira"]
    assert len(rows2) == 2


async def test_jira_issue_types_and_selection(client, make_user, fake):
    u = await make_user("jit")
    _, findings = await reviewed(client, u)
    integ = await connect(client, u, "jira")
    base = f"/api/v1/integrations/{integ['id']}/targets"
    types = (await client.get(f"{base}/SHOP/issue-types", headers=u.h())).json()
    assert types == [{"id": "10001", "name": "Task"}, {"id": "10002", "name": "Bug"}]  # no sub-tasks
    assert (await client.get(f"{base}/nope/issue-types", headers=u.h())).status_code == 422
    missing = await client.get(f"{base}/GONE/issue-types", headers=u.h())
    assert missing.status_code == 502 and "GONE" in missing.json()["detail"]

    def body(**extra):
        return {"integration_id": integ["id"], "project_key": "SHOP", **extra}

    bad = await client.post(f"/api/v1/findings/{findings[0]['id']}/ticket", headers=u.h(), json=body(issue_type="Epic"))
    assert bad.status_code == 422 and bad.json()["code"] == "unknown_issue_type"
    assert fake.issue_posts() == []
    ok = await client.post(f"/api/v1/findings/{findings[0]['id']}/ticket", headers=u.h(), json=body(issue_type="bug"))
    assert ok.status_code == 201, ok.text
    assert fake.issue_posts()[-1]["fields"]["issuetype"] == {"id": "10002"}  # type: ignore[index]

    fake.issue_types = fake.issue_types[1:]  # no Task: fall back to Bug
    r = await client.post(f"/api/v1/findings/{findings[1]['id']}/ticket", headers=u.h(), json=body())
    assert r.status_code == 201 and fake.issue_posts()[-1]["fields"]["issuetype"] == {"id": "10002"}  # type: ignore[index]
    fake.issue_types = [{"id": "10009", "name": "Story", "subtask": False}]  # neither: first available
    r = await client.post(f"/api/v1/findings/{findings[2]['id']}/ticket", headers=u.h(), json=body())
    assert r.status_code == 201 and fake.issue_posts()[-1]["fields"]["issuetype"] == {"id": "10009"}  # type: ignore[index]
    audit = (await client.get("/api/v1/audit-events", headers=u.h())).json()["items"]
    assert {e["details"].get("issue_type") for e in audit if e["action"] == "finding.ticket_created"} == {
        "Bug",
        "Story",
    }


async def test_jira_reconnect_without_site_flags_needs_reconnect(client, make_user, fake):
    u = await make_user("jnr")
    _, findings = await reviewed(client, u)
    site2 = {"id": f"cloud-{uuid.uuid4().hex[:8]}", "name": "acme-eu", "url": "https://acme-eu.atlassian.net"}
    fake.sites = [fake.site, site2]
    await connect(client, u, "jira")
    fake.sites = [fake.site]  # the new consent no longer includes acme-eu
    await connect(client, u, "jira")
    rows = {i["external_id"]: i for i in (await client.get("/api/v1/integrations", headers=u.h())).json()}
    eu, us = rows[site2["id"]], rows[fake.site["id"]]
    assert us["status"] == "active"
    assert eu["status"] == "needs_reconnect" and eu["config"]["reconnect_reason"] == "site_not_in_consent"
    r = await client.post(
        f"/api/v1/findings/{findings[0]['id']}/ticket",
        headers=u.h(),
        json={"integration_id": eu["id"], "project_key": "SHOP"},
    )
    assert r.status_code == 409 and r.json()["code"] == "needs_reconnect" and "acme-eu" in r.json()["detail"]
    assert fake.issue_posts() == []
    audit = [e["action"] for e in (await client.get("/api/v1/audit-events", headers=u.h())).json()["items"]]
    assert "integration.needs_reconnect" in audit

    # Granting the site again restores it and clears the reason.
    fake.sites = [fake.site, site2]
    await connect(client, u, "jira")
    eu = next(i for i in (await client.get("/api/v1/integrations", headers=u.h())).json() if i["id"] == eu["id"])
    assert eu["status"] == "active" and "reconnect_reason" not in eu["config"]


async def test_jira_skipped_sites_are_reported_without_other_org(client, make_user, fake):
    a, b = await make_user("jsa"), await make_user("jsb")
    await a.create_org()
    await b.create_org()
    await connect(client, a, "jira")  # acme belongs to A
    own = {"id": f"cloud-{uuid.uuid4().hex[:8]}", "name": "b-site", "url": "https://b-site.atlassian.net"}
    fake.sites = [fake.site, own]
    url = (await client.get("/api/v1/integrations/jira/install", headers=b.h())).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    r = await client.get(f"/api/v1/integrations/jira/callback?code=ok&state={state}")
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["connected"] == ["jira"] and q["skipped"] == ["acme"]
    assert a.org not in r.headers["location"]
    fake.sites = [fake.site]
    url = (await client.get("/api/v1/integrations/jira/install", headers=b.h())).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    r = await client.get(f"/api/v1/integrations/jira/callback?code=ok&state={state}")
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["error"] == ["already_connected"] and q["skipped"] == ["acme"]


def test_pick_issue_type_rules():
    task, bug, story = {"id": "1", "name": "Task"}, {"id": "2", "name": "Bug"}, {"id": "3", "name": "Story"}
    assert trackers.pick_issue_type([story, bug, task], None) == task
    assert trackers.pick_issue_type([story, bug], None) == bug
    assert trackers.pick_issue_type([story], None) == story
    assert trackers.pick_issue_type([story, task], "3") == story
    with pytest.raises(ValueError):
        trackers.pick_issue_type([task], "Epic")
    with pytest.raises(trackers.TrackerError):
        trackers.pick_issue_type([], None)
