"""Pull-request review bot: new-issue diffing, comment formatting and the webhook-driven flow."""

from __future__ import annotations

import asyncio
import json
import uuid

import httpx
import pytest

from acf.config import get_settings
from acf.domains.integrations import github as gh
from acf.domains.integrations import pr_review
from acf.domains.review.analyzers.base import RawFinding, load_zip
from tests.test_github import INSTALL, REPOS, connect, github_app, sign  # noqa: F401
from tests.test_rbac import _invite
from tests.test_review_analyzers import make_zip
from tests.test_reviews_api import setup_project

KEY1 = "AKIA" + "ABCDEFGHIJKLMNOP"  # built at runtime: fake, keeps scanners quiet
KEY2 = "AKIA" + "QRSTUVWXYZ234567"
BASE_FILES = {
    "app.py": f"import os\nAWS = '{KEY1}'\ndef run(x):\n    return eval(x)\n",
    "README.md": "hello\n",
    "untouched.py": "def g(y):\n    return eval(y)\n",
}
HEAD_FILES = {
    # Two lines inserted on top shift every existing issue; one new secret and one new eval added.
    "app.py": "# header\n# more\n"
    + BASE_FILES["app.py"]
    + f"OTHER = '{KEY2}'\ndef run2(z):\n    return eval(z + '1')\n",
    "README.md": "hello\n",
    "untouched.py": BASE_FILES["untouched.py"],
}
HEAD_SHA, BASE_SHA = "a" * 40, "b" * 40


def analyse(files: dict[str, str]) -> list[RawFinding]:
    return pr_review._analyse(load_zip(make_zip(files)))


def ev_of(found: list[RawFinding], rule: str) -> list[dict[str, object]]:
    return [e for f in found if f.rule_id == rule for e in f.evidence]


# ---- unit: new_findings


def test_line_shifts_do_not_create_noise():
    base = analyse(BASE_FILES)
    shifted = {k: "# a\n# b\n# c\n" + v for k, v in BASE_FILES.items()}
    assert ev_of(base, "sec.eval") and ev_of(base, "sec.aws-access-key")
    assert pr_review.new_findings(base, analyse(shifted)) == []


def test_new_secret_and_eval_on_head_are_reported():
    found = pr_review.new_findings(analyse(BASE_FILES), analyse(HEAD_FILES))
    keys = ev_of(found, "sec.aws-access-key")
    assert len(keys) == 1 and keys[0]["path"] == "app.py" and keys[0]["snippet"] == "[redacted]"
    assert keys[0]["line"] == 7  # the second key, not the shifted original
    evals = ev_of(found, "sec.eval")
    assert len(evals) == 1 and "eval(z" in str(evals[0]["snippet"])
    assert KEY2 not in json.dumps([f.evidence for f in found])  # secrets stay redacted
    sev = [pr_review.SEV_RANK[f.severity] for f in found]
    assert sev == sorted(sev)


def test_removed_issue_is_not_reported():
    head = {**BASE_FILES, "app.py": "import os\ndef run(x):\n    return int(x)\n"}
    assert pr_review.new_findings(analyse(BASE_FILES), analyse(head)) == []
    assert pr_review.new_findings(analyse(BASE_FILES), []) == []
    assert ev_of(pr_review.new_findings([], analyse(BASE_FILES)), "sec.eval")


# ---- unit: comment


def _finding(i: int, sev: str = "high", line: int | None = 3) -> RawFinding:
    ev: dict[str, object] = {"type": "code", "path": f"f{i}.py", "snippet": "x"}
    if line:
        ev["line"] = line
    return RawFinding("security", sev, f"Issue {i}", "d", "Fix it", f"r{i}", [ev])


def test_comment_no_issues():
    rid = uuid.uuid4()
    body = pr_review.comment(get_settings(), [], 3, rid, HEAD_SHA)
    assert body.startswith(gh.MARKER)
    assert "No new issues found in the 3 changed file(s)" in body
    assert f"?id={rid}" in body and "`aaaaaaa`" in body and "nothing was executed" in body


