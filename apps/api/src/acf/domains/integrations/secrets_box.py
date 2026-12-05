"""Encrypt connector credentials at rest (Fernet, key from ACF_ENCRYPTION_KEY). Sealed values are
stored as `enc:v1:<fernet token>`; plaintext tokens never reach the database or the logs."""

from __future__ import annotations

import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from acf.config import Settings

PREFIX = "enc:v1:"
LEGACY_KEY = "value"


class SecretsBoxError(RuntimeError):
    pass


def configured(settings: Settings) -> bool:
    return settings.encryption_key is not None


def _fernet(settings: Settings) -> Fernet:
    if settings.encryption_key is None:
        raise SecretsBoxError("ACF_ENCRYPTION_KEY is not configured")
    try:
        return Fernet(settings.encryption_key.get_secret_value().encode())
    except ValueError:
        raise SecretsBoxError("ACF_ENCRYPTION_KEY is not a valid Fernet key") from None


def seal(settings: Settings, value: dict[str, Any]) -> str:
    return PREFIX + _fernet(settings).encrypt(json.dumps(value, separators=(",", ":")).encode()).decode()


def open_sealed(settings: Settings, ref: str | None) -> dict[str, Any]:
    if not ref or not ref.startswith(PREFIX):
        raise SecretsBoxError("credential is not sealed with a supported version")
    try:
        raw = _fernet(settings).decrypt(ref.removeprefix(PREFIX).encode()).decode()
    except InvalidToken:
        raise SecretsBoxError("credential cannot be decrypted with the configured key") from None
    try:
        value = json.loads(raw)
    except ValueError:
        value = None
    # Legacy format (early Slack connector): a bare token string was sealed instead of a JSON object.
    return value if isinstance(value, dict) else {LEGACY_KEY: raw}


def open_token(settings: Settings, ref: str | None, key: str) -> str:
    """Return one token from a sealed bundle, accepting the legacy bare-string format."""
    bundle = open_sealed(settings, ref)
    token = bundle.get(key, bundle.get(LEGACY_KEY))
    if not isinstance(token, str) or not token:
        raise SecretsBoxError(f"sealed credential has no {key}")
    return token
