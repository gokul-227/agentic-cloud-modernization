from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from acf.db import Base, TimestampMixin


class Integration(TimestampMixin, Base):
    """An installed connector. Holds configuration and a *reference* to credentials (never the secret)."""

    __tablename__ = "integrations"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_integrations_org_id"),
        UniqueConstraint("provider", "external_id", name="uq_integrations_provider_external"),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(200))  # e.g. GitHub installation id
    display_name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | suspended | revoked | error
    config: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    credential_ref: Mapped[str | None] = mapped_column(Text)  # reference, or enc:v1 sealed tokens (secrets_box)
    installed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FindingTicket(TimestampMixin, Base):
    """A ticket created in an external tracker from a review finding. One per finding + integration."""

    __tablename__ = "finding_tickets"
    __table_args__ = (
        UniqueConstraint("organization_id", "finding_id", "integration_id", name="uq_finding_tickets_finding_integ"),
        ForeignKeyConstraint(
            ["organization_id", "finding_id"],
            ["review_findings.organization_id", "review_findings.id"],
            ondelete="CASCADE",
            name="fk_finding_tickets_finding",
        ),
        ForeignKeyConstraint(
            ["organization_id", "integration_id"],
            ["integrations.organization_id", "integrations.id"],
            ondelete="CASCADE",
            name="fk_finding_tickets_integration",
        ),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    integration_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    provider: Mapped[str] = mapped_column(String(32))
    target: Mapped[str] = mapped_column(String(100))  # Jira project key / Linear team id
    external_key: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(String(500))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
