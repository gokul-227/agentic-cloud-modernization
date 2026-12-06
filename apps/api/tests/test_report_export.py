"""Review report export (md/html/json) and read-only share links."""

import uuid

from acf.domains.review import report
from tests.test_rbac import _invite
from tests.test_review_analyzers import SAMPLE, make_zip
from tests.test_reviews_api import setup_project, wait_review

LEAKED = "AKIA" + "ABCDEFGHIJKLMNOP"  # the fake key planted in SAMPLE


async def reviewed(client, u) -> str:
    pid = await setup_project(u)
    up = await client.post(
        f"/api/v1/projects/{pid}/sources/archive",
        headers=u.h(),
        files={"file": ("shop.zip", make_zip(SAMPLE), "application/zip")},
    )
    assert up.status_code == 201, up.text
    rv = (await client.post(f"/api/v1/projects/{pid}/reviews", json={"target_cloud": "aws"}, headers=u.h())).json()
    rv = await wait_review(u, rv["id"])
    assert rv["status"] == "completed", rv
    return rv["id"]


async def test_export_formats_are_complete_and_redacted(client, make_user, owner_db):
    u = await make_user("rex")
    rid = await reviewed(client, u)
    j = await client.get(f"/api/v1/reviews/{rid}/export?format=json", headers=u.h())
    assert j.status_code == 200 and "attachment" in j.headers["content-disposition"]
    data = j.json()
    for key in (
        "header",
        "executive_summary",
        "refined_requirements",
        "current_architecture",
        "cloud_options",
        "target_architectures",
        "migration_plan",
        "findings",
        "dependencies",
        "suggestions",
        "coverage",
    ):
        assert key in data, key
    assert data["header"]["project"] == "Shop" and data["header"]["preferred_cloud"] == "aws"
    assert data["migration_plan"]["origin"] == "ai" and data["coverage"]["ai"]["used"] is False
    assert data["findings"]["total"] > 0
    assert any("AI review not used" in x for x in data["coverage"]["limitations"])
    md = await client.get(f"/api/v1/reviews/{rid}/export?format=md", headers=u.h())
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    headings = ("# Product review report — Shop", "## Executive summary", "## Findings", "## Coverage and limitations")
    for heading in headings:
        assert heading in md.text
    assert "How to fix:" in md.text and "Migration plan (AI-generated)" in md.text
    html = await client.get(f"/api/v1/reviews/{rid}/export?format=html", headers=u.h())
    assert html.status_code == 200 and html.text.startswith("<!DOCTYPE html>")
    assert "@media print" in html.text and "script-src" in html.headers["content-security-policy"]
    plain = await client.get(f"/api/v1/reviews/{rid}/export?format=html&diagrams=false", headers=u.h())
    assert "<script" not in plain.text and "script-src 'none'" in plain.headers["content-security-policy"]
    for body in (j.text, md.text, html.text):
        assert LEAKED not in body
        assert "[redacted]" in body
    n = await owner_db.fetchval(
        "SELECT count(*) FROM audit_events WHERE action = 'review.exported' AND resource_id = $1", rid
    )
    assert n == 4
    bad = await client.get(f"/api/v1/reviews/{rid}/export?format=pdf", headers=u.h())
    assert bad.status_code == 422


def test_html_escapes_untrusted_text():
    class R:
        id = uuid.uuid4()
        status = "completed"
        product_stage = "early"
        target_cloud = None
        overall_score = 50.0
        summary = "<script>alert(1)</script>"

        def __init__(self) -> None:
            self.scores: dict = {}
            self.profile = {"suggestions": [{"title": "<img src=x onerror=alert(1)>", "kind": "new", "why": "x"}]}
            self.coverage = {"ai": {"used": True, "model": "m"}}

        created_at = finished_at = None

    class Pr:
        name = "<b>P</b>"

    out = report.to_html(report.build(R(), Pr(), []))
    assert "<script>alert" not in out and "<img src=x" not in out and "&lt;b&gt;P" in out


