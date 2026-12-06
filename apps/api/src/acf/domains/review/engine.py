"""Runs a product review: load sources, run analyzers, optional AI pass, score, persist.

Runs in-process as a background task for now (architecture review: separate worker later). It
uses its own transaction bound to the review's organization so row-level security applies.
"""

from __future__ import annotations

import asyncio
import logging
import math
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy import text as sql_text

from acf.api.deps import _bind
from acf.config import Settings, get_settings
from acf.db import sessionmaker
from acf.domains.integrations import cloud as cloud_connector
from acf.domains.review import ai, cloud_map, cloud_reco
from acf.domains.review.analyzers import (
    architecture,
    cost,
    dependencies,
    infra,
    inventory,
    quality,
    requirements,
    security,
    security_flow,
)
from acf.domains.review.analyzers.base import RawFinding, Snapshot, dedup, load_zip
from acf.domains.review.gateway import NoModelAvailable, providers
from acf.domains.review.models import AREAS, Finding, ProductSource, Review
from acf.domains.review.postprocess import DEP_ROLLUP, enforce_target_cloud, needs_verification, postprocess
from acf.domains.review.suggestions import merge_suggestions
from acf.domains.workspace.models import Project

log = logging.getLogger(__name__)
WEIGHT = {"critical": 25, "high": 10, "medium": 4, "low": 1, "info": 0}
_tasks: set[asyncio.Task[None]] = set()
# Other domains (e.g. Slack notifications) subscribe to "review completed" here instead of the
# engine importing them. A failing listener is logged and never affects the review.
CompletionListener = Callable[[uuid.UUID, uuid.UUID], Awaitable[None]]
completion_listeners: list[CompletionListener] = []


def blob_path(settings: Settings, org_id: uuid.UUID, key: str) -> Path:
    return Path(settings.data_dir) / str(org_id) / key


DECAY = 0.8  # each further distinct issue in an area counts 80% of the previous one
DEP_FACTOR = 0.5  # dependency advisories: reachability is unknown, so half weight ...
DEP_CAP = 30.0  # ... and at most this much penalty per area from all vulnerable packages together
SCALE = 60.0  # penalty at which an area score falls to 100 * e^-1 (about 37)


def score(findings: list[RawFinding], analysed: set[str]) -> tuple[dict[str, object], float | None]:
    """Per-area score 0-100 and the overall mean of analysed areas.

    For each area:
      1. every finding is one distinct issue (analyzers already group hits per rule, dependencies per
         package) with weight w = WEIGHT[severity], times confidence for AI findings;
      2. dependency findings (dep.*) get w * DEP_FACTOR and their summed penalty is capped at DEP_CAP,
         since a static review cannot tell whether vulnerable code is reachable (the dep.rollup parent
         itself adds nothing: it stands for that one capped contribution); AI claims marked
         needs_verification count nothing;
      3. the other issues are sorted by weight and the i-th (0-based) contributes w * DECAY**i
         (diminishing returns: the tenth medium issue matters less than the first critical);
      4. score = round(100 * exp(-penalty / SCALE)).
    One critical issue gives ~66, a critical plus a few highs ~45-50, a deliberately vulnerable app with
    many critical/high issues falls towards 10-20; the score only reaches 0 asymptotically."""
    scores: dict[str, object] = {}
    for area in AREAS:
        if area not in analysed:
            scores[area] = None
            continue
        own, deps = [], 0.0
        for f in findings:
            if f.area != area or f.rule_id == DEP_ROLLUP or needs_verification(f):
                continue  # the roll-up's weight is its children's (capped); unverified AI claims count 0
            w = WEIGHT.get(f.severity, 0) * (f.confidence if f.origin == "ai" else 1)
            if f.rule_id.startswith("dep."):
                deps += w * DEP_FACTOR
            else:
                own.append(w)
        penalty = sum(w * DECAY**i for i, w in enumerate(sorted(own, reverse=True))) + min(deps, DEP_CAP)
        scores[area] = max(0, round(100 * math.exp(-penalty / SCALE)))
    vals = [v for v in scores.values() if isinstance(v, int)]
    return scores, (round(sum(vals) / len(vals), 1) if vals else None)


def score_coverage(analysed: set[str]) -> dict[str, object]:
    """How much of the review the overall score covers: it is the mean of the analysed areas only."""
    n = len([a for a in AREAS if a in analysed])
    return {"analysed": n, "total": len(AREAS), "percent": round(100 * n / len(AREAS))}


