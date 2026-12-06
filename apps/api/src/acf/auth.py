"""Authentication: identity-provider tokens (WorkOS AuthKit in production, signed dev tokens
locally) and organization API keys.

Production never accepts dev tokens: Settings refuses auth_mode=dev outside development/test.
auth_mode=demo (public demo deployments) issues the same HS256 tokens, but only after a shared
passcode check, and requires a non-default signing secret.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from acf.config import Settings
from acf.errors import Unauthorized

API_KEY_PREFIX = "acf_"


@dataclass(frozen=True)
class Identity:
    """Who is calling. Exactly one of user_id / api_key_id is set."""

    kind: str  # "user" | "api_key"
    user_id: uuid.UUID | None = None
    api_key_id: uuid.UUID | None = None
    api_key_org_id: uuid.UUID | None = None
    api_key_role: str | None = None
    email: str | None = None
    claims: dict[str, object] = field(default_factory=dict)

    @property
    def principal(self) -> str:
        return f"user:{self.user_id}" if self.kind == "user" else f"key:{self.api_key_id}"


# ---------------------------------------------------------------- dev tokens
def issue_dev_token(settings: Settings, *, subject: str, email: str, name: str) -> str:
    if settings.auth_mode not in ("dev", "demo"):
        raise Unauthorized("Dev tokens are disabled")
    now = datetime.now(UTC)
    payload = {
        "iss": "acf-dev",
        "sub": subject,
        "email": email,
        "name": name,
        "iat": now,
        "exp": now + timedelta(seconds=settings.access_token_ttl_seconds),
    }
    return jwt.encode(payload, settings.dev_token_secret.get_secret_value(), algorithm="HS256")


def _decode_dev(settings: Settings, token: str) -> dict[str, object]:
    return jwt.decode(
        token,
        settings.dev_token_secret.get_secret_value(),
        algorithms=["HS256"],
        issuer="acf-dev",
        options={"require": ["exp", "sub", "iss"]},
    )


# ---------------------------------------------------------------- WorkOS AuthKit
@lru_cache(maxsize=4)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=3600)


def _decode_workos(settings: Settings, token: str) -> dict[str, object]:
    if not settings.workos_client_id:
        raise Unauthorized("Identity provider not configured")
    jwks = _jwks_client(f"{settings.workos_issuer}/sso/jwks/{settings.workos_client_id}")
    key = jwks.get_signing_key_from_jwt(token)
    return jwt.decode(token, key.key, algorithms=["RS256"], options={"require": ["exp", "sub"]})


async def authenticate_bearer(settings: Settings, session: AsyncSession, token: str) -> Identity:
    if token.startswith(API_KEY_PREFIX):
        return await _authenticate_api_key(session, token)
    try:
        claims = (
            _decode_dev(settings, token) if settings.auth_mode in ("dev", "demo") else _decode_workos(settings, token)
        )
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid or expired token") from exc
    subject = str(claims["sub"])
    email = str(claims.get("email") or "")
    if not email:
        raise Unauthorized("Token has no email claim")
    name = str(claims.get("name") or email.split("@")[0])
    user_id = (
        await session.execute(text("SELECT acf.resolve_user(:s, :e, :n)"), {"s": subject, "e": email, "n": name})
    ).scalar_one()
    return Identity(kind="user", user_id=user_id, email=email.lower(), claims=claims)


# ---------------------------------------------------------------- API keys
def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    """Return (full_key, prefix, sha256). The full key is shown to the user exactly once."""
    prefix = API_KEY_PREFIX + secrets.token_hex(4)
    full = f"{prefix}_{secrets.token_urlsafe(32)}"
    return full, prefix, hash_secret(full)


async def _authenticate_api_key(session: AsyncSession, token: str) -> Identity:
    prefix = token.split("_", 2)
    if len(prefix) < 3:
        raise Unauthorized("Malformed API key")
    row = (
        (await session.execute(text("SELECT * FROM acf.resolve_api_key(:p)"), {"p": f"{prefix[0]}_{prefix[1]}"}))
        .mappings()
        .first()
    )
    if row is None or not hmac.compare_digest(row["secret_hash"], hash_secret(token)):
        raise Unauthorized("Invalid API key")
    now = datetime.now(UTC)
    if row["revoked_at"] is not None or (row["expires_at"] is not None and row["expires_at"] < now):
        raise Unauthorized("API key revoked or expired")
    return Identity(
        kind="api_key", api_key_id=row["id"], api_key_org_id=row["organization_id"], api_key_role=row["role_key"]
    )
