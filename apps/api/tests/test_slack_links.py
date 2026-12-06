"""Slack users must link their account: one-time link tokens, linked-user permissions, isolation."""

import time
from urllib.parse import parse_qs, urlparse

import jwt

from acf.config import get_settings
from acf.domains.integrations import slack as sl
from tests.test_rbac import _invite
from tests.test_reviews_api import setup_project
from tests.test_slack import connect, link_user, say, slack_app  # noqa: F401  (fixture)


def _token_from(post: dict) -> str:
    return parse_qs(urlparse(post["text"].split("<", 1)[1].split("|", 1)[0]).query)["token"][0]


async def _reviews(client, u, pid):
    return (await client.get(f"/api/v1/projects/{pid}/reviews", headers=u.h())).json()["items"]


async def _add_sources(client, u, pid):
    r = await client.post(
        f"/api/v1/projects/{pid}/sources/requirements",
        headers=u.h(),
        json={"name": "Spec", "content": "Users can sign up, log in and buy products from the shop."},
    )
    assert r.status_code == 201, r.text


async def test_unlinked_user_gets_link_and_command_not_run(client, make_user, slack_app):  # noqa: F811
    u = await make_user("sll")
    pid = await setup_project(u)
    await _add_sources(client, u, pid)
    assert "connected=slack" in await connect(client, u, "code-T0LNKA")

    await say(client, "<@UBOT> help", team="T0LNKA")  # help works for anyone
    assert "Commands:" in slack_app.posted[-1]["text"]
    n = len(slack_app.posted)
    await say(client, "<@UBOT> review shop", team="T0LNKA")
    dm, public = slack_app.posted[n], slack_app.posted[n + 1]
    assert dm["channel"] == "U1" and "/app/link-slack/?token=" in dm["text"]
    assert public["channel"] == "C0CHANNEL1" and "token" not in public["text"]  # tokens never go to channels
    assert await _reviews(client, u, pid) == []  # the command did not run

    claims = sl.read_link_token(get_settings(), _token_from(dm))
    assert claims["org"] == u.org and claims["suid"] == "U1" and claims["exp"] - time.time() <= 900

    r = await client.post("/api/v1/integrations/slack/link", headers=u.h(), json={"token": _token_from(dm)})
    assert r.status_code == 200, r.text
    assert r.json()["slack_user_id"] == "U1" and r.json()["workspace"] == "T0LNKA"
    mine = (await client.get("/api/v1/integrations/slack/link", headers=u.h())).json()
    assert [m["slack_user_id"] for m in mine] == ["U1"]

    await say(client, "<@UBOT> review shop", team="T0LNKA")
    assert "Started a review" in slack_app.posted[-1]["text"]
    assert len(await _reviews(client, u, pid)) == 1

    # Unlinking yourself: the bot asks to link again.
    assert (await client.delete("/api/v1/integrations/slack/link", headers=u.h())).status_code == 204
    assert (await client.get("/api/v1/integrations/slack/link", headers=u.h())).json() == []
    await say(client, "status shop", etype="message", channel_type="im", team="T0LNKA")
    assert slack_app.posted[-1]["channel"] == "U1" and "link-slack" in slack_app.posted[-1]["text"]
    audit = [e["action"] for e in (await client.get("/api/v1/audit-events", headers=u.h())).json()["items"]]
    assert "slack.user_linked" in audit and "slack.user_unlinked" in audit


async def test_replayed_expired_forged_tokens_rejected(client, make_user, slack_app):  # noqa: F811
    u = await make_user("slt")
    await setup_project(u)
    await connect(client, u, "code-T0LNKB")
    token = await link_user(client, u, slack_app, team="T0LNKB")
    replay = await client.post("/api/v1/integrations/slack/link", headers=u.h(), json={"token": token})
    assert replay.status_code == 409 and replay.json()["code"] == "link_token_used"

    s = get_settings()
    claims = sl.read_link_token(s, token)
    secret = s.state_secret.get_secret_value()
    expired = jwt.encode({**claims, "nonce": "n-exp", "exp": int(time.time()) - 5}, secret, algorithm="HS256")
    forged = jwt.encode({**claims, "nonce": "n-forged"}, "not-the-real-state-secret-0123456789", algorithm="HS256")
    wrong_aud = jwt.encode({**claims, "nonce": "n-aud", "aud": sl.STATE_AUDIENCE}, secret, algorithm="HS256")
    no_nonce = jwt.encode({k: v for k, v in claims.items() if k != "nonce"}, secret, algorithm="HS256")
    for bad in (expired, forged, wrong_aud, no_nonce, "garbage-token"):
        r = await client.post("/api/v1/integrations/slack/link", headers=u.h(), json={"token": bad})
        assert r.status_code == 400 and r.json()["code"] == "invalid_link_token", (bad, r.text)