def decided_cloud(target: str | None, profile: dict) -> str | None:
    """The target cloud when chosen, else the deterministic recommendation when it is decided (not undecided)."""
    if target in ai.CLOUDS:
        return target
    reco = profile.get("cloud_recommendation")
    if isinstance(reco, dict) and not reco.get("undecided") and reco.get("recommended") in ai.CLOUDS:
        return str(reco["recommended"])
    return None


def engineering_suggestions(profile: dict, existing: list[dict[str, object]]) -> list[dict[str, object]]:
    """Deterministic engineering considerations implied by the requirements, as suggestions (not findings)."""
    seen = {str(s.get("title", "")).lower() for s in existing}
    return [
        {"title": e["title"], "kind": "enhance", "why": e["why"], "effort": None, "origin": "requirements"}
        for e in profile.get("requirements_engineering") or []
        if isinstance(e, dict) and str(e.get("title", "")).lower() not in seen
    ]


async def _set(org: uuid.UUID, review_id: uuid.UUID, **values: object) -> None:
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org, user=None, principal="system:review")
        await s.execute(update(Review).where(Review.id == review_id).values(**values))


async def run_review(org_id: uuid.UUID, review_id: uuid.UUID) -> None:
    settings = get_settings()
    try:
        completed = await _run(settings, org_id, review_id)
    except Exception as exc:
        log.exception("review %s failed", review_id)
        await _set(org_id, review_id, status="failed", error=str(exc)[:500], finished_at=datetime.now(UTC))
        return
    if completed:
        await notify_completed(org_id, review_id)


async def notify_completed(org_id: uuid.UUID, review_id: uuid.UUID) -> None:
    for listener in list(completion_listeners):
        try:
            await listener(org_id, review_id)
        except Exception:
            log.exception("review completion listener failed for review %s", review_id)


async def _wait_committed(org_id: uuid.UUID, review_id: uuid.UUID) -> bool:
    for _ in range(50):
        async with sessionmaker()() as s, s.begin():
            await _bind(s, org=org_id, user=None, principal="system:review")
            if (await s.execute(select(Review.id).where(Review.id == review_id))).scalar_one_or_none():
                return True
        await asyncio.sleep(0.2)
    return False


async def _load_inputs(
    settings: Settings, org_id: uuid.UUID, review_id: uuid.UUID
) -> tuple[Snapshot | None, list[tuple[str, str]], str, str | None, dict | None]:
    """(snapshot, requirements, product stage, target cloud, project settings) for a review."""
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:review")
        rv = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one()
        sources = (
            (await s.execute(select(ProductSource).where(ProductSource.id.in_([uuid.UUID(x) for x in rv.source_ids]))))
            .scalars()
            .all()
        )
        stage, cloud = rv.product_stage, rv.target_cloud
        project_settings = (await s.execute(select(Project.settings).where(Project.id == rv.project_id))).scalar()
    snap: Snapshot | None = None
    reqs: list[tuple[str, str]] = []
    for src in sources:
        if src.kind == "requirements" and src.content:
            reqs.append((src.name, src.content))
        elif src.storage_key:
            data = await asyncio.to_thread(blob_path(settings, org_id, src.storage_key).read_bytes)
            part = await asyncio.to_thread(load_zip, data)
            if snap is None:
                snap = part
            else:  # several archives: namespace by source name
                for p, f in part.files.items():
                    snap.files[f"{src.name}/{p}"] = f
    return snap, reqs, stage, cloud, project_settings


def _retry_state(attempts: int, max_attempts: int, delays: tuple[float, ...], error: str | None = None) -> dict:
    """Visible background-retry state; next_attempt_at shows the retry is actually scheduled."""
    state: dict[str, object] = {"pending": attempts < max_attempts, "attempts": attempts, "max_attempts": max_attempts}
    if error:
        state["last_error"] = error[:300]
    if attempts < max_attempts and attempts < len(delays):
        state["next_attempt_at"] = (datetime.now(UTC) + timedelta(seconds=delays[attempts])).isoformat()
    return state


def _substantive(f: RawFinding) -> bool:
    """A real analysis result: not a suggestion, not an info note, not an unverified claim."""
    return f.rule_id != "ai.feature" and f.severity != "info" and not needs_verification(f)


