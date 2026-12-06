"""Cloud connector service interface used by other domains (the review engine)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from functools import partial

from sqlalchemy import select

from acf.api.deps import _bind
from acf.config import Settings
from acf.db import sessionmaker
from acf.domains.integrations import aws, federated
from acf.domains.integrations.models import Integration
from acf.domains.review.analyzers.base import RawFinding

PROVIDERS = ("aws", "azure", "gcp")


class CloudScanError(Exception):
    pass


async def scan_for_review(
    settings: Settings, org_id: uuid.UUID, integration_id: uuid.UUID
) -> tuple[list[RawFinding], dict[str, object]]:
    """Scan the organization's cloud connection. Raises CloudScanError with a user-presentable reason."""
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:review")
        i = (await s.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
        if i is None or i.provider not in PROVIDERS:
            raise CloudScanError("cloud connection not found")
        if i.status != "active":
            raise CloudScanError(f"cloud connection is {i.status}, not active")
        provider, cfg, external_id = i.provider, dict(i.config), i.external_id
    try:
        if provider == "aws":
            raw = cfg.get("regions")
            regions = [str(r) for r in raw] if isinstance(raw, list) and raw else ["us-east-1"]
            # Explicit regions ("allowlist"): scan only those. Anything else, including legacy
            # connections created before region_mode existed, scans all enabled regions (owner
            # decision); the configured regions are then only the discovery starting point.
            allow = cfg.get("region_mode") == "allowlist"
            findings, stats = await asyncio.to_thread(
                partial(aws.scan, allowlist=allow), str(cfg["role_arn"]), external_id, regions
            )
        elif provider == "azure":
            findings, stats = await federated.azure_scan(settings, cfg, integration_id)
        else:
            findings, stats = await federated.gcp_scan(settings, cfg, integration_id)
    except (aws.AwsError, federated.FederationError) as exc:
        raise CloudScanError(str(exc)) from exc
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:review")
        row = (await s.execute(select(Integration).where(Integration.id == integration_id))).scalar_one_or_none()
        if row is not None:
            row.last_event_at = datetime.now(UTC)
    return findings, stats