async def test_token_for_other_org_cannot_be_used_by_non_member(client, make_user, slack_app):  # noqa: F811
    a, b = await make_user("slx"), await make_user("sly")
    await setup_project(a)
    await setup_project(b)
    await connect(client, a, "code-T0LNKC")
    await say(client, "projects", etype="message", channel_type="im", user="U7", team="T0LNKC")
    token = _token_from(slack_app.posted[-1])
    own_org = await client.post("/api/v1/integrations/slack/link", headers=b.h(), json={"token": token})
    assert own_org.status_code == 400  # token is bound to organization A
    a_org = await client.post("/api/v1/integrations/slack/link", headers=b.h(a.org), json={"token": token})
    assert a_org.status_code == 404  # B is not a member of A
    ok = await client.post("/api/v1/integrations/slack/link", headers=a.h(), json={"token": token})
    assert ok.status_code == 200  # the token was not burnt by the failed attempts


async def test_read_only_link_and_removed_member(client, make_user, slack_app):  # noqa: F811
    owner, viewer = await make_user("slo"), await make_user("slv")
    pid = await setup_project(owner)
    await _add_sources(client, owner, pid)
    await connect(client, owner, "code-T0LNKD")
    await _invite(client, owner, viewer, "read_only")
    await link_user(client, viewer, slack_app, slack_user="U2", team="T0LNKD")

    await say(client, "<@UBOT> review shop", user="U2", team="T0LNKD")
    assert (
        "do not have permission" in slack_app.posted[-1]["text"]
        and "repository:analyze" in slack_app.posted[-1]["text"]
    )
    assert await _reviews(client, owner, pid) == []
    await say(client, "<@UBOT> status shop", user="U2", team="T0LNKD")
    assert "has not been reviewed yet" in slack_app.posted[-1]["text"]
    await say(client, "<@UBOT> projects", user="U2", team="T0LNKD")
    assert "`main/shop`" in slack_app.posted[-1]["text"]

    links = await client.get("/api/v1/integrations/slack/links", headers=owner.h())
    assert links.status_code == 200 and [x["slack_user_id"] for x in links.json()] == ["U2"]
    viewer_id = links.json()[0]["user_id"]
    # The full link list is for integration managers only.
    denied = await client.get("/api/v1/integrations/slack/links", headers=viewer.h())
    assert denied.status_code == 403 and denied.json()["permission"] == "integration:manage"
    assert (await client.delete(f"/api/v1/members/{viewer_id}", headers=owner.h())).status_code == 204
    # Removing the member deleted their Slack link in this org (audited).
    assert (await client.get("/api/v1/integrations/slack/links", headers=owner.h())).json() == []
    events = (await client.get("/api/v1/audit-events", headers=owner.h())).json()["items"]
    unlinked = [e for e in events if e["action"] == "slack.user_unlinked"]
    assert unlinked and unlinked[0]["details"]["reason"] == "member_removed"

    n = len(slack_app.posted)
    await say(client, "<@UBOT> status shop", user="U2", team="T0LNKD")
    dm, public = slack_app.posted[n], slack_app.posted[n + 1]
    assert dm["channel"] == "U2" and "link-slack" in dm["text"] and "token=" in dm["text"]
    assert "Link your Slack account first" in public["text"] and "review" not in public["text"]