def ai_areas(
    has_snapshot: bool, ai_findings: list[RawFinding] | None = None, has_requirements: bool = False
) -> set[str]:
    """Areas the AI pass actually analysed. With code, the AI reviews architecture, cloud, cost and
    performance; without code (requirements only) an area counts only if the AI reported a substantive
    finding on it, so a requirements-only review never shows an untouched architecture/cloud/cost area as
    100 (an info note such as "cloud provider undecided" is not analysis). Features are scored only with
    real feature analysis: a requirements document, or AI feature findings that cite code evidence;
    feature suggestions alone do not count."""
    found = [f for f in ai_findings or [] if _substantive(f)]
    reported = {f.area for f in found}
    base = {"architecture", "cloud", "cost", "performance"} if has_snapshot else set()
    out = base | (reported & {"architecture", "cloud", "cost", "performance"})
    feature_evidence = any(f.area == "features" and any(e.get("type") == "code" for e in f.evidence) for f in found)
    if has_requirements or feature_evidence:
        out.add("features")
    return out


async def _run(settings: Settings, org_id: uuid.UUID, review_id: uuid.UUID) -> bool:
    if not await _wait_committed(org_id, review_id):
        log.warning("review %s was never committed; abandoning", review_id)
        return False
    await _set(org_id, review_id, status="running", stage="loading sources", started_at=datetime.now(UTC))
    snap, reqs, stage, cloud, project_settings = await _load_inputs(settings, org_id, review_id)
    cloud_conn = (project_settings or {}).get("cloud") or {}

    found: list[RawFinding] = []
    analysed: set[str] = set()
    coverage: dict[str, object] = {}
    profile: dict[str, object] = {}
    nfrs: list[dict[str, object]] = []
    engineering: dict[str, dict[str, str]] = {}
    for name, text in reqs:
        found += requirements.scan(name, text)
        analysed.add("requirements")
        nfrs += requirements.extract_nfrs(name, text)
        for e in requirements.engineering_considerations(text):
            engineering.setdefault(e["key"], e)
    if snap is not None:
        await _set(org_id, review_id, stage="static analysis")
        profile = await asyncio.to_thread(inventory.profile, snap)
        found += inventory.findings(profile)
        graph = await asyncio.to_thread(architecture.extract, snap)
        profile["current_architecture"] = graph
        inventory.merge_graph(profile, graph)  # data stores from Compose / Kubernetes / IaC / code
        found += architecture.gaps(graph, snap)
        profile["target_architectures"] = cloud_map.target_architectures(graph, profile, snap)
        found += await asyncio.to_thread(security.scan, snap)
        found += await asyncio.to_thread(security_flow.scan, snap)
        found += await asyncio.to_thread(infra.scan, snap)
        found += await asyncio.to_thread(quality.scan, snap)
        cost_findings, profile["cost"] = await asyncio.to_thread(cost.analyze, snap, graph, found)
        found += cost_findings
        cost.annotate_targets(profile.get("target_architectures"))  # type: ignore[arg-type]
        analysed |= {"architecture", "bugs", "security", "code_quality", "performance", "cost"}
        if profile.get("has_iac"):
            analysed |= {"cloud", "cost"}
        if settings.osv_enabled:
            await _set(org_id, review_id, stage="dependency vulnerabilities")
            dep_findings, dep_stats = await dependencies.scan(snap)
            found += dep_findings
            coverage["dependencies"] = dep_stats
        else:
            coverage["dependencies"] = {"checked": False, "reason": "disabled by configuration"}

    if isinstance(cloud_conn, dict) and cloud_conn.get("integration_id"):
        await _set(org_id, review_id, stage="cloud inventory (read-only)")
        try:
            cloud_findings, cloud_stats = await cloud_connector.scan_for_review(
                settings, org_id, uuid.UUID(str(cloud_conn["integration_id"]))
            )
            found += cloud_findings
            coverage["cloud"] = {**cloud_stats, "checked": True}
            if cloud_stats.get("checks_ok") != []:  # AWS: at least one check succeeded
                analysed |= {"cloud", "cost", "security"}
        except cloud_connector.CloudScanError as exc:
            coverage["cloud"] = {"checked": False, "reason": str(exc)}
        except Exception as exc:  # never fail the whole review because a cloud API misbehaved
            log.exception("cloud scan failed for review %s", review_id)
            coverage["cloud"] = {"checked": False, "reason": f"cloud scan error ({type(exc).__name__})"}

    if nfrs:
        profile["requirements_nfr"] = nfrs
    if engineering:
        profile["requirements_engineering"] = list(engineering.values())
    mapping: list[dict[str, object]] = []
    if snap is not None or reqs:
        graph_cur = profile.get("current_architecture") if isinstance(profile.get("current_architecture"), dict) else {}
        if snap is None:  # requirements only: proposed architecture per cloud from the requirement text
            proposed = cloud_map.requirements_targets(reqs)
            if proposed:
                profile["target_architectures"] = proposed
                cost.annotate_targets(proposed)
                graph_cur = proposed["proposed"]  # type: ignore[assignment]
        mapping = cloud_map.service_mapping(profile, snap, graph_cur)  # type: ignore[arg-type]
        profile["cloud_mapping"] = {"source": "deterministic", "rows": mapping}
        reco = cloud_reco.recommend(profile, graph_cur, snap, reqs, cloud)  # type: ignore[arg-type]
        reco["relative_cost"] = cost.relative_costs(
            profile.get("target_architectures"),  # type: ignore[arg-type]
            profile,
            reco["invested"],
            "\n".join(t for _, t in reqs),
            stage,
        )
        profile["cloud_recommendation"] = reco
        if snap is None and not profile.get("cost"):
            profile["cost"] = cost.requirements_cost(
                profile.get("target_architectures"),  # type: ignore[arg-type]
                reco["relative_cost"],
            )
    extra: dict[str, object] = {}
    cloud_retry: object = None
    narrative_retry = review_retry = False
    if providers(settings) and (snap is not None or reqs):
        await _set(org_id, review_id, stage="AI architecture, product and cost review")
        try:
            ai_findings, extra, model = await ai.review(settings, snap, reqs, profile, found, stage, cloud, mapping)
            found += ai_findings
            analysed |= ai_areas(snap is not None, ai_findings, bool(reqs))
            coverage["ai"] = {
                "used": True,
                "model": model,
                "models": extra.pop("models", None) or {"summary": model},
                "dropped_ai": extra.pop("dropped_ai", None) or {},
            }
            cloud_retry = extra.pop("cloud_retry", None)
            if extra.get("partial"):
                coverage["ai"] = {**coverage["ai"], "partial": True, "partial_reason": extra.pop("partial")}
            if isinstance(cloud_retry, dict):
                coverage["ai"]["cloud_retry"] = _retry_state(
                    0, len(ai.CLOUD_RETRY_DELAYS), ai.CLOUD_RETRY_DELAYS, str(cloud_retry["error"])
                )
        except NoModelAvailable as exc:
            coverage["ai"] = {"used": False, "reason": f"model providers failed: {exc}"}
            if ai.retryable(exc):
                # Summary/findings, cloud options and narrative all re-run in the background.
                review_retry = True
                state = _retry_state(0, len(ai.REVIEW_RETRY_DELAYS), ai.REVIEW_RETRY_DELAYS, str(exc))
                coverage["ai"]["review_retry"] = state
        graph_now, _ = ai.narrative_input(profile)
        if graph_now is not None and coverage["ai"].get("used"):
            narrative, nstate = await _narrative_once(settings, profile, cloud)
            profile["architecture_narrative"] = narrative
            _record_model(coverage["ai"], "narrative", narrative.get("model"))
            if nstate is not None:
                narrative_retry = True
                coverage["ai"]["narrative_retry"] = nstate
    else:
        coverage["ai"] = {"used": False, "reason": "no model provider configured" if snap or reqs else "no sources"}
    coverage["not_analysed"] = [a for a in AREAS if a not in analysed]
    coverage["files_analysed"] = len(snap.files) if snap else 0
    if snap is not None:
        coverage["excluded"] = snap.exclusion_stats()
    tf = profile.get("terraform") if isinstance(profile.get("terraform"), dict) else {}
    found = dedup(found, {"tf-version-constraints"} if tf.get("version_constraints") else set())
    found, suggestions = postprocess(found, snap)
    suggestions = merge_suggestions(
        suggestions,
        engineering_suggestions(profile, suggestions),
        found,
        decided_cloud(cloud, profile),
        profile.get("datastores") or [],
    )
    if suggestions:
        profile["suggestions"] = suggestions
    coverage["score_coverage"] = score_coverage(analysed)

    scores, overall = score(found, analysed)
    if extra:
        profile["ai"] = {k: v for k, v in extra.items() if k != "summary"}
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:review")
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
                    origin=f.origin,
                    confidence=f.confidence,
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
                profile=profile,
                scores=scores,
                overall_score=overall,
                summary=str(extra.get("summary")) if extra.get("summary") else None,
                coverage=coverage,
                finished_at=datetime.now(UTC),
            )
        )
    if isinstance(cloud_retry, dict):
        _spawn(retry_cloud_options(org_id, review_id, str(cloud_retry["digest"]), cloud_retry.get("preferred")))
    if narrative_retry:
        _spawn(retry_narrative(org_id, review_id))
    if review_retry:
        _spawn(retry_ai_review(org_id, review_id))
    return True


