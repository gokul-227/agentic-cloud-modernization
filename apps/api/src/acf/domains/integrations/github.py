"""GitHub App connector: app JWT, installation tokens, repository listing and snapshots,
webhook signature verification and signed install state. Tokens are minted per call and never
stored; only the installation id is persisted."""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any

import httpx
import jwt

from acf.config import Settings

# Tests inject an httpx.MockTransport here; production uses the network.
transport: httpx.AsyncBaseTransport | None = None
MAX_SNAPSHOT = 50_000_000


class GitHubNotConfigured(RuntimeError):
    pass


def configured(settings: Settings) -> bool:
    return bool(settings.github_app_id and settings.github_app_slug and settings.github_private_key)


def _client(settings: Settings, token: str | None = None) -> httpx.AsyncClient:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": settings.brand_name.replace(" ", "-"),
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.AsyncClient(
        base_url=settings.github_api_url,
        headers=headers,
        timeout=60,
        transport=transport,
        follow_redirects=True,
        max_redirects=3,
    )


def app_jwt(settings: Settings) -> str:
    if not configured(settings):
        raise GitHubNotConfigured("GitHub App is not registered for this platform")
    now = int(time.time())
    assert settings.github_private_key is not None
    return jwt.encode(
        {"iat": now - 60, "exp": now + 540, "iss": settings.github_app_id},
        settings.github_private_key.get_secret_value(),
        algorithm="RS256",
    )


async def installation(settings: Settings, installation_id: int) -> dict[str, Any]:
    async with _client(settings, app_jwt(settings)) as c:
        r = await c.get(f"/app/installations/{installation_id}")
        r.raise_for_status()
        return r.json()


async def installation_token(settings: Settings, installation_id: int) -> str:
    async with _client(settings, app_jwt(settings)) as c:
        r = await c.post(f"/app/installations/{installation_id}/access_tokens")
        r.raise_for_status()
        return str(r.json()["token"])


async def repositories(settings: Settings, installation_id: int) -> list[dict[str, Any]]:
    token = await installation_token(settings, installation_id)
    out: list[dict[str, Any]] = []
    async with _client(settings, token) as c:
        for page in range(1, 11):
            r = await c.get("/installation/repositories", params={"per_page": 100, "page": page})
            r.raise_for_status()
            repos = r.json().get("repositories", [])
            out += [
                {"full_name": x["full_name"], "private": x["private"], "default_branch": x.get("default_branch")}
                for x in repos
            ]
            if len(repos) < 100:
                break
    return out


async def snapshot(settings: Settings, installation_id: int, full_name: str, ref: str | None) -> bytes:
    token = await installation_token(settings, installation_id)
    buf = bytearray()
    async with _client(settings, token) as c:
        async with c.stream("GET", f"/repos/{full_name}/zipball" + (f"/{ref}" if ref else "")) as r:
            r.raise_for_status()
            async for chunk in r.aiter_bytes():
                buf += chunk
                if len(buf) > MAX_SNAPSHOT:
                    raise ValueError("Repository snapshot exceeds the size limit")
    return bytes(buf)


def verify_signature(settings: Settings, body: bytes, signature: str | None) -> bool:
    if not settings.github_webhook_secret or not signature or not signature.startswith("sha256="):
        return False
    expected = hmac.new(settings.github_webhook_secret.get_secret_value().encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.removeprefix("sha256="))


def sign_state(settings: Settings, org_id: str, user_id: str, audience: str = "github-install") -> str:
    """Signed, short-lived install state carrying org and user. `audience` separates providers so a
    state minted for one connector cannot be replayed on another's callback."""
    return jwt.encode(
        {"org": org_id, "sub": user_id, "exp": int(time.time()) + 900, "aud": audience},
        settings.state_secret.get_secret_value(),
        algorithm="HS256",
    )


def read_state(settings: Settings, state: str, audience: str = "github-install") -> dict[str, Any]:
    return jwt.decode(state, settings.state_secret.get_secret_value(), algorithms=["HS256"], audience=audience)


def manifest(settings: Settings, name: str) -> dict[str, Any]:
    """GitHub App manifest for one-click registration by the platform owner."""
    base = settings.public_api_url.rstrip("/")
    return {
        "name": name,
        "url": settings.public_base_url,
        "hook_attributes": {"url": f"{base}/webhooks/github", "active": not base.startswith("http://127.")},
        "redirect_url": f"{base}/api/v1/integrations/github/manifest-callback",
        "setup_url": f"{base}/api/v1/integrations/github/callback",
        "setup_on_update": True,
        "public": True,
        "default_permissions": {
            "contents": "read",
            "metadata": "read",
            "pull_requests": "write",
            "issues": "write",
            "checks": "write",
        },
        "default_events": ["pull_request", "issue_comment", "push", "installation_repositories"],
    }


async def pull_files(settings: Settings, installation_id: int, full_name: str, number: int) -> list[str]:
    token = await installation_token(settings, installation_id)
    files: list[str] = []
    async with _client(settings, token) as c:
        for page in range(1, 31):  # GitHub returns at most 3000 files
            r = await c.get(f"/repos/{full_name}/pulls/{number}/files", params={"per_page": 100, "page": page})
            r.raise_for_status()
            batch = r.json()
            files += [f["filename"] for f in batch if f.get("status") != "removed"]
            if len(batch) < 100:
                break
    return files


MARKER = "<!-- acf-pr-review -->"


async def upsert_comment(settings: Settings, installation_id: int, full_name: str, number: int, body: str) -> None:
    """Post the bot's review comment, or update its previous one on the same pull request."""
    token = await installation_token(settings, installation_id)
    async with _client(settings, token) as c:
        mine = None
        for page in range(1, 11):
            r = await c.get(f"/repos/{full_name}/issues/{number}/comments", params={"per_page": 100, "page": page})
            r.raise_for_status()
            batch = r.json()
            mine = next((x for x in batch if MARKER in (x.get("body") or "")), None)
            if mine or len(batch) < 100:
                break
        if mine:
            (await c.patch(f"/repos/{full_name}/issues/comments/{mine['id']}", json={"body": body})).raise_for_status()
        else:
            (await c.post(f"/repos/{full_name}/issues/{number}/comments", json={"body": body})).raise_for_status()
