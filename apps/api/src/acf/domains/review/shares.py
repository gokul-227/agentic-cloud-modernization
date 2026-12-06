"""Read-only share links for a review report.

The link carries a random 256-bit token; only its SHA-256 is stored, so a database read never
reveals a usable link. Links expire (at most 30 days) and can be revoked. Unauthenticated
requests resolve the token through the narrow SECURITY DEFINER function ``acf.find_review_share``
and then read the report under normal row-level security for the owning organization.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from acf.db import Base, TimestampMixin

TOKEN_PREFIX = "rsh_"  # noqa: S105 - a public prefix, not a credential
MAX_DAYS = 30


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class ReviewShare(TimestampMixin, Base):
    __tablename__ = "review_shares"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "review_id"],
            ["reviews.organization_id", "reviews.id"],
            ondelete="CASCADE",
            name="fk_review_shares_review",
        ),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    review_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_hint: Mapped[str] = mapped_column(String(12))  # last characters, to tell links apart
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    access_count: Mapped[int] = mapped_column(Integer, default=0)
