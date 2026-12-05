import hashlib
import hmac
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import SecretStr

from acf.config import get_settings
from acf.domains.integrations import github as gh
from tests.test_review_analyzers import SAMPLE, make_zip
from tests.test_reviews_api import setup_project

INSTALL = 4242
REPOS = [{"full_name": "acme/shop", "private": True, "default_branch": "main"}]


def handler(req: httpx.Request) -> httpx.Response:
    p = req.url.path
    if p == f"/app/installations/{INSTALL}":
        assert req.headers["authorization"].startswith("Bearer ey")  # app JWT
        return httpx.Response(200, json={"id": INSTALL, "account": {"login": "acme", "type": "Organization"},
                                         "repository_selection": "selected"})
    if p == f"/app/installations/{INSTALL}/access_tokens":
        return httpx.Response(201, json={"token": "ghs_test"})
    if p == "/installation/repositories":
        assert req.headers["authorization"] == "Bearer ghs_test"
        return httpx.Response(200, json={"repositories": REPOS})
    if p == "/repos/acme/shop/zipball":
        return httpx.Response(200, content=make_zip(SAMPLE))
    return httpx.Response(404, json={})


@pytest.fixture
def github_app():
    s = get_settings()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    saved = (s.github_app_id, s.github_app_slug, s.github_private_key, s.github_webhook_secret)
    s.github_app_id, s.github_app_slug = "123", "acf-test"
    s.github_private_key, s.github_webhook_secret = SecretStr(pem), SecretStr("whsec")
    gh.transport = httpx.MockTransport(handler)
    yield s
    s.github_app_id, s.github_app_slug, s.github_private_key, s.github_webhook_secret = saved
    gh.transport = None


def sign(body: bytes) -> str:
    return "sha256=" + hmac.new(b"whsec", body, hashlib.sha256).hexdigest()


async def connect(client, u):
    url = (await client.get("/api/v1/integrations/github/install", headers=u.h())).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    r = await client.get(f"/api/v1/integrations/github/callback?installation_id={INSTALL}&state={state}")
    assert r.status_code == 303 and "connected=github" in r.headers["location"], r.headers.get("location")
    return (await client.get("/api/v1/integrations", headers=u.h())).json()[0]


async def test_not_configured_is_explicit(client, make_user):
    u = await make_user("ghn")
    await u.create_org()
    r = await client.get("/api/v1/integrations/github/install", headers=u.h())
    assert r.status_code == 409 and r.json()["code"] == "github_not_configured"


async def test_install_repos_snapshot_and_webhooks(client, make_user, github_app):
    u = await make_user("gh")
    pid = await setup_project(u)
    cat = {c["key"]: c for c in (await client.get("/api/v1/integrations/catalogue", headers=u.h())).json()}
    assert cat["github"]["status"] == "available"

    integ = await connect(client, u)
    assert integ["provider"] == "github" and integ["display_name"] == "acme"
    repos = (await client.get(f"/api/v1/integrations/{integ['id']}/repositories", headers=u.h())).json()
    assert repos == REPOS

    src = await client.post(f"/api/v1/projects/{pid}/sources/github", headers=u.h(),
                            json={"integration_id": integ["id"], "repository": "acme/shop"})
    assert src.status_code == 201, src.text
    assert src.json()["kind"] == "github" and src.json()["stats"]["files"] == 4
    other = await client.post(f"/api/v1/projects/{pid}/sources/github", headers=u.h(),
                              json={"integration_id": integ["id"], "repository": "acme/secret"})
    assert other.status_code == 403  # not in the installation's selected repositories

    body = json.dumps({"action": "opened", "installation": {"id": INSTALL}, "repository": {"full_name": "acme/shop"},
                       "pull_request": {"number": 7}}).encode()
    bad = await client.post("/webhooks/github", content=body, headers={"X-GitHub-Event": "pull_request",
                                                                       "X-Hub-Signature-256": "sha256=00"})
    assert bad.status_code == 401
    ok = await client.post("/webhooks/github", content=body, headers={"X-GitHub-Event": "pull_request",
                                                                      "X-Hub-Signature-256": sign(body)})
    assert ok.status_code == 204
    audit = (await client.get("/api/v1/audit-events", headers=u.h())).json()["items"]
    assert any(e["action"] == "github.pull_request" and e["details"]["number"] == 7 for e in audit)

    gone = json.dumps({"action": "deleted", "installation": {"id": INSTALL}}).encode()
    await client.post("/webhooks/github", content=gone, headers={"X-GitHub-Event": "installation",
                                                                 "X-Hub-Signature-256": sign(gone)})
    assert (await client.get("/api/v1/integrations", headers=u.h())).json()[0]["status"] == "revoked"
    blocked = await client.get(f"/api/v1/integrations/{integ['id']}/repositories", headers=u.h())
    assert blocked.status_code == 409
    assert (await client.delete(f"/api/v1/integrations/{integ['id']}", headers=u.h())).status_code == 204


async def test_forged_state_and_other_tenant(client, make_user, github_app):
    a, b = await make_user("gha"), await make_user("ghb")
    await a.create_org()
    await b.create_org()
    r = await client.get(f"/api/v1/integrations/github/callback?installation_id={INSTALL}&state=forged")
    assert "error=invalid_state" in r.headers["location"]
    integ = await connect(client, a)
    url = (await client.get("/api/v1/integrations/github/install", headers=b.h())).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    stolen = await client.get(f"/api/v1/integrations/github/callback?installation_id={INSTALL}&state={state}")
    assert "error=already_connected" in stolen.headers["location"]  # one installation, one organization
    hidden = await client.get(f"/api/v1/integrations/{integ['id']}/repositories", headers=b.h())
    assert hidden.status_code == 404
