"""Connector catalogue. Every connector has the same shape (research: Starko/Devin/OpenHands/AWS
Transform): one-click setup → credential *reference* only → declared capabilities → events in →
actions out (risky actions need approval). `status` is honest: only implemented connectors are
`available`; others are listed with the phase that delivers them."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Connector:
    key: str
    name: str
    category: str  # code | chat | tickets | cloud | observability | agent
    setup: str  # builtin | app_install | oauth | role | api_key
    description: str
    reads: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    status: str = "planned"  # available | needs_platform_setup | planned
    platform_settings: tuple[str, ...] = ()  # settings the platform owner must configure
    docs: str | None = None
    extra: dict[str, str] = field(default_factory=dict)


CATALOGUE: tuple[Connector, ...] = (
    Connector(
        "upload",
        "Code upload",
        "code",
        "builtin",
        "Upload a .zip of any repository.",
        ("source code",),
        (),
        "available",
    ),
    Connector(
        "public_git",
        "Public GitHub repository",
        "code",
        "builtin",
        "Snapshot any public GitHub repository by URL.",
        ("source code",),
        (),
        "available",
    ),
    Connector(
        "mcp",
        "MCP server",
        "agent",
        "api_key",
        "Use reviews and findings from Claude, Cursor, VS Code or any MCP client with an API key.",
        ("projects", "reviews", "findings"),
        ("start review", "update finding status"),
        "available",
    ),
    Connector(
        "github",
        "GitHub",
        "code",
        "app_install",
        "Install the GitHub App on chosen repositories: private-repo reviews, review on every pull request, "
        "@mentions in PR comments, fix pull requests.",
        ("repositories", "pull requests", "issues"),
        ("comment", "open pull request (approval)"),
        "needs_platform_setup",
        ("ACF_GITHUB_APP_ID", "ACF_GITHUB_APP_SLUG", "ACF_GITHUB_PRIVATE_KEY", "ACF_GITHUB_WEBHOOK_SECRET"),
    ),
    Connector(
        "slack",
        "Slack",
        "chat",
        "app_install",
        "Talk to the bot in channels and DMs; review summaries and approval cards.",
        ("mentions", "messages to the bot"),
        ("post message", "approval cards"),
        "planned",
    ),
    Connector(
        "jira",
        "Jira",
        "tickets",
        "oauth",
        "Create tickets from findings; sync status.",
        ("projects", "issues"),
        ("create issue",),
        "planned",
    ),
    Connector(
        "linear",
        "Linear",
        "tickets",
        "oauth",
        "Create issues from findings; sync status.",
        ("teams", "issues"),
        ("create issue",),
        "planned",
    ),
    Connector(
        "aws",
        "AWS",
        "cloud",
        "role",
        "One-click CloudFormation stack creates a read-only role (SecurityAudit + ViewOnlyAccess + Cost "
        "Explorer read) trusted by our identity with a per-connection external id. No keys shared.",
        ("resources", "configuration", "cost and usage"),
        (),
        "needs_platform_setup",
        ("ACF_AWS_PLATFORM_PRINCIPAL_ARN",),
    ),
    Connector(
        "azure",
        "Azure",
        "cloud",
        "role",
        "App registration with a federated credential trusting our issuer and the Reader role; inventory via "
        "Azure Resource Graph. Unverified against a real tenant.",
        ("resources", "configuration"),
        (),
        "needs_platform_setup",
        ("ACF_CLOUD_OIDC_ISSUER", "ACF_CLOUD_OIDC_PRIVATE_KEY"),
        extra={"verification": "unverified"},
    ),
    Connector(
        "gcp",
        "Google Cloud",
        "cloud",
        "role",
        "Service account with roles/viewer (+ roles/cloudasset.viewer) via workload identity federation; "
        "inventory via Cloud Asset Inventory. Unverified against a real project.",
        ("resources", "configuration"),
        (),
        "needs_platform_setup",
        ("ACF_CLOUD_OIDC_ISSUER", "ACF_CLOUD_OIDC_PRIVATE_KEY"),
        extra={"verification": "unverified"},
    ),
    Connector("gitlab", "GitLab", "code", "oauth", "Repositories and merge requests.", ("repositories",), ("comment",)),
    Connector(
        "bitbucket", "Bitbucket", "code", "oauth", "Repositories and pull requests.", ("repositories",), ("comment",)
    ),
    Connector(
        "teams", "Microsoft Teams", "chat", "app_install", "Talk to the bot in Teams.", ("mentions",), ("post message",)
    ),
    Connector(
        "sentry", "Sentry", "observability", "oauth", "Production errors feed bug findings.", ("issues", "events")
    ),
    Connector(
        "datadog",
        "Datadog",
        "observability",
        "api_key",
        "Metrics and monitors feed performance and cost findings.",
        ("metrics", "monitors"),
    ),
)
BY_KEY = {c.key: c for c in CATALOGUE}
