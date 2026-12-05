"""Signed, short-lived install state shared by every connector's install/callback flow. The state
carries the organization and user that started the flow; the audience binds it to one provider."""

from __future__ import annotations

import time
from typing import Any

import jwt

from acf.config import Settings

TTL_SECONDS = 900


def sign_state(settings: Settings, org_id: str, user_id: str, audience: str) -> str:
    return jwt.encode(
        {"org": org_id, "sub": user_id, "exp": int(time.time()) + TTL_SECONDS, "aud": audience},
        settings.state_secret.get_secret_value(),
        algorithm="HS256",
    )


def read_state(settings: Settings, state: str, audience: str) -> dict[str, Any]:
    """Raises jwt.PyJWTError when forged, expired or issued for another provider."""
    return jwt.decode(state, settings.state_secret.get_secret_value(), algorithms=["HS256"], audience=audience)