async def _narrative_call(settings: Settings, profile: dict, cloud: str | None) -> dict:
    """Migration plan over the current architecture, or a phased build plan over the proposed
    architecture for a requirements-only review; strategies aligned with the target tables."""
    graph, mode = ai.narrative_input(profile)
    if graph is None:
        raise ai.InvalidNarrative("architecture graph no longer available")
    return await ai.architecture_narrative(
        settings, graph, ai.allowed_clouds(profile, cloud), mode, profile.get("target_architectures")
    )


async def _narrative_once(settings: Settings, profile: dict, cloud: str | None) -> tuple[dict, dict | None]:
    """Run the narrative call once. Returns (narrative or unavailable marker, retry state or None)."""
    try:
        return await _narrative_call(settings, profile, cloud), None
    except (NoModelAvailable, ai.InvalidNarrative) as exc:
        state = None
        if ai.retryable(exc):
            state = _retry_state(0, len(ai.NARRATIVE_RETRY_DELAYS), ai.NARRATIVE_RETRY_DELAYS, str(exc))
        return {"origin": "ai", "unavailable": str(exc)[:300]}, state


def _record_model(ai_cov: dict, stage: str, model: object) -> None:
    """Per-stage model (coverage.ai.models: summary, cloud_options, narrative) so fallbacks are visible."""
    if model:
        ai_cov["models"] = {**dict(ai_cov.get("models") or {}), stage: str(model)}


