"""Import every model so Alembic and the metadata see all tables."""

from acf.domains.audit.models import AuditEvent
from acf.domains.identity.models import ApiKey, User
from acf.domains.integrations.models import FindingTicket, Integration, SlackLinkNonce, SlackUserLink
from acf.domains.review.models import Finding, ProductSource, Review
from acf.domains.review.shares import ReviewShare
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
    "Finding",
    "FindingTicket",
    "IdempotencyRecord",
    "Integration",
    "Invitation",
    "Membership",
    "Organization",
    "ProductSource",
    "Project",
    "Review",
    "ReviewShare",
    "Role",
    "RoleAssignment",
    "SlackLinkNonce",
    "SlackUserLink",
    "User",
    "Workspace",
]
