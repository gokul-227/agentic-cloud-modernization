from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from acf.db import Base, TimestampMixin


class Integration(TimestampMixin, Base):
    """An installed connector. Holds configuration and a *reference* to credentials (never the secret)."""

    __tablename__ = "integrations"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_integrations_org_id"),
        UniqueConstraint("organization_id", "provider", "external_id", name="uq_integrations_external"),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(200))  # e.g. GitHub installation id
    display_name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | suspended | revoked | error
    config: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    credential_ref: Mapped[str | None] = mapped_column(String(300))
    installed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