def _spawn(coro: Awaitable[None]) -> None:
    task = asyncio.get_running_loop().create_task(coro)  # type: ignore[arg-type]
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _update_retry(
    org_id: uuid.UUID,
    review_id: uuid.UUID,
    key: str,
    retry: dict[str, object],
    apply: Callable[[dict, dict], None] | None = None,
) -> None:
    """Store background-retry state in coverage.ai[key]; ``apply(profile, ai_cov)`` merges a success."""
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:review")
        rv = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one_or_none()
        if rv is None:
            return
        coverage = dict(rv.coverage or {})
        ai_cov = dict(coverage.get("ai") or {})
        ai_cov[key] = retry
        if apply is not None:
            profile = dict(rv.profile or {})
            apply(profile, ai_cov)
            rv.profile = profile
        coverage["ai"] = ai_cov
        rv.coverage = coverage


async def _update_cloud_retry(
    org_id: uuid.UUID, review_id: uuid.UUID, retry: dict[str, object], opts: dict | None = None
) -> None:
    def apply(profile: dict, ai_cov: dict) -> None:
        ai_cov["partial"] = False
        ai_cov.pop("partial_reason", None)
        new = dict(opts or {})
        _record_model(ai_cov, "cloud_options", new.pop("model", None))
        mapping = profile.get("cloud_mapping") if isinstance(profile.get("cloud_mapping"), dict) else {}
        new = enforce_target_cloud(new, mapping.get("rows") if isinstance(mapping.get("rows"), list) else None)
        profile["ai"] = {**dict(profile.get("ai") or {}), **new}

    await _update_retry(org_id, review_id, "cloud_retry", retry, apply if opts is not None else None)


async def _update_narrative_retry(
    org_id: uuid.UUID, review_id: uuid.UUID, retry: dict[str, object], narrative: dict | None = None
) -> None:
    def apply(profile: dict, ai_cov: dict) -> None:
        profile["architecture_narrative"] = narrative
        _record_model(ai_cov, "narrative", (narrative or {}).get("model"))

    await _update_retry(org_id, review_id, "narrative_retry", retry, apply if narrative is not None else None)


async def _retry_loop(
    org_id: uuid.UUID,
    review_id: uuid.UUID,
    delays: tuple[float, ...],
    done: int,
    call: Callable[[], Awaitable[dict]],
    expected: tuple[type[BaseException], ...],
    store: Callable[..., Awaitable[None]],
    what: str,
) -> None:
    """Shared backoff loop: ``call`` is retried after each delay; ``store(org, review, retry[, result])``."""
    for attempt, delay in enumerate(delays, start=1):
        if attempt <= done:
            continue
        await asyncio.sleep(delay)
        retry: dict[str, object] = {"pending": True, "attempts": attempt, "max_attempts": len(delays)}
        try:
            result = await call()
        except expected as exc:
            if not ai.retryable(exc):
                retry.update(pending=False, last_error=str(exc)[:300])
                await store(org_id, review_id, retry)
                return
            await store(org_id, review_id, _retry_state(attempt, len(delays), delays, str(exc)))
            continue
        except Exception as exc:
            log.exception("%s retry failed for review %s", what, review_id)
            retry.update(pending=False, last_error=f"retry error ({type(exc).__name__})")
            await store(org_id, review_id, retry)
            return
        retry["pending"] = False
        retry["succeeded"] = True
        await store(org_id, review_id, retry, result)
        return


