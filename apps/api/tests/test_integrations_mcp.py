from tests.test_reviews_api import setup_project, wait_review


async def api_key(client, u, role="developer"):
    r = await client.post("/api/v1/api-keys", json={"name": "mcp", "role_key": role}, headers=u.h())
    assert r.status_code == 201, r.text
    return r.json()["key"]


async def rpc(client, key, method, params=None, id_=1):
    r = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}},
        headers={"Authorization": f"Bearer {key}"},
    )
    assert r.status_code == 200, r.text
    return r.json()


async def test_catalogue_is_honest(client, make_user):
    u = await make_user("cat")
    await u.create_org()
    cat = (await client.get("/api/v1/integrations/catalogue", headers=u.h())).json()
    by = {c["key"]: c for c in cat}
    assert by["mcp"]["status"] == "available" and by["upload"]["status"] == "available"
    assert by["github"]["status"] == "needs_platform_setup"  # no GitHub App configured in tests
    assert by["slack"]["status"] == "needs_platform_setup"  # no Slack app configured in tests
    assert (await client.get("/api/v1/integrations", headers=u.h())).json() == []


async def test_mcp_end_to_end(client, make_user):
    u = await make_user("mcp")
    pid = await setup_project(u)
    await client.post(
        f"/api/v1/projects/{pid}/sources/requirements",
        json={"name": "PRD", "content": "A fast booking app for clinics, etc."},
        headers=u.h(),
    )
    key = await api_key(client, u)
    init = await rpc(client, key, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    assert init["result"]["serverInfo"]["name"] == "agentic-cloud-factory"
    note = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={"Authorization": f"Bearer {key}"},
    )
    assert note.status_code == 202
    names = {t["name"] for t in (await rpc(client, key, "tools/list"))["result"]["tools"]}
    assert {"list_projects", "start_review", "list_findings"} <= names

    projects = (await rpc(client, key, "tools/call", {"name": "list_projects", "arguments": {}}))["result"]
    assert projects["structuredContent"]["items"][0]["id"] == pid
    started = (await rpc(client, key, "tools/call", {"name": "start_review", "arguments": {"project_id": pid}}))[
        "result"
    ]
    rid = started["structuredContent"]["id"]
    await wait_review(u, rid)
    f = (
        await rpc(
            client,
            key,
            "tools/call",
            {"name": "list_findings", "arguments": {"review_id": rid, "area": "requirements"}},
        )
    )["result"]
    assert f["structuredContent"]["items"] and all(x["area"] == "requirements" for x in f["structuredContent"]["items"])
    bad = (
        await rpc(
            client,
            key,
            "tools/call",
            {
                "name": "update_finding_status",
                "arguments": {"finding_id": f["structuredContent"]["items"][0]["id"], "status": "dismissed"},
            },
        )
    )["result"]
    assert bad["isError"] is True
    assert (await rpc(client, key, "nope"))["error"]["code"] == -32601


async def test_mcp_requires_auth_and_respects_role_and_tenant(client, make_user):
    a, b = await make_user("ma"), await make_user("mb")
    pid = await setup_project(a)
    await b.create_org()
    r = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401
    ro = await api_key(client, a, "read_only")
    denied = (await rpc(client, ro, "tools/call", {"name": "start_review", "arguments": {"project_id": pid}}))["result"]
    assert denied["isError"] is True
    other = await api_key(client, b)
    hidden = (await rpc(client, other, "tools/call", {"name": "list_reviews", "arguments": {"project_id": pid}}))[
        "result"
    ]
    assert hidden["isError"] is True and "not found" in hidden["content"][0]["text"].lower()
