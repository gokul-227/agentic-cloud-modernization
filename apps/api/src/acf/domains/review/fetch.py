"""Fetch public repository snapshots quickly and safely.

Strategy (nothing from the repository is ever executed):
  1. Download the host's archive endpoint directly (GitHub codeload, GitLab ``/-/archive``, Bitbucket
     ``/get``) over HTTPS, streamed, with a byte cap and one wall-clock deadline for the whole transfer.
     Going straight to codeload skips the api.github.com redirect hop (and its 60/h anonymous rate limit).
  2. If the archive endpoint is unavailable (5xx / network error) and a ``git`` binary exists, fall back to
     ``git clone --depth 1 --filter=blob:limit=1m --single-branch`` with hooks, submodules and non-HTTPS
     protocols disabled, under the same deadline, and zip the working tree.
  3. Either way the archive is slimmed before storage: vendored/build directories, symlinks, unsafe paths
     and files above the analyser's size limit are dropped, so reviews load less data later.
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import shutil
import stat
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

import httpx

from acf.domains.review.analyzers.base import MAX_FILE_BYTES, MAX_MEMBERS, MAX_RATIO, SKIP_DIRS, _safe_name

DEADLINE_SECONDS = 90.0
CONNECT_TIMEOUT = 10.0
READ_TIMEOUT = 30.0
ALLOWED_HOSTS = {"github.com", "codeload.github.com", "gitlab.com", "bitbucket.org"}
_SEG = r"[A-Za-z0-9_.-]+"
_URL = re.compile(
    rf"^https://(?P<host>github\.com|gitlab\.com|bitbucket\.org)/(?P<owner>{_SEG})/(?P<repo>{_SEG}?)(?:\.git)?"
    r"(?:/(?:-/)?(?:tree|src)/(?P<ref>[\w./-]+))?/?$"
)
transport: httpx.AsyncBaseTransport | None = None  # tests inject a MockTransport


class FetchError(Exception):
    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail


@dataclass(frozen=True)
class RepoRef:
    host: str
    owner: str
    repo: str
    ref: str | None

    @property
    def name(self) -> str:
        return f"{self.owner}/{self.repo}" + (f"@{self.ref}" if self.ref else "")

    @property
    def origin(self) -> str:
        return f"https://{self.host}/{self.owner}/{self.repo}"

    def archive_url(self) -> str:
        ref = self.ref or "HEAD"
        if self.host == "github.com":
            return f"https://codeload.github.com/{self.owner}/{self.repo}/zip/{ref}"
        if self.host == "gitlab.com":
            leaf = ref.replace("/", "-")
            return f"https://gitlab.com/{self.owner}/{self.repo}/-/archive/{ref}/{self.repo}-{leaf}.zip"
        return f"https://bitbucket.org/{self.owner}/{self.repo}/get/{ref}.zip"


def parse_url(url: str) -> RepoRef | None:
    m = _URL.match(url.strip())
    if not m or ".." in (m["ref"] or ""):
        return None
    return RepoRef(m["host"], m["owner"], m["repo"], m["ref"])


async def download_archive(ref: RepoRef, limit: int, deadline: float = DEADLINE_SECONDS) -> bytes:
    """Stream the host's zip archive, enforcing the byte cap and an overall deadline."""
    buf = bytearray()
    timeout = httpx.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT)
    try:
        async with asyncio.timeout(deadline):
            async with httpx.AsyncClient(
                timeout=timeout, follow_redirects=True, max_redirects=3, transport=transport
            ) as client:
                async with client.stream("GET", ref.archive_url()) as r:
                    if r.url.host not in ALLOWED_HOSTS:
                        raise FetchError(502, "git_fetch_failed", "Unexpected redirect")
                    if r.status_code in (401, 403, 404):
                        raise FetchError(404, "repository_not_found", "Repository not found or not public")
                    if r.status_code >= 400:
                        raise FetchError(502, "git_fetch_failed", f"The Git host returned {r.status_code}")
                    declared = int(r.headers.get("content-length") or 0)
                    if declared > limit:
                        raise FetchError(413, "too_large", "Repository snapshot exceeds the size limit")
                    async for chunk in r.aiter_bytes():
                        buf += chunk
                        if len(buf) > limit:
                            raise FetchError(413, "too_large", "Repository snapshot exceeds the size limit")
    except TimeoutError as exc:
        raise FetchError(504, "git_fetch_timeout", f"Download took longer than {int(deadline)}s") from exc
    except httpx.HTTPError as exc:
        raise FetchError(502, "git_fetch_failed", "Could not download the repository") from exc
    return bytes(buf)


