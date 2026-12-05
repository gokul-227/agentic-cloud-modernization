"""Roles, invitations, scoped assignments and API keys."""

from __future__ import annotations


async def _invite(client, owner, invitee, role: str) -> None:
    r = await client.post("/api/v1/invitations", json={"email": invitee.email, "role_key": role}, headers=owner.h())
    assert r.status_code == 201, r.text
    acc = await client.post("/api/v1/invitations/accept", json={"token": r.json()["accept_token"]}, headers=invitee.h())
    assert acc.status_code == 200, acc.text
    invitee.org = owner.org


async def test_read_only_cannot_write(client, make_user):
    owner, viewer = await make_user("owner"), await make_user("viewer")
    await owner.create_org()
    await _invite(client, owner, viewer, "read_only")
    r = await client.post("/api/v1/workspaces", json={"name": "Nope", "slug": "nope"}, headers=viewer.h())
    assert r.status_code == 403 and r.json()["permission"] == "workspace:create"
    assert (await client.get("/api/v1/workspaces", headers=viewer.h())).status_code == 200
    assert (await client.get("/api/v1/audit-events", headers=viewer.h())).status_code == 403


async def test_invitation_email_must_match(client, make_user):
    owner, intended, other = await make_user(), await make_user(), await make_user()
    await owner.create_org()
    r = await client.post(
        "/api/v1/invitations", json={"email": intended.email, "role_key": "developer"}, headers=owner.h()
    )
    token = r.json()["accept_token"]
    assert (
        await client.post("/api/v1/invitations/accept", json={"token": token}, headers=other.h())
    ).status_code == 403
    assert (
        await client.post("/api/v1/invitations/accept", json={"token": token}, headers=intended.h())
    ).status_code == 200
    # single use
    assert (
        await client.post("/api/v1/invitations/accept", json={"token": token}, headers=intended.h())
    ).status_code == 404


async def test_no_privilege_escalation(client, make_user):
    owner, admin = await make_user(), await make_user()
    await owner.create_org()
    await _invite(client, owner, admin, "org_admin")
    # org_admin lacks org:delete and billing:manage, so cannot create an owner or a role holding them.
    r = await client.post(
        "/api/v1/invitations", json={"email": "x@example.com", "role_key": "org_owner"}, headers=admin.h()
    )
    assert r.status_code == 403
    r = await client.post(
        "/api/v1/roles", json={"key": "custom_boss", "name": "Boss", "permissions": ["org:delete"]}, headers=admin.h()
    )
    assert r.status_code == 403
    me = (await client.get("/api/v1/me", headers=owner.h())).json()
    owner_id = me["id"]
    r = await client.patch(f"/api/v1/members/{owner_id}", json={"role_key": "read_only"}, headers=admin.h())
    assert r.status_code == 403


async def test_last_owner_is_protected(client, make_user):
    owner = await make_user()
    await owner.create_org()
    me = (await client.get("/api/v1/me", headers=owner.h())).json()
    r = await client.patch(f"/api/v1/members/{me['id']}", json={"role_key": "developer"}, headers=owner.h())
    assert r.status_code == 409


async def test_custom_role_and_scoped_assignment(client, make_user):
    owner, dev = await make_user(), await make_user()
    await owner.create_org()
    await _invite(client, owner, dev, "read_only")
    ws = (await client.post("/api/v1/workspaces", json={"name": "Team", "slug": "team"}, headers=owner.h())).json()
    r = await client.post(
        "/api/v1/roles",
        json={"key": "custom_ws_lead", "name": "Workspace lead", "permissions": ["project:create", "workspace:update"]},
        headers=owner.h(),
    )
    assert r.status_code == 201
    dev_id = next(
        m["user_id"] for m in (await client.get("/api/v1/members", headers=owner.h())).json() if m["email"] == dev.email
    )
    body = {"workspace_id": ws["id"], "name": "Svc", "slug": "svc"}
    assert (await client.post("/api/v1/projects", json=body, headers=dev.h())).status_code == 403
    r = await client.post(
        f"/api/v1/workspaces/{ws['id']}/role-assignments",
        json={"user_id": dev_id, "role_key": "custom_ws_lead"},
        headers=owner.h(),
    )
    assert r.status_code == 201, r.text
    assert (await client.post("/api/v1/projects", json=body, headers=dev.h())).status_code == 201
    # The scoped grant does not reach other workspaces.
    other = (await client.post("/api/v1/workspaces", json={"name": "Other", "slug": "other"}, headers=owner.h())).json()
    r = await client.post(
        "/api/v1/projects", json={**body, "workspace_id": other["id"], "slug": "svc2"}, headers=dev.h()
    )
    assert r.status_code == 403


async def test_api_keys(client, make_user):
    owner = await make_user()
    await owner.create_org()
    r = await client.post("/api/v1/api-keys", json={"name": "CI", "role_key": "developer"}, headers=owner.h())
    assert r.status_code == 201
    key, key_id = r.json()["key"], r.json()["id"]
    listed = (await client.get("/api/v1/api-keys", headers=owner.h())).json()
    assert "key" not in listed[0] and "secret_hash" not in listed[0]

    kh = {"Authorization": f"Bearer {key}"}
    assert (await client.get("/api/v1/workspaces", headers=kh)).status_code == 200
    # developer role cannot create workspaces; keys cannot mint keys
    assert (
        await client.post("/api/v1/workspaces", json={"name": "Key WS", "slug": "kkk"}, headers=kh)
    ).status_code == 403
    assert (
        await client.post("/api/v1/api-keys", json={"name": "x2", "role_key": "read_only"}, headers=kh)
    ).status_code == 403
    # a key is bound to its org
    other = await make_user()
    await other.create_org()
    assert (await client.get("/api/v1/workspaces", headers={**kh, "X-Organization-Id": other.org})).status_code == 403

    assert (await client.delete(f"/api/v1/api-keys/{key_id}", headers=owner.h())).status_code == 204
    assert (await client.get("/api/v1/workspaces", headers=kh)).status_code == 401
    bogus = key[:-4] + "AAAA"
    assert (await client.get("/api/v1/workspaces", headers={"Authorization": f"Bearer {bogus}"})).status_code == 401