async def test_export_rbac_and_tenant_isolation(client, make_user):
    owner, viewer, other = await make_user("reo"), await make_user("rev"), await make_user("rex2")
    rid = await reviewed(client, owner)
    await _invite(client, owner, viewer, "read_only")
    assert (await client.get(f"/api/v1/reviews/{rid}/export?format=md", headers=viewer.h())).status_code == 200
    # read_only may read and list, but not publish a link
    r = await client.post(f"/api/v1/reviews/{rid}/share", json={}, headers=viewer.h())
    assert r.status_code == 403
    assert (await client.get(f"/api/v1/reviews/{rid}/shares", headers=viewer.h())).status_code == 200
    await other.create_org()
    assert (await client.get(f"/api/v1/reviews/{rid}/export?format=json", headers=other.h())).status_code == 404
    assert (await client.post(f"/api/v1/reviews/{rid}/share", json={}, headers=other.h())).status_code == 404
    assert (await client.get(f"/api/v1/reviews/{rid}/shares", headers=other.h())).status_code == 404
    assert (await client.get(f"/api/v1/reviews/{rid}/export")).status_code == 401


async def test_share_link_lifecycle(client, make_user, owner_db, app_db):
    u = await make_user("rsh")
    rid = await reviewed(client, u)
    too_long = await client.post(f"/api/v1/reviews/{rid}/share", json={"expires_in_days": 31}, headers=u.h())
    assert too_long.status_code == 422
    r = await client.post(f"/api/v1/reviews/{rid}/share", json={"expires_in_days": 3}, headers=u.h())
    assert r.status_code == 201, r.text
    share = r.json()
    token = share["token"]
    assert share["path"] == f"/api/v1/shared/{token}" and share["active"]
    stored = await owner_db.fetchval("SELECT token_hash FROM review_shares WHERE id = $1", uuid.UUID(share["id"]))
    assert stored != token and token not in stored and len(stored) == 64
    # no auth needed for a valid token
    v = await client.get(share["path"])
    assert v.status_code == 200 and "Product review report" in v.text and LEAKED not in v.text
    assert v.headers["x-robots-tag"].startswith("noindex")
    assert "frame-ancestors 'none'" in v.headers["content-security-policy"]
    listed = (await client.get(f"/api/v1/reviews/{rid}/shares", headers=u.h())).json()
    assert len(listed) == 1 and listed[0]["access_count"] == 1 and "token" not in listed[0]
    # forged / malformed tokens
    assert (await client.get("/api/v1/shared/rsh_" + "A" * 43)).status_code == 404
    assert (await client.get("/api/v1/shared/nope")).status_code == 404
    # expiry
    await owner_db.execute(
        "UPDATE review_shares SET expires_at = now() - interval '1 minute' WHERE id = $1", uuid.UUID(share["id"])
    )
    assert (await client.get(share["path"])).status_code == 404
    listed = (await client.get(f"/api/v1/reviews/{rid}/shares", headers=u.h())).json()
    assert listed[0]["active"] is False
    # revocation
    r2 = (await client.post(f"/api/v1/reviews/{rid}/share", json={}, headers=u.h())).json()
    assert (await client.get(r2["path"])).status_code == 200
    d = await client.delete(f"/api/v1/reviews/{rid}/shares/{r2['id']}", headers=u.h())
    assert d.status_code == 204
    assert (await client.get(r2["path"])).status_code == 404
    actions = {
        a
        for (a,) in await owner_db.fetch(
            "SELECT action FROM audit_events WHERE organization_id = $1 AND action LIKE 'review.share%'",
            uuid.UUID(u.org),
        )
    }
    assert actions == {"review.share_created", "review.share_viewed", "review.share_revoked"}
    # RLS: share rows are invisible without the owning tenant bound
    async with app_db.transaction():
        assert await app_db.fetchval("SELECT count(*) FROM review_shares") == 0
    async with app_db.transaction():
        await app_db.execute("SELECT set_config('app.org_id', $1, true)", u.org)
        assert await app_db.fetchval("SELECT count(*) FROM review_shares WHERE review_id = $1", uuid.UUID(rid)) == 2


async def test_share_revoke_is_tenant_isolated(client, make_user):
    a, b = await make_user("rsa"), await make_user("rsb")
    rid = await reviewed(client, a)
    s = (await client.post(f"/api/v1/reviews/{rid}/share", json={}, headers=a.h())).json()
    await b.create_org()
    assert (await client.delete(f"/api/v1/reviews/{rid}/shares/{s['id']}", headers=b.h())).status_code == 404
    assert (await client.get(s["path"])).status_code == 200