def test_comment_table_and_truncation():
    found = [_finding(i) for i in range(25)] + [_finding(99, "low", None)]
    body = pr_review.comment(get_settings(), found, 4, uuid.uuid4(), HEAD_SHA)
    assert body.count(gh.MARKER) == 1
    assert "Found **26** new issue(s) in 4 changed file(s)" in body
    rows = [ln for ln in body.splitlines() if ln.startswith("| ") and "| Issue " in ln and "Where" not in ln]
    assert len(rows) == 20
    assert "`f0.py:3`" in body and "Issue 20" not in body
    assert "…and 6 more." in body


def test_comment_location_without_line_and_cell_escaping():
    f = _finding(1, "critical", None)
    f.recommendation = "Use a | b\nthen c"
    body = pr_review.comment(get_settings(), [f], 1, uuid.uuid4(), HEAD_SHA)
    assert "| `f1.py` |" in body and "critical" in body
    assert "Use a \\| b then c" in body  # pipes and newlines cannot break the table


# ---- integration


@pytest.fixture(autouse=True)
async def _free_installation(owner_db):
    """The installation id is globally unique; release it around each test."""
    await owner_db.execute("DELETE FROM integrations WHERE provider = 'github' AND external_id = $1", str(INSTALL))
    yield
    await owner_db.execute("DELETE FROM integrations WHERE provider = 'github' AND external_id = $1", str(INSTALL))