async def retry_cloud_options(
    org_id: uuid.UUID, review_id: uuid.UUID, digest: str, preferred: str | None, done: int = 0
) -> None:
    """Background retry of a rate-limited cloud-options call with backoff (ai.CLOUD_RETRY_DELAYS).
    On success the options are merged into the review profile; state is kept in coverage.ai.cloud_retry.
    ``done`` is the number of attempts already made (set when resuming after a restart)."""
    settings = get_settings()

    async def call() -> dict:
        opts, model = await ai.cloud_options(settings, digest, preferred)
        return {**opts, "model": model}

    await _retry_loop(
        org_id,
        review_id,
        ai.CLOUD_RETRY_DELAYS,
        done,
        call,
        (NoModelAvailable, ai.InvalidCloudOptions),
        _update_cloud_retry,
        "cloud options",
    )


async def _load_profile(org_id: uuid.UUID, review_id: uuid.UUID) -> tuple[dict, str | None] | None:
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:review")
        rv = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one_or_none()
        return (dict(rv.profile or {}), rv.target_cloud) if rv is not None else None


async def retry_narrative(org_id: uuid.UUID, review_id: uuid.UUID, done: int = 0) -> None:
    """Background retry of a rate-limited architecture-narrative call (ai.NARRATIVE_RETRY_DELAYS).
    The graph is re-read from the persisted profile; state is kept in coverage.ai.narrative_retry."""
    settings = get_settings()

    async def call() -> dict:
        loaded = await _load_profile(org_id, review_id)
        if loaded is None:
            raise ai.InvalidNarrative("architecture graph no longer available")
        return await _narrative_call(settings, *loaded)

    await _retry_loop(
        org_id,
        review_id,
        ai.NARRATIVE_RETRY_DELAYS,
        done,
        call,
        (NoModelAvailable, ai.InvalidNarrative),
        _update_narrative_retry,
        "architecture narrative",
    )


async def _rebuild_cloud_digest(org_id: uuid.UUID, review_id: uuid.UUID) -> tuple[str, str | None, int] | None:
    """Rebuild the cloud-options prompt from persisted review data (the digest itself is never stored).
    Returns (digest, preferred cloud, attempts already made), or None if nothing is pending."""
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:review")
        rv = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one_or_none()
        if rv is None:
            return None
        retry = ((rv.coverage or {}).get("ai") or {}).get("cloud_retry") or {}
        if not isinstance(retry, dict) or retry.get("pending") is not True:
            return None
        ids = [uuid.UUID(x) for x in rv.source_ids or []]
        sources = (await s.execute(select(ProductSource).where(ProductSource.id.in_(ids)))).scalars().all()
        rows = (await s.execute(select(Finding).where(Finding.review_id == review_id))).scalars().all()
        profile = dict(rv.profile or {})
        stage, cloud, summary = rv.product_stage, rv.target_cloud, rv.summary
    reqs = [(src.name, src.content) for src in sources if src.kind == "requirements" and src.content]
    findings = [RawFinding(f.area, f.severity, f.title, f.description, f.recommendation, f.rule_id) for f in rows]
    mapping = (profile.get("cloud_mapping") or {}).get("rows") or []
    digest = ai.cloud_digest(profile, mapping, reqs, summary, findings, stage, cloud)
    preferred = cloud if cloud in ai.CLOUDS else None
    return digest, preferred, int(retry.get("attempts") or 0)


def _pending(rv_coverage: dict | None, key: str) -> dict | None:
    retry = ((rv_coverage or {}).get("ai") or {}).get(key)
    return retry if isinstance(retry, dict) and retry.get("pending") is True else None


async def _review_attempts(org_id: uuid.UUID, review_id: uuid.UUID) -> int | None:
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:review")
        rv = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one_or_none()
        retry = _pending(rv.coverage if rv is not None else None, "review_retry")
    return int(retry.get("attempts") or 0) if retry else None


