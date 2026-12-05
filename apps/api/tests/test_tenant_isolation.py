"""Cross-tenant isolation, at the API and directly at the database (RLS)."""

from __future__ import annotations

import uuid

import asyncpg
import pytest


async def _two_tenants(client, make_user):
    a, b = await make_user("a"), await make_user("b")
    await a.create_org()
    await b.create_org()
    ws_a = (
        await client.post("/api/v1/workspaces", json={"name": "Secret A", "slug": "secret-a"}, headers=a.h())
    ).json()["id"]
    return a, b, ws_a


async def test_api_cannot_cross_tenants(client, make_user):
    a, b, ws_a = await _two_tenants(client, make_user)
    # B naming A's org in the header: not a member, and existence is not revealed.
    r = await client.get("/api/v1/workspaces", headers=b.h(org=a.org))
    assert r.status_code == 404
    # B fetching A's workspace id inside B's own org.
    assert (await client.get(f"/api/v1/workspaces/{ws_a}", headers=b.h())).status_code == 404
    assert (await client.patch(f"/api/v1/workspaces/{ws_a}", json={"name": "pwned"}, headers=b.h())).status_code == 404
    assert (await client.delete(f"/api/v1/workspaces/{ws_a}", headers=b.h())).status_code == 404
    # B creating a project in A's workspace.
    r = await client.post("/api/v1/projects", json={"workspace_id": ws_a, "name": "x1", "slug": "xx1"}, headers=b.h())
    assert r.status_code == 404
    assert (await client.get("/api/v1/workspaces", headers=b.h())).json()["items"] == []
    members = (await client.get("/api/v1/members", headers=b.h())).json()
    assert [m["email"] for m in members] == [b.email]
    audit = (await client.get("/api/v1/audit-events", headers=b.h())).json()["items"]
    assert all(e["resource_id"] != ws_a for e in audit)


async def test_member_of_two_orgs_sees_only_current(client, make_user):
    a = await make_user("multi")
    org1 = await a.create_org()
    org2 = await a.create_org()
    m1 = (await client.get("/api/v1/members", headers=a.h(org=org1))).json()
    assert len(m1) == 1  # own membership in org2 must not appear
    me = (await client.get("/api/v1/me", headers=a.h())).json()
    assert {m["organization"]["id"] for m in me["memberships"]} == {org1, org2}


async def test_rls_without_context_returns_nothing(app_db, client, make_user):
    await _two_tenants(client, make_user)
    async with app_db.transaction():
        assert await app_db.fetchval("SELECT count(*) FROM workspaces") == 0
        assert await app_db.fetchval("SELECT count(*) FROM organizations") == 0
        assert await app_db.fetchval("SELECT count(*) FROM audit_events") == 0


async def test_rls_scopes_to_bound_org(app_db, client, make_user):
    a, b, ws_a = await _two_tenants(client, make_user)
    async with app_db.transaction():
        await app_db.execute("SELECT set_config('app.org_id', $1, true)", b.org)
        rows = await app_db.fetch("SELECT id FROM workspaces")
        assert all(str(r["id"]) != ws_a for r in rows)
        # Writing a row for another tenant is rejected by the policy's WITH CHECK.
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app_db.execute(
                "INSERT INTO workspaces (id, organization_id, name, slug, settings) VALUES ($1, $2, 'x', 'xx', '{}')",
                uuid.uuid4(),
                uuid.UUID(a.org),
            )


async def test_tenant_setting_does_not_leak_between_transactions(app_db, make_user, client):
    a, _, _ = await _two_tenants(client, make_user)
    async with app_db.transaction():
        await app_db.execute("SELECT set_config('app.org_id', $1, true)", a.org)
    async with app_db.transaction():
        assert (await app_db.fetchval("SELECT current_setting('app.org_id', true)")) in ("", None)


async def test_composite_fk_blocks_cross_tenant_reference(owner_db, client, make_user):
    a, b, ws_a = await _two_tenants(client, make_user)
    # Even the owner role (no RLS) cannot attach a project of org B to a workspace of org A.
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await owner_db.execute(
            "INSERT INTO projects (id, organization_id, workspace_id, name, slug, settings) "
            "VALUES ($1, $2, $3, 'p', 'pp', '{}')",
            uuid.uuid4(),
            uuid.UUID(b.org),
            uuid.UUID(ws_a),
        )


async def test_audit_log_is_append_only(app_db, client, make_user):
    a, _, _ = await _two_tenants(client, make_user)
    async with app_db.transaction():
        await app_db.execute("SELECT set_config('app.org_id', $1, true)", a.org)
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app_db.execute("UPDATE audit_events SET action = 'tampered'")
    async with app_db.transaction():
        await app_db.execute("SELECT set_config('app.org_id', $1, true)", a.org)
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app_db.execute("DELETE FROM audit_events")


async def test_audit_tamper_is_detected(owner_db, client, make_user):
    a, _, _ = await _two_tenants(client, make_user)
    await owner_db.execute(
        "UPDATE audit_events SET details = '{\"forged\": true}' WHERE organization_id = $1 "
        "AND action = 'workspace.created'",
        uuid.UUID(a.org),
    )
    r = (await client.get("/api/v1/audit-events/verify", headers=a.h())).json()
    assert r["valid"] is False and r["first_broken_event_id"] is not None
