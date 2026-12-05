import asyncio
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from acf.config import get_settings
from acf.domains.integrations import github as gh
from acf.domains.integrations import secrets_box
from acf.domains.integrations import slack as sl
from acf.domains.integrations.slack_bot import parse
from tests.test_reviews_api import setup_project, wait_review

TEAMS = {"code-a": ("T0AAAAAAA", "Acme"), "code-b": ("T0BBBBBBB", "Beta"), "code-c": ("T0CCCCCCC", "Corp")}
SIGNING = "slack-signing-test"


class FakeSlack:
    def __init__(self) -> None:
        self.posted: list[dict] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/oauth.v2.access":
            form = parse_qs(req.content.decode())
            assert form["client_secret"] == ["cs-test"]
            code = form["code"][0]
            # "code-T…" connects a workspace with that team id (lets each test use its own workspace)
            team = TEAMS.get(code) or ((code[5:], code[5:]) if code.startswith("code-T") else None)
            if not team:
                return httpx.Response(200, json={"ok": False, "error": "invalid_code"})
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "access_token": f"xoxb-{team[0]}",
                    "token_type": "bot",
                    "bot_user_id": "UBOT",
                    "app_id": "A1",
                    "scope": ",".join(sl.BOT_SCOPES),
                    "team": {"id": team[0], "name": team[1]},
                },
            )
        if req.url.path == "/api/chat.postMessage":
            self.posted.append({"auth": req.headers["authorization"], **json.loads(req.content)})
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"ok": False})


@pytest.fixture
def slack_app():
    s = get_settings()
    saved = (s.slack_client_id, s.slack_client_secret, s.slack_signing_secret, s.encryption_key)
    s.slack_client_id, s.slack_client_secret = "cid", SecretStr("cs-test")
    s.slack_signing_secret, s.encryption_key = SecretStr(SIGNING), SecretStr(Fernet.generate_key().decode())
    fake = FakeSlack()
    sl.transport = httpx.MockTransport(fake)
    yield fake
    s.slack_client_id, s.slack_client_secret, s.slack_signing_secret, s.encryption_key = saved
    sl.transport = None


