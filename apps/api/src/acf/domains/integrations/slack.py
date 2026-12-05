"""Slack app connector: OAuth v2 install, request-signature verification and chat.postMessage.

The bot token returned by the OAuth exchange is sealed (see `secrets_box.py`) before it is stored;
only the workspace (team) id is used to map events to an organization."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from acf.config import Settings

# Tests inject an httpx.MockTransport here; production uses the network.
transport: httpx.AsyncBaseTransport | None = None
BOT_SCOPES = ("app_mentions:read", "chat:write", "commands", "im:history", "im:write")
MAX_SKEW = 300  # seconds; Slack recommends rejecting requests older than five minutes
STATE_AUDIENCE = "slack-install"


class SlackError(RuntimeError):
    pass


def configured(settings: Settings) -> bool:
    return bool(
        settings.slack_client_id
        and settings.slack_client_secret
        and settings.slack_signing_secret
        and settings.encryption_key
    )


def redirect_uri(settings: Settings) -> str:
    return settings.public_api_url.rstrip("/") + "/api/v1/integrations/slack/callback"


def authorize_url(settings: Settings, state: str) -> str:
    q = {
        "client_id": settings.slack_client_id,
        "scope": ",".join(BOT_SCOPES),
        "state": state,
        "redirect_uri": redirect_uri(settings),
    }
    return "https://slack.com/oauth/v2/authorize?" + urlencode(q)


def _client(settings: Settings) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=settings.slack_api_url, timeout=30, transport=transport)


async def oauth_access(settings: Settings, code: str) -> dict[str, Any]:
    assert settings.slack_client_secret is not None
    async with _client(settings) as c:
        r = await c.post(
            "/oauth.v2.access",
            data={
                "client_id": settings.slack_client_id or "",
                "client_secret": settings.slack_client_secret.get_secret_value(),
                "code": code,
                "redirect_uri": redirect_uri(settings),
            },
        )
    r.raise_for_status()
    d = r.json()
    if not d.get("ok"):
        raise SlackError(str(d.get("error", "oauth_failed")))
    return d


async def post_message(settings: Settings, token: str, channel: str, text: str, thread_ts: str | None = None) -> None:
    body: dict[str, Any] = {"channel": channel, "text": text, "unfurl_links": False}
    if thread_ts:
        body["thread_ts"] = thread_ts
    async with _client(settings) as c:
        r = await c.post("/chat.postMessage", json=body, headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    d = r.json()
    if not d.get("ok"):
        raise SlackError(str(d.get("error", "post_failed")))


def verify_signature(
    settings: Settings, body: bytes, timestamp: str | None, signature: str | None, now: float | None = None
) -> bool:
    """Slack v0 signing: HMAC-SHA256 over ``v0:{timestamp}:{body}`` with the signing secret."""
    if not settings.slack_signing_secret or not timestamp or not signature or not signature.startswith("v0="):
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    if abs((now if now is not None else time.time()) - ts) > MAX_SKEW:
        return False
    base = b"v0:" + timestamp.encode() + b":" + body
    expected = (
        "v0=" + hmac.new(settings.slack_signing_secret.get_secret_value().encode(), base, hashlib.sha256).hexdigest()
    )
    return hmac.compare_digest(expected, signature)


def escape(text: str) -> str:
    """Escape untrusted text for Slack mrkdwn (prevents injected mentions and links)."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


LINK_AUDIENCE = "slack-link"
LINK_TTL = 900  # seconds


def sign_link_token(settings: Settings, org_id: str, integration_id: str, slack_user_id: str) -> str:
    """One-time token that lets a Slack user link their Slack account to a platform account.
    Audience-bound (cannot be replayed as an install state), 15 minutes, single use via `nonce`."""
    return jwt.encode(
        {
            "org": org_id,
            "iid": integration_id,
            "suid": slack_user_id,
            "nonce": secrets.token_urlsafe(24),
            "exp": int(time.time()) + LINK_TTL,
            "aud": LINK_AUDIENCE,
        },
        settings.state_secret.get_secret_value(),
        algorithm="HS256",
    )


def read_link_token(settings: Settings, token: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        settings.state_secret.get_secret_value(),
        algorithms=["HS256"],
        audience=LINK_AUDIENCE,
        options={"require": ["exp", "aud", "org", "iid", "suid", "nonce"]},
    )


def link_url(settings: Settings, token: str) -> str:
    return f"{settings.public_base_url.rstrip('/')}/app/link-slack/?" + urlencode({"token": token})