async def test_member_leaving_drops_slack_links(client, make_user, slack_app):  # noqa: F811
    owner, viewer = await make_user("slq"), await make_user("slw")
    await setup_project(owner)
    await connect(client, owner, "code-T0LNKG")
    await _invite(client, owner, viewer, "read_only")
    await link_user(client, viewer, slack_app, slack_user="U4", team="T0LNKG")
    assert len((await client.get("/api/v1/integrations/slack/links", headers=owner.h())).json()) == 1

    # The sole owner cannot leave; a member can, without members:manage.
    assert (await client.delete("/api/v1/members/me", headers=owner.h())).status_code == 409
    assert (await client.delete("/api/v1/members/me", headers=viewer.h())).status_code == 204
    assert (await client.get("/api/v1/integrations/slack/links", headers=owner.h())).json() == []
    events = (await client.get("/api/v1/audit-events", headers=owner.h())).json()["items"]
    unlinked = [e for e in events if e["action"] == "slack.user_unlinked"]
    assert unlinked and unlinked[0]["details"]["reason"] == "member_left"
    assert any(e["action"] == "member.left" for e in events)


async def test_relink_moves_identity_to_new_account(client, make_user, slack_app):  # noqa: F811
    owner, dev = await make_user("slr"), await make_user("sls")
    await setup_project(owner)
    await connect(client, owner, "code-T0LNKF")
    await _invite(client, owner, dev, "developer")
    await link_user(client, owner, slack_app, slack_user="U5", team="T0LNKF")
    first = (await client.get("/api/v1/integrations/slack/links", headers=owner.h())).json()
    # The same Slack user proves control again (fresh bot-issued token) while signed in as another member.
    token = sl.sign_link_token(get_settings(), owner.org, first[0]["integration_id"], "U5")
    r = await client.post("/api/v1/integrations/slack/link", headers=dev.h(), json={"token": token})
    assert r.status_code == 200, r.text
    links = (await client.get("/api/v1/integrations/slack/links", headers=owner.h())).json()
    assert len(links) == 1 and links[0]["user_id"] != first[0]["user_id"]
    assert (await client.get("/api/v1/integrations/slack/link", headers=owner.h())).json() == []
    events = (await client.get("/api/v1/audit-events", headers=owner.h())).json()["items"]
    moved = [e for e in events if e["action"] == "slack.user_linked" and "previous_user_id" in e["details"]]
    assert len(moved) == 1


async def test_links_are_tenant_isolated(client, make_user, slack_app, app_db):  # noqa: F811
    a, b = await make_user("sli"), await make_user("slj")
    await setup_project(a)
    await setup_project(b)
    await connect(client, a, "code-T0LNKE")
    await connect(client, b, "code-T0LNKE2")
    await link_user(client, a, slack_app, slack_user="U3", team="T0LNKE")
    await link_user(client, b, slack_app, slack_user="U3", team="T0LNKE2")  # same Slack user id, other workspace

    la = (await client.get("/api/v1/integrations/slack/links", headers=a.h())).json()
    lb = (await client.get("/api/v1/integrations/slack/links", headers=b.h())).json()
    assert len(la) == 1 and len(lb) == 1 and la[0]["id"] != lb[0]["id"]
    assert la[0]["workspace"] == "T0LNKE" and lb[0]["workspace"] == "T0LNKE2"

    async with app_db.transaction():
        await app_db.execute("SELECT set_config('app.org_id', $1, true)", b.org)
        rows = await app_db.fetch("SELECT organization_id::text AS o FROM slack_user_links")
        assert {r["o"] for r in rows} == {b.org}
        nonces = await app_db.fetch("SELECT organization_id::text AS o FROM slack_link_nonces")
        assert {r["o"] for r in nonces} == {b.org}
    async with app_db.transaction():  # no tenant bound: nothing visible
        assert await app_db.fetchval("SELECT count(*) FROM slack_user_links") == 0

    # B cannot link a Slack user of A's workspace by pointing a token at A's integration.
    s = get_settings()
    forged = sl.sign_link_token(s, b.org, la[0]["integration_id"], "U9")
    r = await client.post("/api/v1/integrations/slack/link", headers=b.h(), json={"token": forged})
    assert r.status_code == 400
