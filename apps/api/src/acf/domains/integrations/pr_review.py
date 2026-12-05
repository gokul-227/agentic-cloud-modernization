"""Pull-request review by the bot (owner decision 2026-12-06): opt-in per project; reports only
issues *introduced* in the files the pull request changes, compared with the base branch; posts
one comment per PR and updates it on new commits. Static analysis only — nothing is executed."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import update

from acf.api.deps import _bind
from acf.config import Settings, get_settings
from acf.db import sessionmaker
from acf.domains.audit.service import Actor, record
from acf.domains.integrations import github as gh
from acf.domains.review.analyzers import infra, quality, security
from acf.domains.review.analyzers.base import RawFinding, Snapshot, load_zip
from acf.domains.review.engine import score
from acf.domains.review.models import Finding, Review

log = logging.getLogger(__name__)
_tasks: set[asyncio.Task[None]] = set()
SEV_ICON = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "⚪", "info": "🔵"}
SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def _only(snap: Snapshot, paths: set[str]) -> Snapshot:
    return Snapshot(files={p: f for p, f in snap.files.items() if p in paths})


def _analyse(snap: Snapshot) -> list[RawFinding]:
    return security.scan(snap) + infra.scan(snap) + quality.scan(snap)


def _key(rule_id: str, e: dict[str, object]) -> tuple[str, str, str]:
    return (rule_id, str(e.get("path")), str(e.get("snippet")))


def new_findings(base: list[RawFinding], head: list[RawFinding]) -> list[RawFinding]:
    """Findings (and evidence) present on the head but not on the base. Keyed on rule, file and
    code snippet rather than line number, so unrelated line shifts do not create noise. Keys are
    counted, so a second occurrence (e.g. another secret, whose snippet is always redacted) in a
    file that already had one is still reported."""
    remaining = Counter(_key(f.rule_id, e) for f in base for e in f.evidence if e.get("path"))
    out = []
    for f in head:
        ev = []
        for e in f.evidence:
            k = _key(f.rule_id, e)
            if remaining[k] > 0:
                remaining[k] -= 1
            else:
                ev.append(e)
        if ev:
            out.append(
                RawFinding(f.area, f.severity, f.title, f.description, f.recommendation, f.rule_id, ev, f.effort)
            )
    return sorted(out, key=lambda f: SEV_RANK[f.severity])


def _cell(v: object) -> str:
    return " ".join(str(v).split()).replace("|", "\\|")


def comment(settings: Settings, found: list[RawFinding], files: int, review_id: uuid.UUID, head_sha: str) -> str:
    url = f"{settings.public_base_url.rstrip('/')}/app/reviews/detail/?id={review_id}"
    lines = [gh.MARKER, f"### {settings.brand_name} review", ""]
    if not found:
        lines.append(f"No new issues found in the {files} changed file(s). ✅")
    else:
        lines += [
            f"Found **{len(found)}** new issue(s) in {files} changed file(s):",
            "",
            "| | Issue | Where | Fix |",
            "|---|---|---|---|",
        ]
        for f in found[:20]:
            e = f.evidence[0]
            where = f"`{e.get('path')}:{e.get('line')}`" if e.get("line") else f"`{e.get('path')}`"
            sev = f"{SEV_ICON[f.severity]} {f.severity}"
            lines.append(f"| {sev} | {_cell(f.title)} | {_cell(where)} | {_cell(f.recommendation)} |")
        if len(found) > 20:
            lines.append(f"\n…and {len(found) - 20} more.")
    lines += ["", f"[Full report]({url}) · commit `{head_sha[:7]}` · static analysis only, nothing was executed."]
    return "\n".join(lines)


async def run(
    org_id: uuid.UUID, project_id: uuid.UUID, integration_id: uuid.UUID, installation_id: int, payload: dict[str, Any]
) -> None:
    settings = get_settings()
    pr = payload["pull_request"]
    repo = payload["repository"]["full_name"]
    number, head_sha, base_sha = pr["number"], pr["head"]["sha"], pr["base"]["sha"]
    review_id = uuid.uuid4()
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:github")
        s.add(
            Review(
                id=review_id,
                organization_id=org_id,
                project_id=project_id,
                status="running",
                stage="pull request review",
                source_ids=[],
                started_at=datetime.now(UTC),
                profile={
                    "pull_request": {
                        "repository": repo,
                        "number": number,
                        "head": head_sha,
                        "base": base_sha,
                        "title": pr.get("title"),
                    }
                },
            )
        )
    try:
        changed = set(await gh.pull_files(settings, installation_id, repo, number))
        head_zip, base_zip = await asyncio.gather(
            gh.snapshot(settings, installation_id, repo, head_sha),
            gh.snapshot(settings, installation_id, repo, base_sha),
        )
        head = _only(await asyncio.to_thread(load_zip, head_zip), changed)
        base = _only(await asyncio.to_thread(load_zip, base_zip), changed)
        found = new_findings(await asyncio.to_thread(_analyse, base), await asyncio.to_thread(_analyse, head))
        scores, overall = score(
            found, {"bugs", "security", "code_quality", "performance", "architecture", "cost", "cloud"}
        )
        await gh.upsert_comment(
            settings, installation_id, repo, number, comment(settings, found, len(head.files), review_id, head_sha)
        )
        async with sessionmaker()() as s, s.begin():
            await _bind(s, org=org_id, user=None, principal="system:github")
            for f in found:
                s.add(
                    Finding(
                        organization_id=org_id,
                        review_id=review_id,
                        area=f.area,
                        severity=f.severity,
                        title=f.title,
                        description=f.description,
                        recommendation=f.recommendation,
                        rule_id=f.rule_id,
                        origin="analyzer",
                        confidence=1.0,
                        effort=f.effort,
                        evidence=f.evidence,
                    )
                )
            await s.execute(
                update(Review)
                .where(Review.id == review_id)
                .values(
                    status="completed",
                    stage=None,
                    scores=scores,
                    overall_score=overall,
                    finished_at=datetime.now(UTC),
                    summary=f"PR #{number} in {repo}: {len(found)} new issue(s) in {len(head.files)} changed file(s).",
                    coverage={
                        "ai": {"used": False, "reason": "pull request reviews use static analysis"},
                        "files_analysed": len(head.files),
                        "not_analysed": ["requirements", "features"],
                    },
                )
            )
            await record(
                s,
                org_id=org_id,
                actor=Actor("system", "github"),
                action="github.pr_reviewed",
                resource_type="review",
                resource_id=review_id,
                details={"repository": repo, "number": number, "new_findings": len(found)},
            )
    except Exception as exc:
        log.exception("PR review failed")
        async with sessionmaker()() as s, s.begin():
            await _bind(s, org=org_id, user=None, principal="system:github")
            await s.execute(
                update(Review)
                .where(Review.id == review_id)
                .values(status="failed", error=f"{type(exc).__name__}: {str(exc)[:300]}", finished_at=datetime.now(UTC))
            )


def schedule(*args: Any) -> None:
    task = asyncio.get_running_loop().create_task(run(*args))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