class FakeGitHub:
    def __init__(self, base_handler) -> None:
        self.base = base_handler
        self.comments: list[dict[str, object]] = []
        self.calls: list[tuple[str, str]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        p, m = req.url.path, req.method
        self.calls.append((m, p))
        if p == "/repos/acme/shop/pulls/7/files":
            return httpx.Response(
                200,
                json=[
                    {"filename": "app.py", "status": "modified"},
                    {"filename": "README.md", "status": "modified"},
                    {"filename": "gone.py", "status": "removed"},
                ],
            )
        if p == f"/repos/acme/shop/zipball/{HEAD_SHA}":
            return httpx.Response(200, content=make_zip(HEAD_FILES, prefix="acme-shop-aaaaaaa/"))
        if p == f"/repos/acme/shop/zipball/{BASE_SHA}":
            return httpx.Response(200, content=make_zip(BASE_FILES, prefix="acme-shop-bbbbbbb/"))
        if p == "/repos/acme/shop/issues/7/comments" and m == "GET":
            other = [{"id": 1, "body": "LGTM from a human"}]
            return httpx.Response(200, json=other + self.comments)
        if p == "/repos/acme/shop/issues/7/comments" and m == "POST":
            c = {"id": 1000 + len(self.comments), "body": json.loads(req.content)["body"]}
            self.comments.append(c)
            return httpx.Response(201, json=c)
        if p.startswith("/repos/acme/shop/issues/comments/") and m == "PATCH":
            cid = int(p.rsplit("/", 1)[1])
            c = next(x for x in self.comments if x["id"] == cid)
            c["body"] = json.loads(req.content)["body"]
            return httpx.Response(200, json=c)
        return self.base(req)


def pr_event(action: str, *, draft: bool = False, head: str = HEAD_SHA) -> bytes:
    return json.dumps(
        {
            "action": action,
            "installation": {"id": INSTALL},
            "repository": {"full_name": "acme/shop"},
            "pull_request": {
                "number": 7,
                "title": "Add run2",
                "draft": draft,
                "head": {"sha": head},
                "base": {"sha": BASE_SHA},
            },
        }
    ).encode()


async def send(client, body: bytes) -> None:
    r = await client.post(
        "/webhooks/github",
        content=body,
        headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": sign(body)},
    )
    assert r.status_code == 204, r.text


async def drain() -> None:
    for _ in range(200):
        if not pr_review._tasks:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("PR review did not finish")


async def reviews(u, pid) -> list[dict]:
    r = await u.client.get(f"/api/v1/projects/{pid}/reviews", headers=u.h())
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def link(client, u, pid, integ, review_prs: bool = True, repo: str = "acme/shop"):
    return await client.put(
        f"/api/v1/projects/{pid}/github",
        headers=u.h(),
        json={"integration_id": integ["id"], "repository": repo, "review_prs": review_prs},
    )


async def test_pull_request_review_end_to_end(client, make_user, github_app):  # noqa: F811
    from tests.test_github import handler

    fake = FakeGitHub(handler)
    gh.transport = httpx.MockTransport(fake)
    u = await make_user("prr")
    pid = await setup_project(u)
    integ = await connect(client, u)
    r = await link(client, u, pid, integ)
    assert r.status_code == 200, r.text
    proj = (await client.get(f"/api/v1/projects/{pid}", headers=u.h())).json()
    assert proj["settings"] == {
        "github": {"integration_id": integ["id"], "repository": "acme/shop", "review_prs": True}
    }

    await send(client, pr_event("opened"))
    await drain()
    items = await reviews(u, pid)
    assert len(items) == 1
    rev = items[0]
    assert rev["status"] == "completed", rev["error"]
    assert rev["profile"]["pull_request"] == {
        "repository": "acme/shop",
        "number": 7,
        "head": HEAD_SHA,
        "base": BASE_SHA,
        "title": "Add run2",
    }
    assert rev["coverage"]["files_analysed"] == 2  # app.py + README.md; untouched.py ignored
    findings = (await client.get(f"/api/v1/reviews/{rev['id']}/findings", headers=u.h())).json()
    got = sorted((f["rule_id"], e["path"], e.get("line")) for f in findings for e in f["evidence"])
    assert ("sec.eval", "app.py", 9) in got and ("sec.aws-access-key", "app.py", 7) in got
    assert all(p == "app.py" for _, p, _ in got)  # untouched.py's eval is not reported
    assert ("sec.eval", "app.py", 6) not in got and ("sec.aws-access-key", "app.py", 4) not in got

    posts = [c for c in fake.calls if c == ("POST", "/repos/acme/shop/issues/7/comments")]
    assert len(posts) == 1 and len(fake.comments) == 1
    first = fake.comments[0]
    assert gh.MARKER in str(first["body"]) and rev["id"] in str(first["body"])

    # A new commit: same comment is edited, a second review row records it.
    await send(client, pr_event("synchronize", head=HEAD_SHA))
    await drain()
    assert len(fake.comments) == 1
    assert ("PATCH", f"/repos/acme/shop/issues/comments/{first['id']}") in fake.calls
    assert len([c for c in fake.calls if c[0] == "POST" and c[1].endswith("/comments")]) == 1
    items = await reviews(u, pid)
    assert len(items) == 2 and all(i["status"] == "completed" for i in items)
    newest = max(items, key=lambda i: i["created_at"])
    assert newest["id"] in str(fake.comments[0]["body"])

    # Unlink removes the link; further events start nothing.
    assert (await client.delete(f"/api/v1/projects/{pid}/github", headers=u.h())).status_code == 204
    assert (await client.get(f"/api/v1/projects/{pid}", headers=u.h())).json()["settings"] == {}
    await send(client, pr_event("synchronize"))
    await drain()
    assert len(await reviews(u, pid)) == 2


async def test_opt_out_and_draft_start_no_review(client, make_user, github_app):  # noqa: F811
    from tests.test_github import handler

    fake = FakeGitHub(handler)
    gh.transport = httpx.MockTransport(fake)
    u = await make_user("prn")
    pid = await setup_project(u)
    integ = await connect(client, u)
    assert (await link(client, u, pid, integ, review_prs=False)).status_code == 200
    await send(client, pr_event("opened"))
    await drain()
    assert await reviews(u, pid) == []

    assert (await link(client, u, pid, integ, review_prs=True)).status_code == 200
    await send(client, pr_event("opened", draft=True))
    await send(client, pr_event("closed"))
    await drain()
    assert await reviews(u, pid) == []
    assert not any("/pulls/" in p or "/comments" in p for _, p in fake.calls)


async def test_link_rules(client, make_user, github_app):  # noqa: F811
    owner, viewer = await make_user("prl"), await make_user("prv")
    pid = await setup_project(owner)
    integ = await connect(client, owner)
    r = await link(client, owner, pid, integ, repo="acme/secret")
    assert r.status_code == 403  # not in the installation
    await _invite(client, owner, viewer, "read_only")
    denied = await link(client, viewer, pid, integ)
    assert denied.status_code == 403
    assert (await client.delete(f"/api/v1/projects/{pid}/github", headers=viewer.h())).status_code == 403
    proj = (await client.get(f"/api/v1/projects/{pid}", headers=viewer.h())).json()
    assert proj["settings"] == {}
    assert REPOS[0]["full_name"] == "acme/shop"
