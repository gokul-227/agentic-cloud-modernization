"""Public Git imports: direct archive download, async status, slimming, failure paths (network mocked)."""

import asyncio
import io
import stat
import zipfile

import httpx
import pytest

from acf.api.routers import reviews
from acf.domains.review import fetch
from tests.test_review_analyzers import SAMPLE, make_zip
from tests.test_reviews_api import setup_project, wait_review

calls: list[str] = []


async def handler(req: httpx.Request) -> httpx.Response:
    calls.append(str(req.url))
    path = req.url.path
    if req.url.host == "codeload.github.com" and path == "/acme/shop/zip/HEAD":
        await asyncio.sleep(0.3)  # a review started right away has to wait
        files = dict(SAMPLE) | {"node_modules/x/index.js": "x", "big.bin": "\x00" * 1_200_000}
        return httpx.Response(200, content=make_zip(files))
    if req.url.host == "codeload.github.com" and path == "/acme/huge/zip/HEAD":
        return httpx.Response(200, content=b"x" * 5000)
    if req.url.host == "codeload.github.com" and path == "/acme/slow/zip/HEAD":
        return httpx.Response(200, stream=SlowStream())
    if req.url.host == "codeload.github.com" and path == "/acme/evil/zip/HEAD":
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})
    if req.url.host == "gitlab.com" and path == "/grp/app/-/archive/dev/app-dev.zip":
        return httpx.Response(200, content=make_zip(SAMPLE, "app-dev/"))
    if path == "/acme/missing/zip/HEAD":
        await asyncio.sleep(0.5)  # still pending when the review starts
    return httpx.Response(404)


class SlowStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b"PK"
        await asyncio.sleep(5)
        yield b"..."


@pytest.fixture(autouse=True)
def mock_net(monkeypatch):
    calls.clear()
    fetch.transport = httpx.MockTransport(handler)
    monkeypatch.setattr(fetch.shutil, "which", lambda _: None)  # no git fallback in tests
    monkeypatch.setattr(reviews, "IMPORT_POLL_SECONDS", 0.05)
    yield
    fetch.transport = None


def test_parse_url():
    r = fetch.parse_url("https://github.com/OWASP/NodeGoat")
    assert r and r.archive_url() == "https://codeload.github.com/OWASP/NodeGoat/zip/HEAD"
    r = fetch.parse_url("https://github.com/a/b.git")
    assert r and r.repo == "b"
    r = fetch.parse_url("https://github.com/a/b/tree/release/1.x")
    assert r and r.archive_url().endswith("/zip/release/1.x") and r.name == "a/b@release/1.x"
    r = fetch.parse_url("https://gitlab.com/grp/app/-/tree/dev")
    assert r and r.archive_url() == "https://gitlab.com/grp/app/-/archive/dev/app-dev.zip"
    r = fetch.parse_url("https://bitbucket.org/ws/repo/src/main")
    assert r and r.archive_url() == "https://bitbucket.org/ws/repo/get/main.zip"
    for bad in ("http://github.com/a/b", "https://evil.com/a/b", "https://github.com/a/b/tree/../x", "file:///etc"):
        assert fetch.parse_url(bad) is None


