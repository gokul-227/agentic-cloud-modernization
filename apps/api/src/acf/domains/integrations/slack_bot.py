"""The bot in Slack: plain-text commands from mentions and DMs, and review-completed summaries.

Permissions: every Slack user must link their Slack account to a platform account of the same
organization (owner decision 2026-12-06). Unlinked users can only use `help` and `link`; any other
command gets a one-time sign-in link by direct message instead of running. Linked users' commands
run with that user's own permissions (membership role, custom roles and scoped role assignments),
exactly as in the web app. A link is ignored once the user is no longer a member.
All Slack and repository text is untrusted data: it is parsed as a fixed command grammar only
and escaped before being echoed back."""

from __future__ import annotations

import logging
import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from acf.api.deps import OrgContext, _bind, member_context
from acf.config import Settings, get_settings
from acf.db import sessionmaker
from acf.domains.integrations import secrets_box
from acf.domains.integrations import slack as sl
from acf.domains.integrations.models import Integration, SlackUserLink
from acf.domains.review import engine
from acf.domains.review.models import Finding, Review
from acf.domains.workspace.models import Project, Workspace
from acf.errors import ProblemError
from acf.rbac import P

log = logging.getLogger(__name__)
PRINCIPAL = "system:slack"
SLACK_USER = re.compile(r"^[UW][A-Z0-9]{1,30}$")
SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
HELP = (
    "Commands:\n"
    "• `projects` — list projects\n"
    "• `review <project>` — start a review of all sources of a project\n"
    "• `status <project>` — latest review score and top findings\n"
    "• `link` — link your Slack account to your account (needed for everything except `help`)\n"
    "• `help` — this message\n"
    "Use `<workspace>/<project>` when two workspaces have a project with the same slug."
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


async def _start(ctx: OrgContext, project: Project) -> str:
    from acf.api.routers import reviews  # reuse the REST behaviour and its checks

    try:
        rv = await reviews.start_review(project.id, reviews.ReviewIn(), ctx)
    except ProblemError as exc:
        return f"Could not start a review of {sl.escape(project.name)}: {exc.title}. {exc.detail or ''}".strip()
    return (
        f"Started a review of *{sl.escape(project.name)}*. Say `status {project.slug}` to check on it. "
        f"<{_url(get_settings(), rv.id)}|Open>"
    )


async def _allowed(ctx: OrgContext, permission: str, project: Project | None = None) -> bool:
    try:
        if project is None:
            ctx.require(permission)
        else:
            await ctx.require_scoped(permission, workspace_id=project.workspace_id, project_id=project.id)
    except ProblemError:
        return False
    return True


def _denied(permission: str) -> str:
    return f"You do not have permission for that (`{permission}`). Ask an admin of your organization."


async def answer(settings: Settings, ctx: OrgContext, text: str) -> str:
    """Run one command as the linked user `ctx`."""
    s = ctx.session
    cmd, arg = parse(text)
    if cmd == "projects":
        if not await _allowed(ctx, P.PROJECT_READ):
            return _denied(P.PROJECT_READ)
        return await _projects(s)
    if cmd in ("review", "status"):
        if not arg:
            return f"Which project? `{cmd} <project>`."
        found = await _find_project(s, arg)
        if isinstance(found, str):
            return found
        if cmd == "review":
            if not await _allowed(ctx, P.REPO_ANALYZE, found):
                return _denied(P.REPO_ANALYZE)
            return await _start(ctx, found)
        if not await _allowed(ctx, P.PROJECT_READ, found):
            return _denied(P.PROJECT_READ)
        return await _status(settings, s, found)
    if cmd == "help":
        return HELP
    if cmd == "link":
        return "Your Slack account is already linked. To link another account, unlink it in the web app first."
    return f"I don't know `{sl.escape(cmd[:40])}`.\n{HELP}"


def _link_message(settings: Settings, org_id: uuid.UUID, integration_id: uuid.UUID, slack_user: str) -> str:
    token = sl.sign_link_token(settings, str(org_id), str(integration_id), slack_user)
    return (
        "To use me, link your Slack account to your account (one-time link, valid for 15 minutes, "
        f"works once): <{sl.link_url(settings, token)}|Link my Slack account>"
    )


async def handle_event(org_id: uuid.UUID, integration_id: uuid.UUID, event: dict[str, object]) -> None:
    """Run one command and reply. Called after the HTTP acknowledgement (Slack's 3-second limit)."""
    settings = get_settings()
    slack_user = str(event.get("user") or "")
    cmd, _ = parse(str(event.get("text") or ""))
    is_dm = event.get("channel_type") == "im"
    dm: str | None = None  # private message to the Slack user (link tokens never go to channels)
    reply: str | None
    try:
        async with sessionmaker()() as s, s.begin():
            await _bind(s, org=org_id, user=None, principal=PRINCIPAL)
            i = (await s.execute(select(Integration).where(Integration.id == integration_id))).scalar_one()
            if i.status != "active":
                return
            token = secrets_box.open_token(settings, i.credential_ref, "bot_token")
            if cmd == "help":
                reply = HELP
            elif not SLACK_USER.match(slack_user):
                return
            else:
                link = (
                    await s.execute(
                        select(SlackUserLink).where(
                            SlackUserLink.integration_id == integration_id, SlackUserLink.slack_user_id == slack_user
                        )
                    )
                ).scalar_one_or_none()
                ctx = None
                if link is not None:
                    await _bind(s, org=org_id, user=link.user_id, principal=f"user:{link.user_id}")
                    ctx = await member_context(s, org_id=org_id, user_id=link.user_id)
                if ctx is None:
                    note = (
                        "Your linked account is no longer a member of this organization, so the link is ignored. "
                        if link is not None
                        else ""
                    )
                    dm = note + _link_message(settings, org_id, integration_id, slack_user)
                    reply = None if is_dm else "Link your Slack account first: I sent you a direct message."
                    if note and not is_dm:
                        reply = "Your link is no longer valid: I sent you a direct message to re-link."
                else:
                    reply = await answer(settings, ctx, str(event.get("text") or ""))
        thread = event.get("thread_ts") or (event.get("ts") if event.get("type") == "app_mention" else None)
        if dm is not None:
            # Posting to a user id opens the bot's DM with that user (needs im:write).
            await sl.post_message(settings, token, slack_user, dm)
        if reply is not None:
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
