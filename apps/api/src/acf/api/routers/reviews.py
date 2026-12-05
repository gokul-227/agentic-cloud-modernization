"""Product sources (requirements, code archives, public Git snapshots) and product reviews."""

from __future__ import annotations

import asyncio
import hashlib
import re
import uuid
from datetime import datetime
from typing import Literal

import httpx
from fastapi import APIRouter, File, Form, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text, update

from acf.api.common import Page, paginate
from acf.api.deps import OrgDep, SettingsDep
from acf.domains.audit.service import record
from acf.domains.review import engine
from acf.domains.review.analyzers.base import ArchiveError, load_zip
from acf.domains.review.gateway import providers
from acf.domains.review.models import AREAS, Finding, ProductSource, Review
from acf.domains.workspace.models import Project
from acf.errors import NotFound, ProblemError
from acf.rbac import P

router = APIRouter(prefix="/api/v1", tags=["reviews"])
GITHUB_URL = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/tree/([\w./-]+))?/?$")


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    kind: str
    name: str
    origin_url: str | None
    size_bytes: int
    stats: dict[str, object]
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
    return SourceOut.model_validate(src)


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
    return SourceOut.model_validate(src)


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


@router.post("/projects/{project_id}/sources/git", status_code=201, response_model=SourceOut)
async def import_git(project_id: uuid.UUID, body: GitIn, ctx: OrgDep, settings: SettingsDep) -> SourceOut:
    """Snapshot a public GitHub repository (private repositories arrive with the GitHub App)."""
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.REPO_ANALYZE, workspace_id=p.workspace_id, project_id=p.id)
    m = GITHUB_URL.match(body.url.strip())
    if not m:
        raise ProblemError(422, "unsupported_url", "Use a public GitHub URL like https://github.com/owner/repo")
    owner, repo, ref = m.groups()
    url = f"https://api.github.com/repos/{owner}/{repo}/zipball" + (f"/{ref}" if ref else "")
    buf = bytearray()
    try:
        async with httpx.AsyncClient(timeout=60, follow_redirects=True, max_redirects=3) as client:
            async with client.stream("GET", url, headers={"Accept": "application/vnd.github+json"}) as r:
                if r.status_code == 404:
                    raise ProblemError(404, "repository_not_found", "Repository not found or not public")
                if r.status_code >= 400:
                    raise ProblemError(502, "git_fetch_failed", f"GitHub returned {r.status_code}")
                if r.url.host not in ("codeload.github.com", "api.github.com"):
                    raise ProblemError(502, "git_fetch_failed", "Unexpected redirect")
                async for chunk in r.aiter_bytes():
                    buf += chunk
                    if len(buf) > settings.max_upload_bytes:
                        raise ProblemError(413, "too_large", "Repository snapshot exceeds the size limit")
    except httpx.HTTPError as exc:
        raise ProblemError(502, "git_fetch_failed", "Could not download the repository") from exc
    return await _store_archive(
        ctx,
        settings,
        p,
        f"{owner}/{repo}" + (f"@{ref}" if ref else ""),
        bytes(buf),
        f"https://github.com/{owner}/{repo}",
        "git",
    )


@router.get("/projects/{project_id}/sources", response_model=list[SourceOut])
async def list_sources(project_id: uuid.UUID, ctx: OrgDep) -> list[SourceOut]:
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_READ, workspace_id=p.workspace_id, project_id=p.id)
    rows = (
        await ctx.session.execute(
            select(ProductSource).where(ProductSource.project_id == p.id).order_by(ProductSource.created_at.desc())
        )
    ).scalars()
    return [SourceOut.model_validate(s) for s in rows]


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
    stmt = select(ProductSource.id).where(ProductSource.project_id == p.id)
    if body.source_ids:
        stmt = stmt.where(ProductSource.id.in_(body.source_ids))
    ids = [str(i) for i in (await ctx.session.execute(stmt)).scalars()]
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
    engine.schedule(ctx.org_id, rv.id)  # waits until this transaction has committed
    return ReviewOut.model_validate(rv)


async def _counts(ctx: OrgDep, review_id: uuid.UUID) -> dict[str, int]:
    rows = (
        await ctx.session.execute(
            select(Finding.severity, func.count()).where(Finding.review_id == review_id).group_by(Finding.severity)
        )
    ).all()
    return {k: v for k, v in rows}


@router.get("/projects/{project_id}/reviews", response_model=Page[ReviewOut])
async def list_reviews(project_id: uuid.UUID, ctx: OrgDep, cursor: str | None = None, limit: int = Query(20, le=100)):
    p = await _project(ctx, project_id)
    await ctx.require_scoped(P.PROJECT_READ, workspace_id=p.workspace_id, project_id=p.id)
    items, nxt = await paginate(
        ctx.session, select(Review).where(Review.project_id == p.id), Review, cursor=cursor, limit=limit
    )
    return Page[ReviewOut](items=[ReviewOut.model_validate(r) for r in items], next_cursor=nxt)


@router.get("/reviews", response_model=Page[ReviewOut])
async def list_all_reviews(ctx: OrgDep, cursor: str | None = None, limit: int = Query(50, le=200)):
    ctx.require(P.PROJECT_READ)
    items, nxt = await paginate(ctx.session, select(Review), Review, cursor=cursor, limit=limit)
    return Page[ReviewOut](items=[ReviewOut.model_validate(r) for r in items], next_cursor=nxt)


@router.get("/reviews/{review_id}", response_model=ReviewOut)
async def get_review(review_id: uuid.UUID, ctx: OrgDep) -> ReviewOut:
    rv = (await ctx.session.execute(select(Review).where(Review.id == review_id))).scalar_one_or_none()
    if rv is None:
        raise NotFound("Review")
    p = await _project(ctx, rv.project_id)
    await ctx.require_scoped(P.PROJECT_READ, workspace_id=p.workspace_id, project_id=p.id)
    out = ReviewOut.model_validate(rv)
    out.finding_counts = await _counts(ctx, rv.id)
    return out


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