async def _apply_ai_review(
    org_id: uuid.UUID, review_id: uuid.UUID, ai_findings: list[RawFinding], extra: dict, model: str
) -> tuple[dict | None, dict | None, str | None]:
    """Persist a successful background summary/findings call: AI findings, summary, profile.ai, scores
    and coverage. Returns (cloud retry request, graph for the narrative, target cloud)."""
    extra = dict(extra)
    cloud_retry = extra.pop("cloud_retry", None)
    partial = extra.pop("partial", None)
    dropped = extra.pop("dropped_ai", None)
    models = extra.pop("models", None) or {"summary": model}
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:review")
        rv = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one_or_none()
        if rv is None:
            return None, None, None
        # Fold the new AI findings into the stored analyzer findings (rule wins), as the first run does.
        existing = (await s.execute(select(Finding).where(Finding.review_id == review_id))).scalars().all()
        raws = {
            id(raw): (row, raw)
            for row in existing
            for raw in [
                RawFinding(
                    row.area, row.severity, row.title, row.description, row.recommendation, row.rule_id,
                    [dict(e) for e in row.evidence or []], row.effort, row.origin,
                    row.confidence if row.confidence is not None else 1.0,
                )
            ]
        }  # fmt: skip
        merged, suggestions = postprocess([raw for _, raw in raws.values()] + list(ai_findings), None)
        for row, raw in raws.values():
            if raw.evidence != list(row.evidence or []) or raw.severity != row.severity:
                row.evidence, row.severity = raw.evidence, raw.severity
        for f in merged:
            if id(f) in raws:
                continue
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
                    origin=f.origin,
                    confidence=f.confidence,
                    effort=f.effort,
                    evidence=f.evidence,
                )
            )
        await s.flush()
        rows = (await s.execute(select(Finding).where(Finding.review_id == review_id))).scalars().all()
        coverage = dict(rv.coverage or {})
        profile = dict(rv.profile or {})
        suggestions = merge_suggestions(
            suggestions,
            engineering_suggestions(profile, suggestions),
            merged,
            decided_cloud(rv.target_cloud, profile),
            profile.get("datastores") or [],
        )
        if suggestions:
            profile["suggestions"] = suggestions
        has_snapshot = bool(coverage.get("files_analysed"))
        analysed = {a for a in AREAS if a not in (coverage.get("not_analysed") or [])}
        analysed |= ai_areas(has_snapshot, ai_findings, "requirements" in analysed)
        all_findings = [
            RawFinding(
                f.area,
                f.severity,
                f.title,
                f.description,
                f.recommendation,
                f.rule_id,
                list(f.evidence or []),
                origin=f.origin,
                confidence=f.confidence if f.confidence is not None else 1.0,
            )
            for f in rows
        ]
        scores, overall = score(all_findings, analysed)
        ai_cov = dict(coverage.get("ai") or {})
        ai_cov.update(used=True, model=model)
        ai_cov["models"] = {**dict(ai_cov.get("models") or {}), **models}
        if dropped:
            ai_cov["dropped_ai"] = dropped
        ai_cov.pop("reason", None)
        ai_cov["review_retry"] = {**dict(ai_cov.get("review_retry") or {}), "pending": False, "succeeded": True}
        ai_cov["review_retry"].pop("next_attempt_at", None)
        if partial:
            ai_cov.update(partial=True, partial_reason=partial)
        if isinstance(cloud_retry, dict):
            ai_cov["cloud_retry"] = _retry_state(
                0, len(ai.CLOUD_RETRY_DELAYS), ai.CLOUD_RETRY_DELAYS, str(cloud_retry["error"])
            )
        else:
            ai_cov["cloud_retry"] = {"pending": False, "succeeded": not partial, "attempts": 0, "max_attempts": 0}
        coverage["ai"] = ai_cov
        coverage["not_analysed"] = [a for a in AREAS if a not in analysed]
        coverage["score_coverage"] = score_coverage(analysed)
        profile["ai"] = {k: v for k, v in extra.items() if k != "summary"}
        rv.profile, rv.coverage, rv.scores, rv.overall_score = profile, coverage, scores, overall
        if extra.get("summary"):
            rv.summary = str(extra["summary"])
        graph, _ = ai.narrative_input(profile)
        cloud = rv.target_cloud
    return (cloud_retry if isinstance(cloud_retry, dict) else None), graph, cloud


