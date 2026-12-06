import asyncio

from tests.test_review_analyzers import SAMPLE, make_zip


async def setup_project(u):
    await u.create_org()
    ws = (await u.client.post("/api/v1/workspaces", json={"name": "Main", "slug": "main"}, headers=u.h())).json()
    p = await u.client.post(
        "/api/v1/projects", json={"workspace_id": ws["id"], "name": "Shop", "slug": "shop"}, headers=u.h()
    )
    return p.json()["id"]


async def wait_review(u, rid):
    for _ in range(100):
        r = (await u.client.get(f"/api/v1/reviews/{rid}", headers=u.h())).json()
        if r["status"] in ("completed", "failed"):
            return r
        await asyncio.sleep(0.1)
    raise AssertionError("review did not finish")


async def test_review_end_to_end(client, make_user):
    u = await make_user("rev")
    pid = await setup_project(u)
    none = await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=u.h())
    assert none.status_code == 422 and none.json()["code"] == "no_sources"

    req = await client.post(
        f"/api/v1/projects/{pid}/sources/requirements",
        json={"name": "PRD", "content": "A fast, user-friendly shop. Payments etc."},
        headers=u.h(),
    )
    assert req.status_code == 201
    up = await client.post(
        f"/api/v1/projects/{pid}/sources/archive",
        headers=u.h(),
        files={"file": ("shop.zip", make_zip(SAMPLE), "application/zip")},
    )
    assert up.status_code == 201, up.text
    assert up.json()["stats"]["files"] == 4
    bad = await client.post(
        f"/api/v1/projects/{pid}/sources/archive", headers=u.h(), files={"file": ("x.zip", b"nope", "application/zip")}
    )
    assert bad.status_code == 422

    start = await client.post(
        f"/api/v1/projects/{pid}/reviews", json={"product_stage": "early", "target_cloud": "aws"}, headers=u.h()
    )
    assert start.status_code == 202, start.text
    dup = await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=u.h())
    rv = await wait_review(u, start.json()["id"])
    assert dup.status_code in (409, 202)
    assert rv["status"] == "completed", rv
    assert rv["coverage"]["ai"]["used"] is False  # no provider configured in tests: reported, not faked
    mapping = rv["profile"]["cloud_mapping"]  # deterministic, rendered even without AI
    assert mapping["source"] == "deterministic" and all({"aws", "azure", "gcp"} <= set(r) for r in mapping["rows"])
    arch = rv["profile"]["current_architecture"]  # static graph, persisted in the profile
    assert arch["nodes"] and all(n["evidence"] for n in arch["nodes"])
    targets = rv["profile"]["target_architectures"]
    assert targets["current_mermaid"].startswith("flowchart") and {"aws", "azure", "gcp"} <= set(targets["clouds"])
    assert "architecture_narrative" not in rv["profile"]  # AI-only, absent without a provider
    assert "features" in rv["coverage"]["not_analysed"]
    assert rv["scores"]["features"] is None and rv["scores"]["security"] < 100
    assert rv["finding_counts"]["critical"] >= 1

    findings = (await client.get(f"/api/v1/reviews/{rv['id']}/findings", headers=u.h())).json()
    assert findings[0]["severity"] == "critical"
    areas = {f["area"] for f in findings}
    assert {"security", "requirements", "bugs", "cost"} <= areas
    fid = findings[0]["id"]
    no_reason = await client.patch(f"/api/v1/findings/{fid}", json={"status": "dismissed"}, headers=u.h())
    assert no_reason.status_code == 422
    ok = await client.patch(f"/api/v1/findings/{fid}", json={"status": "accepted"}, headers=u.h())
    assert ok.json()["status"] == "accepted"
    audit = (await client.get("/api/v1/audit-events", headers=u.h())).json()["items"]
    assert {"review.started", "source.added", "finding.accepted"} <= {e["action"] for e in audit}


async def test_reviews_are_tenant_isolated(client, make_user):
    a, b = await make_user("ra"), await make_user("rb")
    pid = await setup_project(a)
    await b.create_org()
    await client.post(
        f"/api/v1/projects/{pid}/sources/requirements",
        json={"name": "PRD", "content": "Secret roadmap for a product nobody else should see."},
        headers=a.h(),
    )
    rv = (await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=a.h())).json()
    await wait_review(a, rv["id"])
    assert (await client.get(f"/api/v1/reviews/{rv['id']}", headers=b.h())).status_code == 404
    assert (await client.get(f"/api/v1/projects/{pid}/sources", headers=b.h())).status_code == 404
    assert (await client.get(f"/api/v1/reviews/{rv['id']}", headers=b.h(org=a.org))).status_code == 404


async def test_read_only_cannot_add_sources(client, make_user):
    owner, viewer = await make_user("own"), await make_user("view")
    pid = await setup_project(owner)
    inv = (
        await client.post(
            "/api/v1/invitations", json={"email": viewer.email, "role_key": "read_only"}, headers=owner.h()
        )
    ).json()
    await client.post("/api/v1/invitations/accept", json={"token": inv["accept_token"]}, headers=viewer.h())
    r = await client.post(
        f"/api/v1/projects/{pid}/sources/requirements",
        json={"name": "x", "content": "y" * 30},
        headers=viewer.h(org=owner.org),
    )
    assert r.status_code == 403


async def test_finding_counts_exclude_rollup_children_and_unverified(client, make_user):
    import uuid

    from acf.api.deps import _bind
    from acf.db import sessionmaker
    from acf.domains.review.models import Finding, Review

    u = await make_user("counts")
    pid = await setup_project(u)
    org = uuid.UUID(u.org)
    nv = [{"type": "needs_verification", "claimed_severity": "high"}]
    rows = [
        ("critical", "flow.sql-injection", []),
        ("high", "dep.rollup", [{"type": "rollup"}]),
        ("high", "dep.npm.lodash", []),
        ("critical", "dep.npm.ejs", []),
        ("info", "ai.security", nv),
        ("medium", "inv.no-tests", []),
        ("info", "arch.note", []),
    ]
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org, user=None, principal="system:test")
        rv = Review(
            organization_id=org,
            project_id=uuid.UUID(pid),
            status="completed",
            product_stage="early",
            source_ids=[],
            profile={"suggestions": [{"title": "A"}, {"title": "B"}]},
        )
        s.add(rv)
        await s.flush()
        for sev, rule, ev in rows:
            s.add(
                Finding(
                    organization_id=org,
                    review_id=rv.id,
                    area="security",
                    severity=sev,
                    title=rule,
                    description="",
                    recommendation="",
                    rule_id=rule,
                    origin="analyzer",
                    confidence=1.0,
                    evidence=ev,
                )
            )
        rid = str(rv.id)
    expected = {
        "critical": 1,
        "high": 1,
        "medium": 1,
        "low": 0,
        "info": 1,
        "scored": 3,
        "suggestions": 2,
        "needs_verification": 1,
        "dependencies_rollup": 2,
    }
    one = (await client.get(f"/api/v1/reviews/{rid}", headers=u.h())).json()
    assert one["finding_counts"] == expected
    listed = (await client.get(f"/api/v1/projects/{pid}/reviews", headers=u.h())).json()["items"]
    assert [r["finding_counts"] for r in listed if r["id"] == rid] == [expected]
    everything = (await client.get("/api/v1/reviews", headers=u.h())).json()["items"]
    assert [r["finding_counts"] for r in everything if r["id"] == rid] == [expected]
