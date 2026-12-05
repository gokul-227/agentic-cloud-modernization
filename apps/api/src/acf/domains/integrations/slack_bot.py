"""The bot in Slack: plain-text commands from mentions and DMs, and review-completed summaries.

Permissions: Slack users are not mapped to platform users yet, so every bot action runs as the
system principal ``system:slack`` with the permissions of the built-in ``developer`` role at
most (read projects/reviews, start a review). Nothing destructive is reachable from Slack.
All Slack and repository text is untrusted data: it is parsed as a fixed command grammar only
and escaped before being echoed back."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from acf.api.deps import OrgContext, _bind
from acf.auth import Identity
from acf.config import Settings, get_settings
from acf.db import sessionmaker
from acf.domains.audit.service import Actor
from acf.domains.integrations import secrets_box
from acf.domains.integrations import slack as sl
from acf.domains.integrations.models import Integration
from acf.domains.review import engine
from acf.domains.review.models import Finding, Review
from acf.domains.workspace.models import Project, Workspace
from acf.errors import ProblemError
from acf.rbac import BUILTIN_ROLES

log = logging.getLogger(__name__)
PRINCIPAL = "system:slack"
BOT_ROLE = "developer"  # ceiling for anything the bot does
SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
HELP = (
    "Commands:\n"
    "• `projects` — list projects\n"
    "• `review <project>` — start a review of all sources of a project\n"
    "• `status <project>` — latest review score and top findings\n"
    "• `help` — this message\n"
    "Use `<workspace>/<project>` when two workspaces have a project with the same slug."
)


@dataclass
class SlackContext(OrgContext):
    """An organization context for the bot: system principal, developer permissions at most."""

    @property
    def actor(self) -> Actor:
        return Actor("system", "slack")


def _ctx(session: AsyncSession, org_id: uuid.UUID) -> SlackContext:
    return SlackContext(
        session=session,
        identity=Identity(kind="system"),
        org_id=org_id,
        role_key=BOT_ROLE,
        permissions=BUILTIN_ROLES[BOT_ROLE].permissions,
        ip=None,
    )


def parse(text: str) -> tuple[str, str]:
    """Strip mentions (``<@U123>``) and split into (command, argument)."""
    words = [w for w in text.split() if not (w.startswith("<@") and w.endswith(">"))]
    if not words:
        return "help", ""
    return words[0].lower(), " ".join(words[1:]).strip()


def _url(settings: Settings, review_id: uuid.UUID) -> str:
    return f"{settings.public_base_url.rstrip('/')}/app/reviews/detail/?id={review_id}"


async def _find_project(s: AsyncSession, ref: str) -> Project | str:
    ws_slug, _, slug = ref.rpartition("/")
    stmt = (
        select(Project, Workspace.slug)
        .join(Workspace, Workspace.id == Project.workspace_id)
        .where(Project.slug == slug.lower(), Project.archived_at.is_(None))
    )
    if ws_slug:
        stmt = stmt.where(Workspace.slug == ws_slug.lower())
    rows = (await s.execute(stmt)).all()
    if not rows:
        return f"No project `{sl.escape(ref)}`. Try `projects`."
    if len(rows) > 1:
        options = ", ".join(f"`{w}/{p.slug}`" for p, w in rows)
        return f"More than one project is called `{sl.escape(slug)}`: use one of {options}."
    return rows[0][0]


async def _projects(s: AsyncSession) -> str:
    rows = (
        await s.execute(
            select(Project.name, Project.slug, Workspace.slug)
            .join(Workspace, Workspace.id == Project.workspace_id)
            .where(Project.archived_at.is_(None))
            .order_by(Workspace.slug, Project.slug)
            .limit(50)
        )
    ).all()
    if not rows:
        return "No projects yet. Create one in the web app."
    return "Projects:\n" + "\n".join(f"• {sl.escape(n)} — `{w}/{p}`" for n, p, w in rows)


async def _status(settings: Settings, s: AsyncSession, project: Project) -> str:
    rv = (
        await s.execute(
            select(Review).where(Review.project_id == project.id).order_by(Review.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    name = sl.escape(project.name)
    if rv is None:
        return f"{name} has not been reviewed yet. Say `review {project.slug}`."
    if rv.status != "completed":
        detail = f" ({sl.escape(rv.stage)})" if rv.stage else ""
        err = f": {sl.escape(rv.error)}" if rv.status == "failed" and rv.error else ""
        return f"Latest review of {name} is *{rv.status}*{detail}{err}. <{_url(settings, rv.id)}|Open>"
    return await summary(settings, s, project, rv)


async def summary(settings: Settings, s: AsyncSession, project: Project, rv: Review) -> str:
    findings = (
        (await s.execute(select(Finding).where(Finding.review_id == rv.id, Finding.status == "open"))).scalars().all()
    )
    counts = (
        await s.execute(
            select(Finding.severity, func.count()).where(Finding.review_id == rv.id).group_by(Finding.severity)
        )
    ).all()
    score = f"{rv.overall_score:g}/100" if rv.overall_score is not None else "not scored"
    by_sev = ", ".join(f"{n} {sev}" for sev, n in sorted(counts, key=lambda c: SEV_RANK.get(c[0], 9))) or "none"
    lines = [f"*{sl.escape(project.name)}* — review score *{score}* · findings: {by_sev}"]
    top = sorted(findings, key=lambda f: SEV_RANK.get(f.severity, 9))[:5]
    if top:
        lines.append("Top findings:")
        lines += [f"• [{f.severity}] {sl.escape(f.title)}" for f in top]
    lines.append(f"<{_url(settings, rv.id)}|Full report>")
    return "\n".join(lines)


async def _start(s: AsyncSession, org_id: uuid.UUID, project: Project) -> str:
    from acf.api.routers import reviews  # reuse the REST behaviour and its checks

    ctx = _ctx(s, org_id)
    try:
        rv = await reviews.start_review(project.id, reviews.ReviewIn(), ctx)
    except ProblemError as exc:
        return f"Could not start a review of {sl.escape(project.name)}: {exc.title}. {exc.detail or ''}".strip()
    return (
        f"Started a review of *{sl.escape(project.name)}*. Say `status {project.slug}` to check on it. "
        f"<{_url(get_settings(), rv.id)}|Open>"
    )


async def answer(settings: Settings, s: AsyncSession, org_id: uuid.UUID, text: str) -> str:
    cmd, arg = parse(text)
    if cmd == "projects":
        return await _projects(s)
    if cmd in ("review", "status"):
        if not arg:
            return f"Which project? `{cmd} <project>`."
        found = await _find_project(s, arg)
        if isinstance(found, str):
            return found
        return await (_start(s, org_id, found) if cmd == "review" else _status(settings, s, found))
    if cmd == "help":
        return HELP
    return f"I don't know `{sl.escape(cmd[:40])}`.\n{HELP}"


async def handle_event(org_id: uuid.UUID, integration_id: uuid.UUID, event: dict[str, object]) -> None:
    """Run one command and reply. Called after the HTTP acknowledgement (Slack's 3-second limit)."""
    settings = get_settings()
    try:
        async with sessionmaker()() as s, s.begin():
            await _bind(s, org=org_id, user=None, principal=PRINCIPAL)
            i = (await s.execute(select(Integration).where(Integration.id == integration_id))).scalar_one()
            if i.status != "active":
                return
            token = secrets_box.open_token(settings, i.credential_ref, "bot_token")
            reply = await answer(settings, s, org_id, str(event.get("text") or ""))
        thread = event.get("thread_ts") or (event.get("ts") if event.get("type") == "app_mention" else None)
        await sl.post_message(settings, token, str(event["channel"]), reply, str(thread) if thread else None)
    except Exception:
        log.exception("slack command failed for integration %s", integration_id)


async def notify_review_completed(org_id: uuid.UUID, review_id: uuid.UUID) -> None:
    """Engine completion listener: post a summary to the project's linked channel, if any."""
    settings = get_settings()
    async with sessionmaker()() as s, s.begin():
        await _bind(s, org=org_id, user=None, principal=PRINCIPAL)
        rv = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one_or_none()
        if rv is None:
            return
        project = (await s.execute(select(Project).where(Project.id == rv.project_id))).scalar_one()
        link = (project.settings or {}).get("slack")
        if not isinstance(link, dict) or not link.get("channel") or not link.get("integration_id"):
            return
        i = (
            await s.execute(select(Integration).where(Integration.id == uuid.UUID(str(link["integration_id"]))))
        ).scalar_one_or_none()
        if i is None or i.provider != "slack" or i.status != "active":
            return
        token = secrets_box.open_token(settings, i.credential_ref, "bot_token")
        text = "Review finished. " + await summary(settings, s, project, rv)
    await sl.post_message(settings, token, str(link["channel"]), text)


engine.completion_listeners.append(notify_review_completed)
