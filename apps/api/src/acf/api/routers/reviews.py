"""Product sources (requirements, code archives, public Git snapshots) and product reviews."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, File, Form, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text, update

from acf.api.common import Page, paginate
from acf.api.deps import OrgDep, SettingsDep, _bind
from acf.db import sessionmaker
from acf.domains.audit.service import record
from acf.domains.review import engine, fetch
from acf.domains.review.analyzers.base import ArchiveError, load_zip
from acf.domains.review.gateway import providers
from acf.domains.review.models import AREAS, Finding, ProductSource, Review
from acf.domains.review.postprocess import DEP_ROLLUP, NEEDS_VERIFICATION
from acf.domains.workspace.models import Project
from acf.errors import NotFound, ProblemError
from acf.rbac import P

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["reviews"])


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    kind: str
    name: str
    origin_url: str | None
    size_bytes: int
    stats: dict[str, object]
    status: Literal["pending", "ready", "failed"] = "ready"
    created_at: datetime


async def _project(ctx: OrgDep, project_id: uuid.UUID) -> Project:
    p = (await ctx.session.execute(select(Project).where(Project.id == project_id))).scalar_one_or_none()
    if p is None:
        raise NotFound("Project")
    return p


async def _store_archive(
    ctx: OrgDep, settings, project: Project, name: str, data: bytes, origin: str | None, kind: str
) -> SourceOut:
    try:
        snap = await asyncio.to_thread(load_zip, data)
    except ArchiveError as exc:
        raise ProblemError(422, "invalid_archive", str(exc)) from exc
    if not snap.files:
        raise ProblemError(422, "invalid_archive", "The archive contains no readable files")
    digest = hashlib.sha256(data).hexdigest()
    key = f"sources/{uuid.uuid4()}.zip"
    path = engine.blob_path(settings, ctx.org_id, key)
    await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(path.write_bytes, data)
    src = ProductSource(
        organization_id=ctx.org_id,
        project_id=project.id,
        kind=kind,
        name=name[:300],
        storage_key=key,
        origin_url=origin,
        sha256=digest,
        size_bytes=len(data),
        stats={"files": len(snap.files), "skipped": snap.skipped},
        created_by=ctx.identity.user_id,
    )
    ctx.session.add(src)
    await ctx.session.flush()
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="source.added",
        resource_type="product_source",
        resource_id=src.id,
        details={"kind": kind, "name": src.name, "sha256": digest, "origin": origin},
        ip_address=ctx.ip,
    )
    await ctx.session.refresh(src)
    return _source_out(src)


class RequirementsIn(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=20, max_length=200_000)


@router.post("/projects/{project_id}/sources/requirements", status_code=201, response_model=SourceOut)
async def add_requirements(project_id: uuid.UUID, body: RequirementsIn, ctx: OrgDep) -> SourceOut:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.REPO_ANALYZE, workspace_id=p.workspace_id, project_id=p.id)
    src = ProductSource(
        organization_id=ctx.org_id,
        project_id=p.id,
        kind="requirements",
        name=body.name,
        content=body.content,
        size_bytes=len(body.content.encode()),
        sha256=hashlib.sha256(body.content.encode()).hexdigest(),
        stats={"words": len(body.content.split())},
        created_by=ctx.identity.user_id,
    )
    ctx.session.add(src)
    await ctx.session.flush()
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="source.added",
        resource_type="product_source",
        resource_id=src.id,
        details={"kind": "requirements", "name": body.name},
        ip_address=ctx.ip,
    )
    await ctx.session.refresh(src)
    return _source_out(src)


@router.post("/projects/{project_id}/sources/archive", status_code=201, response_model=SourceOut)
async def upload_archive(
    project_id: uuid.UUID,
    ctx: OrgDep,
    settings: SettingsDep,
    file: UploadFile = File(...),
    name: str | None = Form(None),
) -> SourceOut:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.REPO_ANALYZE, workspace_id=p.workspace_id, project_id=p.id)
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise ProblemError(413, "too_large", f"Archives are limited to {settings.max_upload_bytes // 1_000_000} MB")
    return await _store_archive(ctx, settings, p, name or file.filename or "upload.zip", data, None, "archive")


class GitIn(BaseModel):
    url: str = Field(max_length=500)


_import_tasks: set[asyncio.Task[None]] = set()
IMPORT_POLL_SECONDS = 1.0
PENDING_STALE = timedelta(seconds=fetch.DEADLINE_SECONDS * 3)


def _status(src: ProductSource) -> str:
    return str((src.stats or {}).get("status", "ready"))


def _source_out(src: ProductSource) -> SourceOut:
    out = SourceOut.model_validate(src)
    out.status = _status(src)
    return out


async def _system_session(org_id: uuid.UUID):
    s = sessionmaker()()
    await s.begin()
    await _bind(s, org=org_id, user=None, principal="system:source-import")
    return s


async def _finish_import(org_id: uuid.UUID, source_id: uuid.UUID, stats: dict, **values: object) -> None:
    async with await _system_session(org_id) as s:
        await s.execute(update(ProductSource).where(ProductSource.id == source_id).values(stats=stats, **values))
        await s.commit()


async def run_git_import(settings, org_id: uuid.UUID, source_id: uuid.UUID, ref: fetch.RepoRef) -> None:
    """Background: fetch the snapshot, store the blob, flip the source to ready (or failed)."""
    for _ in range(50):  # the row becomes visible once the request transaction commits
        async with await _system_session(org_id) as s:
            if (await s.execute(select(ProductSource.id).where(ProductSource.id == source_id))).scalar():
                break
        await asyncio.sleep(0.2)
    else:
        return
    started = time.monotonic()
    try:
        data, method = await fetch.fetch_snapshot(ref, settings.max_upload_bytes)
        snap = await asyncio.to_thread(load_zip, data)
        if not snap.files:
            raise fetch.FetchError(422, "invalid_archive", "The repository contains no readable files")
    except (fetch.FetchError, ArchiveError) as exc:
        code = exc.code if isinstance(exc, fetch.FetchError) else "invalid_archive"
        await _finish_import(org_id, source_id, {"status": "failed", "error": str(exc)[:300], "error_code": code})
        return
    except Exception:
        log.exception("git import %s failed", source_id)
        await _finish_import(org_id, source_id, {"status": "failed", "error": "Import failed unexpectedly"})
        return
    key = f"sources/{uuid.uuid4()}.zip"
    path = engine.blob_path(settings, org_id, key)
    await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(path.write_bytes, data)
    stats = {
        "status": "ready",
        "files": len(snap.files),
        "skipped": snap.skipped,
        "method": method,
        "fetch_seconds": round(time.monotonic() - started, 2),
    }
    async with await _system_session(org_id) as s:
        res = await s.execute(
            update(ProductSource)
            .where(ProductSource.id == source_id)
            .values(storage_key=key, sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data), stats=stats)
        )
        await s.commit()
    if not res.rowcount:  # deleted while importing
        await asyncio.to_thread(path.unlink, missing_ok=True)


async def _schedule_when_ready(org_id: uuid.UUID, review_id: uuid.UUID, source_ids: list[uuid.UUID]) -> None:
    """Start a review once its pending Git imports are ready; fail it if any import fails."""
    deadline = time.monotonic() + PENDING_STALE.total_seconds()
    while time.monotonic() < deadline:
        await asyncio.sleep(IMPORT_POLL_SECONDS)  # also lets the request transaction commit first
        async with await _system_session(org_id) as s:
            rows = (await s.execute(select(ProductSource).where(ProductSource.id.in_(source_ids)))).scalars().all()
        states = {_status(r) for r in rows}
        if "failed" in states:
            error = "; ".join(f"{r.name}: {(r.stats or {}).get('error', 'import failed')}" for r in rows)
            await _fail_review(org_id, review_id, f"Source import failed ({error})"[:500])
            return
        if "pending" not in states:
            engine.schedule(org_id, review_id)
            return
    await _fail_review(org_id, review_id, "Source import did not finish in time")


async def _fail_review(org_id: uuid.UUID, review_id: uuid.UUID, error: str) -> None:
    async with await _system_session(org_id) as s:
        await s.execute(
            update(Review).where(Review.id == review_id).values(status="failed", error=error, finished_at=func.now())
        )
        await s.commit()


def _spawn(coro) -> None:
    task = asyncio.get_running_loop().create_task(coro)
    _import_tasks.add(task)
    task.add_done_callback(_import_tasks.discard)


@router.post("/projects/{project_id}/sources/git", status_code=202, response_model=SourceOut)
async def import_git(project_id: uuid.UUID, body: GitIn, ctx: OrgDep, settings: SettingsDep) -> SourceOut:
    """Snapshot a public GitHub, GitLab or Bitbucket repository in the background.

    Returns 202 with ``status: "pending"``; poll ``GET /projects/{id}/sources`` until ``ready`` or ``failed``.
    A review started meanwhile waits for pending sources. Private repositories use the GitHub App."""
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.REPO_ANALYZE, workspace_id=p.workspace_id, project_id=p.id)
    ref = fetch.parse_url(body.url)
    if ref is None:
        raise ProblemError(
            422, "unsupported_url", "Use a public GitHub, GitLab or Bitbucket URL like https://github.com/owner/repo"
        )
    src = ProductSource(
        organization_id=ctx.org_id,
        project_id=p.id,
        kind="git",
        name=ref.name[:300],
        origin_url=ref.origin,
        size_bytes=0,
        stats={"status": "pending"},
        created_by=ctx.identity.user_id,
    )
    ctx.session.add(src)
    await ctx.session.flush()
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="source.added",
        resource_type="product_source",
        resource_id=src.id,
        details={"kind": "git", "name": src.name, "origin": ref.origin},
        ip_address=ctx.ip,
    )
    await ctx.session.refresh(src)
    _spawn(run_git_import(settings, ctx.org_id, src.id, ref))
    return _source_out(src)


@router.get("/projects/{project_id}/sources", response_model=list[SourceOut])
async def list_sources(project_id: uuid.UUID, ctx: OrgDep) -> list[SourceOut]:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_READ, workspace_id=p.workspace_id, project_id=p.id)
    rows = (
        await ctx.session.execute(
            select(ProductSource).where(ProductSource.project_id == p.id).order_by(ProductSource.created_at.desc())
        )
    ).scalars()
    out = []
    for src in rows:
        if _status(src) == "pending" and src.created_at < datetime.now(UTC) - PENDING_STALE:
            src.stats = {"status": "failed", "error": "Import was interrupted; add the repository again"}
        out.append(_source_out(src))
    return out


@router.delete("/sources/{source_id}", status_code=204)
async def delete_source(source_id: uuid.UUID, ctx: OrgDep, settings: SettingsDep) -> None:
    s = (await ctx.session.execute(select(ProductSource).where(ProductSource.id == source_id))).scalar_one_or_none()
    if s is None:
        raise NotFound("Source")
    p = await _project(ctx, s.project_id)
    await ctx.require_scoped(P.REPO_ANALYZE, workspace_id=p.workspace_id, project_id=p.id)
    if s.storage_key:
        engine.blob_path(settings, ctx.org_id, s.storage_key).unlink(missing_ok=True)
    await ctx.session.delete(s)
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="source.deleted",
        resource_type="product_source",
        resource_id=source_id,
        ip_address=ctx.ip,
    )


class ReviewIn(BaseModel):
    product_stage: Literal["idea", "early", "growth", "mature", "unknown"] = "unknown"
    target_cloud: Literal["aws", "azure", "gcp", "undecided"] = "undecided"
    source_ids: list[uuid.UUID] | None = None


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    status: str
    stage: str | None
    product_stage: str
    target_cloud: str | None
    source_ids: list[str]
    profile: dict[str, object]
    scores: dict[str, object]
    overall_score: float | None
    summary: str | None
    coverage: dict[str, object]
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    finding_counts: dict[str, int] = {}


@router.post("/projects/{project_id}/reviews", status_code=202, response_model=ReviewOut)
async def start_review(project_id: uuid.UUID, body: ReviewIn, ctx: OrgDep) -> ReviewOut:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.REPO_ANALYZE, workspace_id=p.workspace_id, project_id=p.id)
    stmt = select(ProductSource).where(ProductSource.project_id == p.id)
    if body.source_ids:
        stmt = stmt.where(ProductSource.id.in_(body.source_ids))
    chosen = list((await ctx.session.execute(stmt)).scalars())
    failed = [s.name for s in chosen if _status(s) == "failed"]
    if failed and body.source_ids:
        raise ProblemError(422, "source_failed", f"Source import failed: {', '.join(failed)[:200]}")
    chosen = [s for s in chosen if _status(s) != "failed"]
    ids = [str(s.id) for s in chosen]
    pending = [s.id for s in chosen if _status(s) == "pending"]
    has_cloud = isinstance((p.settings or {}).get("cloud"), dict)
    if not ids and not has_cloud:
        raise ProblemError(
            422, "no_sources", "Add requirements, a code archive, a repository or a cloud connection before reviewing"
        )
    active = Review.project_id == p.id, Review.status.in_(["queued", "running"])
    stale = Review.created_at < func.now() - text("interval '30 minutes'")
    await ctx.session.execute(
        update(Review)
        .where(*active, stale)
        .values(status="failed", error="Interrupted (service restarted); start a new review")
    )
    running = (await ctx.session.execute(select(func.count()).select_from(Review).where(*active))).scalar_one()
    if running:
        raise ProblemError(409, "review_in_progress", "A review of this project is already running")
    rv = Review(
        organization_id=ctx.org_id,
        project_id=p.id,
        status="queued",
        product_stage=body.product_stage,
        target_cloud=body.target_cloud,
        source_ids=ids,
        requested_by=ctx.identity.user_id,
    )
    ctx.session.add(rv)
    await ctx.session.flush()
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action="review.started",
        resource_type="review",
        resource_id=rv.id,
        details={"sources": len(ids), "stage": body.product_stage},
        ip_address=ctx.ip,
    )
    await ctx.session.refresh(rv)
    if pending:
        _spawn(_schedule_when_ready(ctx.org_id, rv.id, pending))
    else:
        engine.schedule(ctx.org_id, rv.id)  # waits until this transaction has committed
    return ReviewOut.model_validate(rv)


SEVERITY_KEYS = ("critical", "high", "medium", "low", "info")


def _empty_counts() -> dict[str, int]:
    return {
        **dict.fromkeys(SEVERITY_KEYS, 0),
        "scored": 0,
        "suggestions": 0,
        "needs_verification": 0,
        "dependencies_rollup": 0,
    }


async def _counts_many(ctx: OrgDep, reviews: list[Review]) -> dict[uuid.UUID, dict[str, int]]:
    """Per-review finding counts. Severity keys count only findings that stand on their own: per-package
    dependency findings under a roll-up (``dependencies_rollup``) and AI claims awaiting verification
    (``needs_verification``) are counted separately. ``scored`` = non-info findings that count in the score;
    ``suggestions`` = AI feature suggestions (kept in the profile, not findings)."""
    out = {r.id: _empty_counts() for r in reviews}
    for r in reviews:
        sugg = (r.profile or {}).get("suggestions")
        out[r.id]["suggestions"] = len(sugg) if isinstance(sugg, list) else 0
    if not out:
        return out
    child = Finding.rule_id.like("dep.%") & (Finding.rule_id != DEP_ROLLUP)
    rollup = Finding.rule_id == DEP_ROLLUP
    nv = Finding.evidence.contains([{"type": NEEDS_VERIFICATION}])
    rows = (
        await ctx.session.execute(
            select(Finding.review_id, Finding.severity, child, rollup, nv, func.count())
            .where(Finding.review_id.in_(list(out)))
            .group_by(Finding.review_id, Finding.severity, child, rollup, nv)
        )
    ).all()
    has_rollup = {rid for rid, _, _, is_rollup, _, n in rows if is_rollup and n}
    for rid, sev, is_child, _, is_nv, n in rows:
        c = out[rid]
        if is_nv:
            c["needs_verification"] += n
        elif is_child and rid in has_rollup:
            c["dependencies_rollup"] += n
        else:
            c[sev] = c.get(sev, 0) + n
            if sev != "info":
                c["scored"] += n
    return out


async def _with_counts(ctx: OrgDep, reviews: list[Review]) -> list[ReviewOut]:
    counts = await _counts_many(ctx, reviews)
    outs = []
    for r in reviews:
        o = ReviewOut.model_validate(r)
        o.finding_counts = counts[r.id]
        outs.append(o)
    return outs


@router.get("/projects/{project_id}/reviews", response_model=Page[ReviewOut])
async def list_reviews(project_id: uuid.UUID, ctx: OrgDep, cursor: str | None = None, limit: int = Query(20, le=100)):
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_READ, workspace_id=p.workspace_id, project_id=p.id)
    items, nxt = await paginate(
        ctx.session, select(Review).where(Review.project_id == p.id), Review, cursor=cursor, limit=limit
    )
    return Page[ReviewOut](items=await _with_counts(ctx, list(items)), next_cursor=nxt)


@router.get("/reviews", response_model=Page[ReviewOut])
async def list_all_reviews(ctx: OrgDep, cursor: str | None = None, limit: int = Query(50, le=200)):
    ctx.require(P.PROJECT_READ)
    items, nxt = await paginate(ctx.session, select(Review), Review, cursor=cursor, limit=limit)
    return Page[ReviewOut](items=await _with_counts(ctx, list(items)), next_cursor=nxt)


@router.get("/reviews/{review_id}", response_model=ReviewOut)
async def get_review(review_id: uuid.UUID, ctx: OrgDep) -> ReviewOut:
    rv = (await ctx.session.execute(select(Review).where(Review.id == review_id))).scalar_one_or_none()
    if rv is None:
        raise NotFound("Review")
    p = await _project(ctx, rv.project_id)
    await ctx.require_scoped(P.PROJECT_READ, workspace_id=p.workspace_id, project_id=p.id)
    return (await _with_counts(ctx, [rv]))[0]


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    review_id: uuid.UUID
    area: str
    severity: str
    title: str
    description: str
    recommendation: str
    rule_id: str
    origin: str
    confidence: float
    effort: str | None
    evidence: list[dict[str, object]]
    status: str
    status_reason: str | None


SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


@router.get("/reviews/{review_id}/findings", response_model=list[FindingOut])
async def list_findings(
    review_id: uuid.UUID, ctx: OrgDep, area: str | None = None, severity: str | None = None, status: str | None = None
) -> list[FindingOut]:
    rv = await get_review(review_id, ctx)
    stmt = select(Finding).where(Finding.review_id == rv.id)
    if area:
        if area not in AREAS:
            raise ProblemError(422, "invalid_area", f"area must be one of {', '.join(AREAS)}")
        stmt = stmt.where(Finding.area == area)
    if severity:
        stmt = stmt.where(Finding.severity == severity)
    if status:
        stmt = stmt.where(Finding.status == status)
    rows = (await ctx.session.execute(stmt)).scalars().all()
    return [
        FindingOut.model_validate(f) for f in sorted(rows, key=lambda f: (SEV_RANK.get(f.severity, 9), f.area, f.title))
    ]


class FindingPatch(BaseModel):
    status: Literal["open", "accepted", "dismissed", "fixed"]
    reason: str | None = Field(default=None, max_length=1000)


@router.patch("/findings/{finding_id}", response_model=FindingOut)
async def update_finding(finding_id: uuid.UUID, body: FindingPatch, ctx: OrgDep) -> FindingOut:
    f = (await ctx.session.execute(select(Finding).where(Finding.id == finding_id))).scalar_one_or_none()
    if f is None:
        raise NotFound("Finding")
    rv = (await ctx.session.execute(select(Review).where(Review.id == f.review_id))).scalar_one()
    p = await _project(ctx, rv.project_id)
    await ctx.require_scoped(P.PR_REVIEW, workspace_id=p.workspace_id, project_id=p.id)
    if body.status == "dismissed" and not body.reason:
        raise ProblemError(422, "reason_required", "Give a reason when dismissing a finding")
    f.status, f.status_reason = body.status, body.reason
    await record(
        ctx.session,
        org_id=ctx.org_id,
        actor=ctx.actor,
        action=f"finding.{body.status}",
        resource_type="finding",
        resource_id=f.id,
        details={"reason": body.reason} if body.reason else {},
        ip_address=ctx.ip,
    )
    await ctx.session.flush()
    await ctx.session.refresh(f)
    return FindingOut.model_validate(f)


@router.get("/review-capabilities")
async def capabilities(ctx: OrgDep, settings: SettingsDep) -> dict[str, object]:
    """What the next review can analyse, so the UI never implies coverage that is not there."""
    ctx.require(P.PROJECT_READ)
    return {
        "ai_providers": [p.name for p in providers(settings)],
        "dependency_check": settings.osv_enabled,
        "areas": list(AREAS),
        "max_upload_mb": settings.max_upload_bytes // 1_000_000,
    }
