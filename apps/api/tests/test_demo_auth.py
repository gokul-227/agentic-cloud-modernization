"""Demo passcode sign-in (auth_mode=demo)."""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Iterator

import pytest
from pydantic import SecretStr, ValidationError

from acf.config import Settings, get_settings


def _demo_settings(**kw: object) -> Settings:
    # Fake secrets are generated at runtime so nothing secret-looking lives in source.
    base: dict[str, object] = {
        "auth_mode": "demo",
        "demo_passcode": SecretStr(secrets.token_urlsafe(16)),
        "dev_token_secret": SecretStr(secrets.token_urlsafe(32)),
    }
    base.update(kw)
    return Settings(**base)  # type: ignore[arg-type]


@pytest.fixture
def override(app) -> Iterator:  # type: ignore[no-untyped-def]
    def _set(s: Settings) -> Settings:
        app.dependency_overrides[get_settings] = lambda: s
        return s

    yield _set
    app.dependency_overrides.pop(get_settings, None)


def _body(passcode: str) -> dict[str, str]:
    return {"email": f"demo-{uuid.uuid4().hex[:8]}@example.com", "name": "Demo", "passcode": passcode}


async def test_wrong_passcode_401(client, override):  # type: ignore[no-untyped-def]
    s = override(_demo_settings())
    wrong = s.demo_passcode.get_secret_value() + "x"  # type: ignore[union-attr]
    r = await client.post("/api/v1/auth/demo-token", json=_body(wrong))
    assert r.status_code == 401


async def test_right_passcode_works(client, override):  # type: ignore[no-untyped-def]
    s = override(_demo_settings())
    assert (await client.get("/api/v1/auth/config")).json() == {"mode": "demo"}
    passcode = s.demo_passcode.get_secret_value()  # type: ignore[union-attr]
    r = await client.post("/api/v1/auth/demo-token", json=_body(passcode))
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    me = await client.get(ME_PATH, headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200, me.text
    # The same token is rejected once the deployment is in workos mode.
    override(Settings(auth_mode="workos", workos_client_id="client_test"))
    me = await client.get(ME_PATH, headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 401


ME_PATH = "/api/v1/me"


@pytest.mark.parametrize("mode", ["dev", "workos"])
async def test_endpoint_404_outside_demo(client, override, mode):  # type: ignore[no-untyped-def]
    override(Settings(auth_mode=mode, workos_client_id="client_test"))
    r = await client.post("/api/v1/auth/demo-token", json=_body(secrets.token_urlsafe(16)))
    assert r.status_code == 404
    assert (await client.get("/api/v1/auth/config")).json() == {"mode": mode}


def test_demo_settings_validation():
    with pytest.raises(ValidationError):
        _demo_settings(demo_passcode=None)
    with pytest.raises(ValidationError):
        _demo_settings(demo_passcode=SecretStr("short"))
    with pytest.raises(ValidationError):
        _demo_settings(dev_token_secret=Settings.model_fields["dev_token_secret"].default)
    with pytest.raises(ValidationError):
        _demo_settings(dev_token_secret=SecretStr(secrets.token_hex(8)))
    assert _demo_settings(environment="production").auth_mode == "demo"
    assert _demo_settings(environment="staging").auth_mode == "demo"
    with pytest.raises(ValidationError):
        Settings(environment="production", auth_mode="dev")