def test_slim_zip_drops_vendored_binaries_symlinks_and_traversal():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("r/app.py", "print(1)")
        z.writestr("r/package-lock.json", "{" + " " * 1_100_000 + "}")  # large text is kept
        z.writestr("r/vendor/lib.go", "package x")
        z.writestr("r/model.bin", b"\x00" * 1_100_000)
        z.writestr("../escape.py", "x")
        link = zipfile.ZipInfo("r/link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(link, "/etc/passwd")
    names = zipfile.ZipFile(io.BytesIO(fetch.slim_zip(buf.getvalue()))).namelist()
    assert sorted(names) == ["r/app.py", "r/package-lock.json"]


def test_zip_tree_skips_git_and_symlinks(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("x")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("print(1)")
    (tmp_path / "link.py").symlink_to("/etc/passwd")
    names = zipfile.ZipFile(io.BytesIO(fetch.zip_tree(tmp_path, 10_000))).namelist()
    assert names == ["src/a.py"]


async def test_download_deadline_and_limits():
    with pytest.raises(fetch.FetchError) as e:
        await fetch.download_archive(fetch.parse_url("https://github.com/acme/slow"), 10_000, deadline=0.3)
    assert e.value.code == "git_fetch_timeout"
    with pytest.raises(fetch.FetchError) as e:
        await fetch.download_archive(fetch.parse_url("https://github.com/acme/huge"), 1000)
    assert e.value.status == 413
    with pytest.raises(fetch.FetchError) as e:
        await fetch.download_archive(fetch.parse_url("https://github.com/acme/evil"), 1000)
    assert e.value.detail == "Unexpected redirect"


async def wait_source(u, pid, sid):
    for _ in range(100):
        rows = (await u.client.get(f"/api/v1/projects/{pid}/sources", headers=u.h())).json()
        s = next(r for r in rows if r["id"] == sid)
        if s["status"] != "pending":
            return s
        await asyncio.sleep(0.05)
    raise AssertionError("import did not finish")


async def test_git_import_is_async_and_slimmed(client, make_user):
    u = await make_user("gitimp")
    pid = await setup_project(u)
    bad = await client.post(f"/api/v1/projects/{pid}/sources/git", headers=u.h(), json={"url": "https://x.io/a/b"})
    assert bad.status_code == 422
    r = await client.post(
        f"/api/v1/projects/{pid}/sources/git", headers=u.h(), json={"url": "https://github.com/acme/shop"}
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "pending" and body["kind"] == "git" and body["name"] == "acme/shop"
    assert body["origin_url"] == "https://github.com/acme/shop"
    s = await wait_source(u, pid, body["id"])
    assert s["status"] == "ready" and s["stats"]["method"] == "archive"
    assert s["stats"]["files"] == 4 and s["stats"]["skipped"] == 0 and s["size_bytes"] > 0
    assert calls == ["https://codeload.github.com/acme/shop/zip/HEAD"]  # no api.github.com hop

    gl = await client.post(
        f"/api/v1/projects/{pid}/sources/git", headers=u.h(), json={"url": "https://gitlab.com/grp/app/-/tree/dev"}
    )
    assert (await wait_source(u, pid, gl.json()["id"]))["status"] == "ready"


async def test_review_waits_for_pending_import(client, make_user):
    u = await make_user("gitwait")
    pid = await setup_project(u)
    r = await client.post(
        f"/api/v1/projects/{pid}/sources/git", headers=u.h(), json={"url": "https://github.com/acme/shop"}
    )
    assert r.json()["status"] == "pending"
    rv = await client.post(f"/api/v1/projects/{pid}/reviews", json={}, headers=u.h())
    assert rv.status_code == 202, rv.text
    done = await wait_review(u, rv.json()["id"])
    assert done["status"] == "completed", done


async def test_failed_import_fails_review(client, make_user):
    u = await make_user("gitfail")
    pid = await setup_project(u)
    r = await client.post(
        f"/api/v1/projects/{pid}/sources/git", headers=u.h(), json={"url": "https://github.com/acme/missing"}
    )
    sid = r.json()["id"]
    rv = await client.post(f"/api/v1/projects/{pid}/reviews", json={"source_ids": [sid]}, headers=u.h())
    assert rv.status_code == 202
    done = await wait_review(u, rv.json()["id"])
    assert done["status"] == "failed" and "not found" in done["error"]
    s = await wait_source(u, pid, sid)
    assert s["status"] == "failed" and s["stats"]["error_code"] == "repository_not_found"
    again = await client.post(f"/api/v1/projects/{pid}/reviews", json={"source_ids": [sid]}, headers=u.h())
    assert again.status_code == 422 and again.json()["code"] == "source_failed"
