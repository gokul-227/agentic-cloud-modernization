"""Append-only, hash-chained audit trail.

Each event's hash covers the previous event's hash plus a canonical JSON of its own fields, so
any later modification or deletion breaks the chain for that organization. Appends for one
organization are serialized with a transaction-scoped advisory lock.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from acf.domains.audit.models import AuditEvent
from acf.logging import request_id_var

GENESIS = "0" * 64


@dataclass(frozen=True)
class Actor:
    type: str  # user | api_key | agent | system
    id: str
    on_behalf_of: uuid.UUID | None = None


def _canonical(
    org_id: uuid.UUID,
    actor: Actor,
    action: str,
    resource_type: str,
    resource_id: str | None,
    details: dict[str, Any],
    prev_hash: str,
) -> str:
    return json.dumps(
        {
            "org": str(org_id),
            "actor": [actor.type, actor.id, str(actor.on_behalf_of) if actor.on_behalf_of else None],
            "action": action,
            "resource": [resource_type, resource_id],
            "details": details,
            "prev": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


async def record(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    actor: Actor,
    action: str,
    resource_type: str,
    resource_id: str | uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> AuditEvent:
    details = details or {}
    rid = str(resource_id) if resource_id is not None else None
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('audit:' || :org))"), {"org": str(org_id)})
    prev = (
        await session.execute(
            select(AuditEvent.hash).where(AuditEvent.organization_id == org_id).order_by(AuditEvent.id.desc()).limit(1)
        )
    ).scalar_one_or_none() or GENESIS
    digest = hashlib.sha256(_canonical(org_id, actor, action, resource_type, rid, details, prev).encode()).hexdigest()
    event = AuditEvent(
        organization_id=org_id,
        actor_type=actor.type,
        actor_id=actor.id,
        on_behalf_of=actor.on_behalf_of,
        action=action,
        resource_type=resource_type,
        resource_id=rid,
        request_id=request_id_var.get(),
        ip_address=ip_address,
        details=details,
        prev_hash=prev,
        hash=digest,
    )
    session.add(event)
    await session.flush()
    return event


async def verify_chain(session: AsyncSession, org_id: uuid.UUID) -> tuple[bool, int, int | None]:
    """Recompute the chain. Returns (valid, events_checked, first_broken_event_id)."""
    prev = GENESIS
    checked = 0
    rows = await session.stream_scalars(
        select(AuditEvent).where(AuditEvent.organization_id == org_id).order_by(AuditEvent.id)
    )
    async for ev in rows:
        actor = Actor(ev.actor_type, ev.actor_id, ev.on_behalf_of)
        expected = hashlib.sha256(
            _canonical(org_id, actor, ev.action, ev.resource_type, ev.resource_id, ev.details, prev).encode()
        ).hexdigest()
        checked += 1
        if ev.prev_hash != prev or ev.hash != expected:
            return False, checked, ev.id
        prev = ev.hash
    return True, checked, None