async def clone_snapshot(ref: RepoRef, limit: int, deadline: float = DEADLINE_SECONDS) -> bytes:
    """Shallow, blob-filtered clone as a fallback. Never checks out submodules or runs hooks."""
    git = shutil.which("git")
    if not git:
        raise FetchError(502, "git_fetch_failed", "Archive download failed and git is not available")
    with tempfile.TemporaryDirectory(prefix="acf-clone-") as tmp:
        dest = Path(tmp) / "repo"
        args = [
            git,
            "-c", "core.hooksPath=/dev/null",
            "-c", "protocol.allow=never",
            "-c", "protocol.https.allow=always",
            "-c", "core.symlinks=false",
            "-c", "credential.helper=",
            "clone", "--quiet", "--depth", "1", "--filter=blob:limit=1m", "--single-branch", "--no-tags",
            "--no-recurse-submodules",
        ]  # fmt: skip
        if ref.ref:
            args += ["--branch", ref.ref]
        args += ["--", ref.origin + ".git", str(dest)]
        env = {"PATH": os.environ.get("PATH", ""), "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1", "HOME": tmp}
        proc = await asyncio.create_subprocess_exec(
            *args, env=env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
        try:
            async with asyncio.timeout(deadline):
                _, err = await proc.communicate()
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise FetchError(504, "git_fetch_timeout", f"Clone took longer than {int(deadline)}s") from exc
        if proc.returncode != 0:
            msg = err.decode(errors="replace").lower()
            if "not found" in msg or "authentication" in msg or "could not read username" in msg:
                raise FetchError(404, "repository_not_found", "Repository not found or not public")
            raise FetchError(502, "git_fetch_failed", "git clone failed")
        return await asyncio.to_thread(zip_tree, dest, limit)


def zip_tree(root: Path, limit: int) -> bytes:
    """Zip a checked-out tree, skipping .git, vendored dirs and symlinks (slim_zip drops large binaries)."""
    out = io.BytesIO()
    total = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not os.path.islink(os.path.join(dirpath, d))]
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                st = os.lstat(full)
                if not stat.S_ISREG(st.st_mode):
                    continue
                total += st.st_size
                if total > limit:
                    raise FetchError(413, "too_large", "Repository snapshot exceeds the size limit")
                zf.write(full, os.path.relpath(full, root))
    return out.getvalue()


def slim_zip(data: bytes) -> bytes:
    """Rewrite an archive keeping only members the analysers can use. Raises zipfile.BadZipFile."""
    src = zipfile.ZipFile(io.BytesIO(data))
    infos = [i for i in src.infolist() if not i.is_dir()]
    if len(infos) > MAX_MEMBERS:
        return data  # let load_zip report the limit
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in infos:
            name = _safe_name(info.filename)
            if name is None or stat.S_ISLNK(info.external_attr >> 16):
                continue
            if any(p in SKIP_DIRS for p in name.split("/")[:-1]):
                continue
            if info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
                continue
            raw = src.read(info)
            if info.file_size > MAX_FILE_BYTES and b"\x00" in raw[:8000]:
                continue  # large binary: never analysed (large text such as lockfiles is kept for inventory)
            dst.writestr(zipfile.ZipInfo(name, info.date_time), raw, zipfile.ZIP_DEFLATED)
    return out.getvalue()


async def fetch_snapshot(ref: RepoRef, limit: int, deadline: float = DEADLINE_SECONDS) -> tuple[bytes, str]:
    """Return (slimmed zip bytes, method). Not-found and too-large errors are final; others try git."""
    start = time.monotonic()
    try:
        data, method = await download_archive(ref, limit, deadline), "archive"
    except FetchError as exc:
        if exc.status in (404, 413) or not shutil.which("git"):
            raise
        remaining = max(5.0, deadline - (time.monotonic() - start))
        data, method = await clone_snapshot(ref, limit, remaining), "clone"
    try:
        return await asyncio.to_thread(slim_zip, data), method
    except zipfile.BadZipFile as exc:
        raise FetchError(422, "invalid_archive", "Not a valid zip archive") from exc