async def retry_ai_review(org_id: uuid.UUID, review_id: uuid.UUID, done: int = 0) -> None:
    """Background retry when the first AI call (summary/findings) failed for a rate limit or invalid
    output. On success the cloud options and narrative follow, each with its own retry if needed.
    State is kept in coverage.ai.review_retry; sources are re-read (prompts are never persisted)."""
    settings = get_settings()

    async def call() -> dict:
        snap, reqs, stage, cloud, _ = await _load_inputs(settings, org_id, review_id)
        async with sessionmaker()() as s, s.begin():
            await _bind(s, org=org_id, user=None, principal="system:review")
            rv = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one()
            profile = dict(rv.profile or {})
            rows = (await s.execute(select(Finding).where(Finding.review_id == review_id))).scalars().all()
        prior = [RawFinding(f.area, f.severity, f.title, f.description, f.recommendation, f.rule_id) for f in rows]
        mapping = (profile.get("cloud_mapping") or {}).get("rows") or []
        ai_profile = {k: v for k, v in profile.items() if k not in ("ai", "architecture_narrative")}
        findings, extra, model = await ai.review(settings, snap, reqs, ai_profile, prior, stage, cloud, mapping)
        return {"findings": findings, "extra": extra, "model": model}

    async def store(org: uuid.UUID, rid: uuid.UUID, retry: dict[str, object], result: dict | None = None) -> None:
        if result is None:
            await _update_retry(org, rid, "review_retry", retry)
            return
        cloud_req, graph, cloud = await _apply_ai_review(org, rid, result["findings"], result["extra"], result["model"])
        await _update_retry(org, rid, "review_retry", retry)
        if cloud_req is not None:
            _spawn(retry_cloud_options(org, rid, str(cloud_req["digest"]), cloud_req.get("preferred")))
        if graph is not None:
            async with sessionmaker()() as s, s.begin():
                await _bind(s, org=org, user=None, principal="system:review")
                rv = (await s.execute(select(Review).where(Review.id == rid))).scalar_one()
                profile = dict(rv.profile or {})
            narrative, nstate = await _narrative_once(settings, profile, cloud)
            await _update_narrative_retry(org, rid, nstate or {"pending": False, "attempts": 0}, narrative)
            if nstate is not None:
                _spawn(retry_narrative(org, rid))

    await _retry_loop(
        org_id,
        review_id,
        ai.REVIEW_RETRY_DELAYS,
        done,
        call,
        (NoModelAvailable,),
        store,
        "AI review",
    )


async def _narrative_attempts(org_id: uuid.UUID, review_id: uuid.UUID) -> int | None:
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal="system:review")
        rv = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one_or_none()
        retry = _pending(rv.coverage if rv is not None else None, "narrative_retry")
    return int(retry.get("attempts") or 0) if retry else None


async def resume_cloud_retries() -> int:
    """On startup, reschedule background AI retries (summary/findings, cloud options and architecture
    narrative) that a restart interrupted, with their remaining attempts. Discovery uses a narrow SECURITY
    DEFINER lookup (no tenant context yet); each review is then read and updated under its own organization's
    RLS binding."""
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=None, user=None, principal="system:review")
        pending = (await s.execute(sql_text("SELECT id, organization_id FROM acf.pending_cloud_retries()"))).all()
    resumed = 0
    for review_id, org_id in pending:
        try:
            review_done = await _review_attempts(org_id, review_id)
        except Exception:
            log.exception("could not resume AI retries for review %s", review_id)
            continue
        if review_done is not None:  # the summary call failed: it re-runs cloud options and narrative too
            if review_done >= len(ai.REVIEW_RETRY_DELAYS):
                settled = {"pending": False, "attempts": review_done, "max_attempts": len(ai.REVIEW_RETRY_DELAYS)}
                await _update_retry(org_id, review_id, "review_retry", settled)
            else:
                _spawn(retry_ai_review(org_id, review_id, review_done))
                resumed += 1
            continue
        try:
            rebuilt = await _rebuild_cloud_digest(org_id, review_id)
            narrative_done = await _narrative_attempts(org_id, review_id)
        except Exception:
            log.exception("could not resume AI retries for review %s", review_id)
            continue
        if rebuilt is not None:
            digest, preferred, done = rebuilt
            max_attempts = len(ai.CLOUD_RETRY_DELAYS)
            if done >= max_attempts:  # nothing left to try: settle the state instead of leaving it pending
                await _update_cloud_retry(
                    org_id, review_id, {"pending": False, "attempts": done, "max_attempts": max_attempts}
                )
            else:
                _spawn(retry_cloud_options(org_id, review_id, digest, preferred, done))
                resumed += 1
        if narrative_done is not None:
            max_attempts = len(ai.NARRATIVE_RETRY_DELAYS)
            if narrative_done >= max_attempts:
                await _update_narrative_retry(
                    org_id, review_id, {"pending": False, "attempts": narrative_done, "max_attempts": max_attempts}
                )
            else:
                _spawn(retry_narrative(org_id, review_id, narrative_done))
                resumed += 1
    return resumed


def schedule(org_id: uuid.UUID, review_id: uuid.UUID) -> None:
    _spawn(run_review(org_id, review_id))


async def cancel_background_tasks() -> None:
    """Cancel and await every background review/retry task (shutdown and test teardown)."""
    while _tasks:
        pending = list(_tasks)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        _tasks.difference_update(pending)
