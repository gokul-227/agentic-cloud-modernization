"""Organization, workspace, project, environment and audit lifecycle."""

from __future__ import annotations


async def test_health(client):
    assert (await client.get("/health/live")).json() == {"status": "ok"}
    r = await client.get("/health/ready")
    assert r.status_code == 200 and r.json()["status"] == "ready"
    assert r.headers["x-request-id"]


async def test_unauthenticated_is_problem_json(client):
    r = await client.get("/api/v1/me")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "unauthorized"


async def test_full_lifecycle(client, make_user):
    alice = await make_user("alice")
    org = await alice.create_org("Acme Cloud")

    me = (await client.get("/api/v1/me", headers=alice.h())).json()
    assert [m["organization"]["id"] for m in me["memberships"]] == [org]
    assert me["memberships"][0]["role_key"] == "org_owner"

    ws = await client.post("/api/v1/workspaces", json={"name": "Platform", "slug": "platform"}, headers=alice.h())
    assert ws.status_code == 201, ws.text
    ws_id = ws.json()["id"]

    p = await client.post(
        "/api/v1/projects", json={"workspace_id": ws_id, "name": "Billing", "slug": "billing"}, headers=alice.h()
    )
    assert p.status_code == 201, p.text
    envs = (await client.get(f"/api/v1/projects/{p.json()['id']}/environments", headers=alice.h())).json()
    assert {e["key"] for e in envs} == {"dev", "staging", "production"}

    dup = await client.post("/api/v1/workspaces", json={"name": "Again", "slug": "platform"}, headers=alice.h())
    assert dup.status_code == 409

    patched = await client.patch(f"/api/v1/workspaces/{ws_id}", json={"archived": True}, headers=alice.h())
    assert patched.json()["archived_at"] is not None
    listed = (await client.get("/api/v1/workspaces", headers=alice.h())).json()
    assert listed["items"] == []
    listed = (await client.get("/api/v1/workspaces?include_archived=true", headers=alice.h())).json()
    assert len(listed["items"]) == 1

    audit = (await client.get("/api/v1/audit-events", headers=alice.h())).json()["items"]
    actions = [a["action"] for a in audit]
    assert actions[:4] == ["workspace.updated", "project.created", "workspace.created", "organization.created"]
    assert all(a["actor_type"] == "user" for a in audit)
    verify = (await client.get("/api/v1/audit-events/verify", headers=alice.h())).json()
    assert verify == {"valid": True, "events_checked": 4, "first_broken_event_id": None}


async def test_pagination(client, make_user):
    u = await make_user()
    await u.create_org()
    for i in range(5):
        r = await client.post("/api/v1/workspaces", json={"name": f"WS {i}", "slug": f"ws-{i}"}, headers=u.h())
        assert r.status_code == 201
    seen: list[str] = []
    cursor = None
    while True:
        url = "/api/v1/workspaces?limit=2" + (f"&cursor={cursor}" if cursor else "")
        page = (await client.get(url, headers=u.h())).json()
        seen += [w["slug"] for w in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == ["ws-4", "ws-3", "ws-2", "ws-1", "ws-0"]
    bad = await client.get("/api/v1/workspaces?cursor=garbage", headers=u.h())
    assert bad.status_code == 400


async def test_idempotency(client, make_user):
    u = await make_user()
    await u.create_org()
    h = u.h(**{"Idempotency-Key": "create-ws-1"})
    a = await client.post("/api/v1/workspaces", json={"name": "Data", "slug": "data"}, headers=h)
    b = await client.post("/api/v1/workspaces", json={"name": "Data", "slug": "data"}, headers=h)
    assert a.status_code == b.status_code == 201
    assert a.json()["id"] == b.json()["id"]
    assert b.headers.get("idempotent-replayed") == "true"
    c = await client.post("/api/v1/workspaces", json={"name": "Other", "slug": "other"}, headers=h)
    assert c.status_code == 422 and c.json()["code"] == "idempotency_key_reused"


async def test_validation_error_contract(client, make_user):
    u = await make_user()
    await u.create_org()
    r = await client.post("/api/v1/workspaces", json={"name": "x", "slug": "Bad Slug"}, headers=u.h())
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "validation_error" and body["errors"]
