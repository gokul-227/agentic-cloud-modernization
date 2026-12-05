"""Role-based access control.

Permissions are `<resource>:<action>` strings. Built-in roles (the twelve roles in MASTER_SPEC
M1) are defined here in code so they cannot drift between tenants; organizations may add custom
roles stored in the `roles` table.

Effective permissions for a scope = organization role ∪ roles assigned on that workspace/project
(and on the workspace that contains the project). Super Admin is a platform flag, not a tenant
role, and never bypasses row-level security: platform administration goes through dedicated,
audited endpoints (later phase).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class P(StrEnum):
    ORG_READ = "org:read"
    ORG_UPDATE = "org:update"
    ORG_DELETE = "org:delete"
    MEMBERS_READ = "members:read"
    MEMBERS_MANAGE = "members:manage"
    ROLES_MANAGE = "roles:manage"
    APIKEYS_MANAGE = "apikeys:manage"
    AUDIT_READ = "audit:read"
    BILLING_MANAGE = "billing:manage"
    WORKSPACE_READ = "workspace:read"
    WORKSPACE_CREATE = "workspace:create"
    WORKSPACE_UPDATE = "workspace:update"
    WORKSPACE_DELETE = "workspace:delete"
    PROJECT_READ = "project:read"
    PROJECT_CREATE = "project:create"
    PROJECT_UPDATE = "project:update"
    PROJECT_DELETE = "project:delete"
    ENVIRONMENT_MANAGE = "environment:manage"
    INTEGRATION_READ = "integration:read"
    INTEGRATION_MANAGE = "integration:manage"
    REPO_ANALYZE = "repository:analyze"
    CLOUD_READ = "cloud:read"
    CLOUD_WRITE = "cloud:write"
    ARCHITECTURE_MANAGE = "architecture:manage"
    MIGRATION_MANAGE = "migration:manage"
    TASK_CREATE = "task:create"
    AGENT_RUN = "agent:run"
    AGENT_MANAGE = "agent:manage"
    PR_REVIEW = "pr:review"
    APPROVAL_STANDARD = "approval:standard"
    APPROVAL_CRITICAL = "approval:critical"
    DATA_ENG_MANAGE = "data_engineering:manage"
    SECURITY_MANAGE = "security:manage"
    REPORTS_READ = "reports:read"


ALL: frozenset[str] = frozenset(p.value for p in P)
_READ = frozenset(
    p.value for p in (P.ORG_READ, P.MEMBERS_READ, P.WORKSPACE_READ, P.PROJECT_READ, P.INTEGRATION_READ, P.REPORTS_READ)
)
_ENGINEER = _READ | {P.TASK_CREATE, P.AGENT_RUN, P.REPO_ANALYZE, P.APPROVAL_STANDARD, P.PR_REVIEW}


@dataclass(frozen=True)
class BuiltinRole:
    key: str
    name: str
    permissions: frozenset[str]


def _r(key: str, name: str, perms: frozenset[str] | set[str]) -> BuiltinRole:
    return BuiltinRole(key, name, frozenset(str(p) for p in perms))


BUILTIN_ROLES: dict[str, BuiltinRole] = {
    r.key: r
    for r in (
        _r("org_owner", "Organization Owner", ALL),
        _r("org_admin", "Organization Admin", ALL - {P.ORG_DELETE, P.BILLING_MANAGE}),
        _r(
            "cto",
            "CTO",
            _ENGINEER
            | {
                P.AUDIT_READ,
                P.APPROVAL_CRITICAL,
                P.WORKSPACE_CREATE,
                P.PROJECT_CREATE,
                P.CLOUD_READ,
                P.ARCHITECTURE_MANAGE,
                P.MIGRATION_MANAGE,
                P.AGENT_MANAGE,
            },
        ),
        _r(
            "cloud_architect",
            "Cloud Architect",
            _ENGINEER
            | {
                P.CLOUD_READ,
                P.ARCHITECTURE_MANAGE,
                P.MIGRATION_MANAGE,
                P.PROJECT_CREATE,
                P.PROJECT_UPDATE,
                P.ENVIRONMENT_MANAGE,
            },
        ),
        _r(
            "software_architect",
            "Software Architect",
            _ENGINEER | {P.ARCHITECTURE_MANAGE, P.PROJECT_CREATE, P.PROJECT_UPDATE, P.AGENT_MANAGE},
        ),
        _r("developer", "Developer", _ENGINEER),
        _r(
            "devops_engineer",
            "DevOps Engineer",
            _ENGINEER | {P.CLOUD_READ, P.INTEGRATION_MANAGE, P.ENVIRONMENT_MANAGE, P.MIGRATION_MANAGE},
        ),
        _r("data_engineer", "Data Engineer", _ENGINEER | {P.DATA_ENG_MANAGE, P.CLOUD_READ}),
        _r(
            "security_engineer",
            "Security Engineer",
            _READ
            | {P.AUDIT_READ, P.SECURITY_MANAGE, P.PR_REVIEW, P.APPROVAL_STANDARD, P.APPROVAL_CRITICAL, P.CLOUD_READ},
        ),
        _r("reviewer", "Reviewer", _READ | {P.PR_REVIEW, P.APPROVAL_STANDARD}),
        _r("read_only", "Read-only User", _READ),
    )
}
# Spec lists twelve roles; the twelfth, Super Admin, is the platform flag users.is_platform_admin.


# A role may only grant roles whose permissions are a subset of its own (no escalation).
def can_grant(granter_permissions: frozenset[str], target_permissions: frozenset[str]) -> bool:
    return target_permissions <= granter_permissions


def role_permissions(role_key: str, custom_roles: dict[str, frozenset[str]] | None = None) -> frozenset[str]:
    if role_key in BUILTIN_ROLES:
        return BUILTIN_ROLES[role_key].permissions
    if custom_roles and role_key in custom_roles:
        return custom_roles[role_key] & ALL
    return frozenset()
