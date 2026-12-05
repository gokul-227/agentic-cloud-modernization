"""Credential sealing for connector tokens that must be kept (e.g. a Slack bot token).

Interim design: tokens are encrypted with an application-level Fernet key (ACF_ENCRYPTION_KEY,
held in Infisical) and stored in `integrations.credential_ref` as ``enc:v1:<fernet token>``. The
plaintext never reaches the database, logs or API responses. In production this moves to a
secrets manager (AWS Secrets Manager): `credential_ref` then holds the secret's ARN instead, and
`open_credential` resolves it. Rotating the key requires re-encrypting stored references.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from acf.config import Settings

PREFIX = "enc:v1:"


class CredentialError(RuntimeError):
    pass


def _fernet(settings: Settings) -> Fernet:
    if not settings.encryption_key:
        raise CredentialError("ACF_ENCRYPTION_KEY is not configured")
    try:
        return Fernet(settings.encryption_key.get_secret_value().encode())
    except ValueError as exc:
        raise CredentialError("ACF_ENCRYPTION_KEY is not a valid Fernet key") from exc


def seal(settings: Settings, secret: str) -> str:
    return PREFIX + _fernet(settings).encrypt(secret.encode()).decode()


def open_credential(settings: Settings, ref: str | None) -> str:
    if not ref or not ref.startswith(PREFIX):
        raise CredentialError("Unsupported credential reference")
    try:
        return _fernet(settings).decrypt(ref.removeprefix(PREFIX).encode()).decode()
    except InvalidToken as exc:
        raise CredentialError("Credential could not be decrypted (wrong or rotated key)") from exc
