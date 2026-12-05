"""Service interface for Slack account links, used by other domains (e.g. membership removal)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from acf.domains.audit.service import Actor, record
from acf.domains.integrations.models import SlackUserLink


async def remove_user_links(
    session: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, actor: Actor, ip: str | None, reason: str
) -> int:
    """Delete every Slack link of `user_id` in `org_id` (tenant already bound), one audit event per link."""
    rows = list(
        (
            await session.execute(
                select(SlackUserLink).where(SlackUserLink.organization_id == org_id, SlackUserLink.user_id == user_id)
            )
        ).scalars()
    )
    for r in rows:
        await session.delete(r)
        await record(
            session,
            org_id=org_id,
            actor=actor,
            action="slack.user_unlinked",
            resource_type="integration",
            resource_id=r.integration_id,
            details={"slack_user_id": r.slack_user_id, "user_id": str(user_id), "reason": reason},
            ip_address=ip,
        )
    return len(rows)
