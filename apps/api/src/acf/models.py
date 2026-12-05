"""Import every model so Alembic and the metadata see all tables."""

from acf.domains.audit.models import AuditEvent
from acf.domains.identity.models import ApiKey, User
from acf.domains.tenancy.models import (
    IdempotencyRecord,
    Invitation,
    Membership,
    Organization,
    Role,
    RoleAssignment,
)
from acf.domains.workspace.models import Environment, Project, Workspace

__all__ = [
    "ApiKey",
    "AuditEvent",
    "Environment",
    "IdempotencyRecord",
    "Invitation",
    "Membership",
    "Organization",
    "Project",
    "Role",
    "RoleAssignment",
    "User",
    "Workspace",
]
