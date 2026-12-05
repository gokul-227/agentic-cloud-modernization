from __future__ import annotations

import pytest
from pydantic import ValidationError

from acf.config import Settings
from acf.logging import redact
from acf.rbac import BUILTIN_ROLES, P, can_grant


def test_redaction():
    assert "ghp_" in redact("token ghp_abcdefghijklmnopqrstuvwxyz123456") and "abcdefghij" not in redact(
        "token ghp_abcdefghijklmnopqrstuvwxyz123456"
    )
    assert "s3cr3t" not in redact("password=s3cr3t&x=1")
    assert "AKIA[REDACTED]" in redact("AKIAABCDEFGHIJKLMNOP")


def test_production_refuses_dev_auth():
    with pytest.raises(ValidationError):
        Settings(environment="production", auth_mode="dev")
    with pytest.raises(ValidationError):
        Settings(environment="production", auth_mode="workos", workos_client_id=None)


def test_role_matrix():
    assert len(BUILTIN_ROLES) == 11  # + platform Super Admin flag = the spec's twelve roles
    assert P.APPROVAL_CRITICAL in BUILTIN_ROLES["cto"].permissions
    assert P.APPROVAL_CRITICAL not in BUILTIN_ROLES["developer"].permissions
    assert not can_grant(BUILTIN_ROLES["org_admin"].permissions, BUILTIN_ROLES["org_owner"].permissions)
    assert can_grant(BUILTIN_ROLES["org_admin"].permissions, BUILTIN_ROLES["developer"].permissions)