def signed(body: bytes, ts: int | None = None, secret: str = SIGNING) -> dict[str, str]:
    t = str(ts if ts is not None else int(time.time()))
    sig = "v0=" + hmac.new(secret.encode(), f"v0:{t}:".encode() + body, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": t, "X-Slack-Signature": sig, "Content-Type": "application/json"}


async def connect(client, u, code="code-a"):
    url = (await client.get("/api/v1/integrations/slack/install", headers=u.h())).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert set(q["scope"][0].split(",")) == {"app_mentions:read", "chat:write", "commands", "im:history", "im:write"}
    r = await client.get(f"/api/v1/integrations/slack/callback?code={code}&state={q['state'][0]}")
    return r.headers["location"]


async def link_user(client, u, slack_app, slack_user="U1", team="T0AAAAAAA"):
    """Ask the bot for something while unlinked, take the one-time link from the DM and confirm it."""
    await say(client, "projects", team=team, etype="message", channel_type="im", user=slack_user)
    dm = slack_app.posted[-1]
    assert dm["channel"] == slack_user and "/app/link-slack/?token=" in dm["text"]
    token = parse_qs(urlparse(dm["text"].split("<", 1)[1].split("|", 1)[0]).query)["token"][0]
    r = await client.post("/api/v1/integrations/slack/link", headers=u.h(), json={"token": token})
    assert r.status_code == 200, r.text
    return token


async def say(client, text, team="T0AAAAAAA", etype="app_mention", **extra):
    event = {"type": etype, "text": text, "user": "U1", "channel": "C0CHANNEL1", "ts": "1.1", **extra}
    body = json.dumps({"type": "event_callback", "team_id": team, "event": event}).encode()
    r = await client.post("/webhooks/slack/events", content=body, headers=signed(body))
    assert r.status_code == 200, r.text


def test_signature_and_parsing():
    s = get_settings()
    saved = s.slack_signing_secret
    s.slack_signing_secret = SecretStr(SIGNING)
    try:
        body, now = b'{"a":1}', 1_700_000_000
        h = signed(body, now)
        ts, sig = h["X-Slack-Request-Timestamp"], h["X-Slack-Signature"]
        assert sl.verify_signature(s, body, ts, sig, now=now + 10)
        assert not sl.verify_signature(s, body + b" ", ts, sig, now=now)  # tampered
        assert not sl.verify_signature(s, body, ts, sig, now=now + 301)  # stale
        assert not sl.verify_signature(s, body, ts, signed(body, now, "other")["X-Slack-Signature"], now=now)
        assert not sl.verify_signature(s, body, None, sig, now=now)
    finally:
        s.slack_signing_secret = saved
    assert parse("<@UBOT> review  main/shop") == ("review", "main/shop")
    assert parse("<@UBOT>") == ("help", "")
    assert sl.escape("<!channel> & co") == "&lt;!channel&gt; &amp; co"


def test_sealed_credentials_roundtrip():
    s = get_settings().model_copy(update={"encryption_key": SecretStr(Fernet.generate_key().decode())})
    ref = secrets_box.seal(s, {"bot_token": "xoxb-secret"})
    assert ref.startswith("enc:v1:") and "xoxb-secret" not in ref
    assert secrets_box.open_token(s, ref, "bot_token") == "xoxb-secret"
    # Tokens sealed by the earlier Slack helper (bare string payload) still open.
    legacy = secrets_box.PREFIX + Fernet(s.encryption_key.get_secret_value().encode()).encrypt(b"xoxb-old").decode()
    assert secrets_box.open_token(s, legacy, "bot_token") == "xoxb-old"
    other = s.model_copy(update={"encryption_key": SecretStr(Fernet.generate_key().decode())})
    with pytest.raises(secrets_box.SecretsBoxError):
        secrets_box.open_token(other, ref, "bot_token")


async def test_not_configured_is_explicit(client, make_user):
    u = await make_user("sln")
    await u.create_org()
    r = await client.get("/api/v1/integrations/slack/install", headers=u.h())
    assert r.status_code == 409 and r.json()["code"] == "slack_not_configured"
    cat = {c["key"]: c for c in (await client.get("/api/v1/integrations/catalogue", headers=u.h())).json()}
    assert cat["slack"]["status"] == "needs_platform_setup"


async def test_webhook_signature_and_url_verification(client, slack_app):
    body = json.dumps({"type": "url_verification", "challenge": "abc123"}).encode()
    assert (
        await client.post(
            "/webhooks/slack/events", content=body, headers={**signed(body), "X-Slack-Signature": "v0=00"}
        )
    ).status_code == 401
    stale = await client.post("/webhooks/slack/events", content=body, headers=signed(body, int(time.time()) - 600))
    assert stale.status_code == 401
    ok = await client.post("/webhooks/slack/events", content=body, headers=signed(body))
    assert ok.status_code == 200 and ok.json() == {"challenge": "abc123"}


async def test_install_commands_and_notification(client, make_user, owner_db, slack_app):
    u = await make_user("sl")
    pid = await setup_project(u)
    cat = {c["key"]: c for c in (await client.get("/api/v1/integrations/catalogue", headers=u.h())).json()}
    assert cat["slack"]["status"] == "available"

    assert "connected=slack" in await connect(client, u)
    integ = (await client.get("/api/v1/integrations", headers=u.h())).json()[0]
    assert integ["provider"] == "slack" and integ["external_id"] == "T0AAAAAAA" and integ["display_name"] == "Acme"
    assert "credential_ref" not in integ
    ref = await owner_db.fetchval("SELECT credential_ref FROM integrations WHERE id = $1::uuid", integ["id"])
    assert ref.startswith("enc:v1:") and "xoxb" not in ref  # bot token is never stored in plaintext

    await say(client, "<@UBOT> help")
    assert "Commands:" in slack_app.posted[-1]["text"] and slack_app.posted[-1]["thread_ts"] == "1.1"
    assert slack_app.posted[-1]["auth"] == "Bearer xoxb-T0AAAAAAA"
    await link_user(client, u, slack_app)
    await say(client, "projects", etype="message", channel_type="im")
    assert "`main/shop`" in slack_app.posted[-1]["text"] and "thread_ts" not in slack_app.posted[-1]
    await say(client, "<@UBOT> status shop")
    assert "has not been reviewed yet" in slack_app.posted[-1]["text"]
    await say(client, "<@UBOT> review nope")
    assert "No project" in slack_app.posted[-1]["text"]
    await say(client, "<@UBOT> review shop")
    assert "Could not start a review" in slack_app.posted[-1]["text"]  # no sources yet

    # Bot's own messages, edits and Slack retries never trigger commands.
    n = len(slack_app.posted)
    await say(client, "review shop", etype="message", channel_type="im", bot_id="B1")
    await say(client, "review shop", etype="message", channel_type="im", user="UBOT")
    body = json.dumps(
        {
            "type": "event_callback",
            "team_id": "T0AAAAAAA",
            "event": {"type": "app_mention", "text": "help", "channel": "C0CHANNEL1", "ts": "2"},
        }
    ).encode()
    await client.post("/webhooks/slack/events", content=body, headers={**signed(body), "X-Slack-Retry-Num": "1"})
    assert len(slack_app.posted) == n

    bad = await client.put(
        f"/api/v1/projects/{pid}/slack", headers=u.h(), json={"integration_id": integ["id"], "channel": "#general"}
    )
    assert bad.status_code == 422
    link = await client.put(
        f"/api/v1/projects/{pid}/slack", headers=u.h(), json={"integration_id": integ["id"], "channel": "C0NOTIFY1"}
    )
    assert link.status_code == 200, link.text

    await client.post(
        f"/api/v1/projects/{pid}/sources/requirements",
        headers=u.h(),
        json={"name": "Spec", "content": "Users can sign up, log in and buy products from the shop."},
    )
    await say(client, "<@UBOT> review main/shop")
    assert "Started a review" in slack_app.posted[-1]["text"]
    rid = (await client.get(f"/api/v1/projects/{pid}/reviews", headers=u.h())).json()["items"][0]["id"]
    assert (await wait_review(u, rid))["status"] == "completed"
    for _ in range(50):
        notes = [p for p in slack_app.posted if p["channel"] == "C0NOTIFY1"]
        if notes:
            break
        await asyncio.sleep(0.1)
    assert notes and "Review finished" in notes[0]["text"] and rid in notes[0]["text"]
    await say(client, "<@UBOT> status shop")
    assert "review score" in slack_app.posted[-1]["text"]
    audit = (await client.get("/api/v1/audit-events", headers=u.h())).json()["items"]
    assert any(e["action"] == "review.started" and e["actor_type"] == "user" for e in audit)  # the linked user
    assert any(e["action"] == "slack.user_linked" for e in audit)

    gone = json.dumps({"type": "event_callback", "team_id": "T0AAAAAAA", "event": {"type": "app_uninstalled"}}).encode()
    await client.post("/webhooks/slack/events", content=gone, headers=signed(gone))
    assert (await client.get("/api/v1/integrations", headers=u.h())).json()[0]["status"] == "revoked"


async def test_forged_state_and_tenant_isolation(client, make_user, slack_app):
    a, b = await make_user("sla"), await make_user("slb")
    await setup_project(a)
    pid_b = await setup_project(b)
    r = await client.get("/api/v1/integrations/slack/callback?code=code-a&state=forged")
    assert "error=invalid_state" in r.headers["location"]
    gh_state = (await client.get("/api/v1/integrations/slack/install", headers=a.h())).json()["url"]
    assert "connected=slack" in await connect(client, a, "code-c")
    assert "error=already_connected" in await connect(client, b, "code-c")  # one Slack workspace, one organization
    assert "connected=slack" in await connect(client, b, "code-b")
    assert gh_state  # states are audience-bound: a Slack state is rejected by the GitHub callback
    st = parse_qs(urlparse(gh_state).query)["state"][0]
    with pytest.raises(jwt.PyJWTError):
        gh.read_state(get_settings(), st)

    a_integ = (await client.get("/api/v1/integrations", headers=a.h())).json()[0]
    hijack = await client.put(
        f"/api/v1/projects/{pid_b}/slack", headers=b.h(), json={"integration_id": a_integ["id"], "channel": "C0STEAL01"}
    )
    assert hijack.status_code == 404

    await client.patch(f"/api/v1/projects/{pid_b}", headers=b.h(), json={"name": "Beta Secret"})
    await link_user(client, a, slack_app, team="T0CCCCCCC")
    await say(client, "projects", team="T0CCCCCCC", etype="message", channel_type="im")
    assert slack_app.posted[-1]["auth"] == "Bearer xoxb-T0CCCCCCC"
    assert "Beta Secret" not in slack_app.posted[-1]["text"] and "Shop" in slack_app.posted[-1]["text"]
    n = len(slack_app.posted)
    await say(client, "projects", team="T0UNKNOWN")  # workspace not connected anywhere
    assert len(slack_app.posted) == n
