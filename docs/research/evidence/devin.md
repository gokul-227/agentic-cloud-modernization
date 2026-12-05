# Devin (Cognition) — competitor evidence

Research date: 2026-12-05. Method: one chrome-devtools tab, public pages only, read-only. Docs were read via the public `llms.txt` index and the per-page `.md` exports served by docs.devin.ai. No sign-in, no app.devin.ai UI, no tokens/cookies, no private APIs. Bundle/network analysis was not performed (docs exports were sufficient); stack notes below are inferences.

## Sources (all visited 2026-12-05)
- https://devin.ai/pricing
- https://docs.devin.ai/llms.txt (master index: Cloud 115 pages, Desktop 99, API 363, CLI, Enterprise)
- https://docs.devin.ai/_llms/en/cloud.txt
- https://docs.devin.ai/_llms/en/api.txt
- https://docs.devin.ai/get-started/devin-intro.md
- https://docs.devin.ai/onboard-devin/environment.md
- https://docs.devin.ai/onboard-devin/environment/blueprints.md
- https://docs.devin.ai/onboard-devin/knowledge-onboarding.md
- https://docs.devin.ai/product-guides/creating-playbooks.md
- https://docs.devin.ai/work-with-devin/deepwiki.md
- https://docs.devin.ai/work-with-devin/ask-devin.md
- https://docs.devin.ai/work-with-devin/devin-session-tools.md
- https://docs.devin.ai/integrations/slack.md
- https://docs.devin.ai/integrations/linear.md
- https://docs.devin.ai/integrations/jira.md
- https://docs.devin.ai/enterprise/deployment/overview.md
- https://docs.devin.ai/enterprise/features/usage-policies.md
- https://docs.devin.ai/admin/security.md
- https://docs.devin.ai/admin/billing/usage.md
- https://docs.devin.ai/admin/billing/enterprise.md
- https://docs.devin.ai/api-reference/overview.md
- https://docs.devin.ai/api-reference/authentication.md
- https://docs.devin.ai/api-reference/v3/sessions/post-organizations-sessions.md
- https://docs.devin.ai/product-guides/security-profiles.md
- https://docs.devin.ai/release-notes/overview.md (latest entry Dec 4, 2026)

Index-only (titles/descriptions read from llms.txt, page bodies not opened): Outposts, Bots, Automations, Oncall, Auto-triage, Devin Review, Code Scans, Devin Security, Skills, Memory/Dreaming, Plugins, OIDC, Secrets, Devin Connect, Dedicated private networking, MCP, CLI pages, Terraform provider, ACP WebSocket.

## Product summary and target customers
Confirmed: Devin is positioned as "an autonomous AI software engineer that can write, run and test code"; rule of thumb "if you can do it in three hours, Devin can most likely do it". Strengths listed: parallel ticket work (Linear/Jira), features, bug repro/fix, **code migrations, refactors and modernization** (language migrations, framework upgrades, monorepo splits, flag removal), PR review, codebase Q&A, tests, docs, customer-engineering prototypes.
Product surfaces (Dec 2026): Devin Cloud (VM sessions), Devin Desktop (IDE, ex-Windsurf lineage — "Tab" completions, Windsurf plugins, legacy Windsurf auth), Devin CLI, Devin Bots, DeepWiki/Ask Devin, Devin Review, Devin Security, Data Analyst agent (DANA).
Targets: individuals (Free/Pro/Max), teams up to 100 (Teams), enterprises with multi-org, SSO/SCIM, VPC needs.

## Capability inventory
| Capability | Description | Evidence | Status |
|---|---|---|---|
| Cloud sessions | Each session boots a fresh copy of an org snapshot on its own isolated VM; Ask vs Agent mode; @mentions of repos | environment.md, first-run (index), deployment/overview.md | confirmed |
| Session modes | `devin_mode`: normal, fast (2.5x faster, 2x cost), lite, ultra, fusion (multi-model routing) | post-organizations-sessions.md | confirmed |
| Session tools | Shell, IDE, Browser, Progress tab (unified log of commands/edits/browser), read-only Side Chats (`/btw`) | devin-session-tools.md | confirmed |
| Sleep/resume | Idle sessions sleep after 5 min (30 for Windows/GPU); messaging wakes; no usage while sleeping | admin/billing/usage.md | confirmed |
| Snapshots | Frozen bootable image; one active snapshot per platform per org (Linux, optional Windows/macOS); auto-rebuild on config change; session changes don't persist | environment.md | confirmed |
| Blueprints | Declarative environment spec (tools, deps, commands, env vars, secrets, file attachments, GitHub Actions steps, `runs-on` base image Ubuntu 24.04/26.04) | blueprints.md, index | confirmed |
| Agent-generated setup | "Set up your environment for this repo" → Devin explores repo → proposes blueprint as suggestion cards → human approves → build → snapshot | environment.md, blueprints.md | confirmed |
| Platforms | Linux, Windows VMs, macOS VMs (Xcode/iOS Simulator/TestFlight), NVIDIA T4 GPU, Android emulator | cloud index | confirmed (index) |
| Enterprise environment mgmt | Blueprint hierarchy, enterprise-wide rebuilds, rollout health page | enterprise index | confirmed (index) |
| Knowledge | Org instructions retrieved by triggers; auto-generated repo knowledge; ingests `.rules`, `.mdc`, `.cursorrules`, `.windsurf`, `CLAUDE.md`, `AGENTS.md`; "Accessed Knowledge" shown in session. **Deprecated**, migrating to Skills in Plugins | knowledge-onboarding.md | confirmed |
| Playbooks | Reusable task prompts with macros; org/enterprise/system scopes. **Moving to Skills**; new accounts get no Playbooks from Oct 24, 2026 | creating-playbooks.md | confirmed |
| Skills / Plugins | SKILL.md procedures in repos or Customize page; plugins bundle skills, rules, MCP servers, hooks; personal/org/enterprise scopes; marketplace | index | confirmed (index) |
| Memory & Dreaming | Cross-session notes of preferences/corrections; "Dreaming" reorganizes them | index | confirmed (index) |
| AGENTS.md | Auto-injected repo context, 16 KiB limit | index | confirmed (index) |
| DeepWiki | Auto-indexed repo wikis with architecture diagrams, source links; configurable via `.devin/wiki.json`; free public version at deepwiki.com; DeepWiki MCP at mcp.deepwiki.com | deepwiki.md | confirmed |
| Ask Devin ("Devin Search") | Codebase Q&A with "advanced code search", cited answers, planning that produces a high-context prompt to hand to an Agent session; session status shown inline | ask-devin.md | confirmed. A separately branded "Devin Search" page was not found in the Dec 2026 docs index; the search capability appears folded into Ask Devin (assumption) |
| CodeMaps | Trace views over code (keyboard-accessible) | release-notes Dec 4 2026 | confirmed (mention only) |
| Devin Review | PR review with findings, auto-review, review instructions, cost controls; API endpoints | index | confirmed (index) |
| Stacked PRs | Splits big changes into ordered GitHub PR stacks | index | confirmed (index) |
| Testing & recordings | End-to-end test after PR, video recordings as proof; Computer Use desktop | index | confirmed (index) |
| Browser previews / visual editing | Private preview URLs of apps on Devin's VM; edit in preview and send diffs | index, release notes | confirmed (index) |
| Automations | Event-driven sessions from Slack, Teams, GitHub, Linear, schedules, webhooks; scheduled sessions legacy | index | confirmed (index) |
| Devin Bots | Outcome-owning persistent agents that plan and start sessions; own Slack app, connections, secrets, usage limits; templates | index | confirmed (index) |
| Oncall / Auto-triage | Alert/incident investigation (PagerDuty, incident.io); Slack bug triage | index | confirmed (index) |
| Dynamic Workflows | Deterministic Python scripts orchestrating many sessions with resumable stages | index | confirmed (index) |
| Code Scans / Devin Security | Repo scans (perf, coverage, dead code, a11y), vuln findings, Security Bot remediation | index | confirmed (index) |
| Session Insights | AI analysis of completed sessions, improved prompts; API | index, API index | confirmed (index) |
| Secrets | Org/personal/repo/session secrets incl. site cookies and TOTP | index | confirmed (index) |
| Security Profiles | Reusable restriction bundles (network, MCP, git, gh CLI) bound to org/automation/session; enterprise floor | security-profiles.md | confirmed |
| OIDC workload identity | Keyless short-lived access to AWS, GCP, Vault, JFrog, Databricks | index | confirmed (index) |
| Outposts | Self-hosted workers: claim sessions from queue, provision machines, `devin-remote`, fleet API | index | confirmed (index) |
| Local Hands / handoff | Cloud session runs commands on user's machine; hand off from CLI/Claude Code/Codex to cloud | index | confirmed (index) |
| Devin CLI | Local agent, sandbox, subagents, hooks, MCP, skills, ACP editor integrations (JetBrains, Zed, Xcode), SSH into cloud VM | llms.txt | confirmed (index) |
| Devin Apps | Web apps served from Devin's machine at stable URL | index | confirmed (index) |

## End-to-end user workflow
1. Onboard: sign up, choose plan; Teams/Enterprise admins invite members, configure SSO/SCIM (enterprise: orgs, roles, budgets).
2. Connect: Settings > Connections → GitHub/GitLab/Bitbucket/Azure DevOps (enterprise admin then grants repos per org in Settings > Repositories); Slack/Teams/Linear/Jira apps; each user links Slack profile.
3. Environment: start a session "set up your environment" → Devin proposes blueprint cards → approve → build → snapshot. Or edit blueprint manually.
4. Analyze: repos auto-indexed → DeepWiki + Ask Devin for Q&A and planning → generated prompt seeds an Agent session.
5. Act: session (web, Slack @Devin, Linear assign/label, Jira Rovo agent or service user, API, automation, Bot). Devin works in VM with shell/IDE/browser; user can watch Progress, side-chat, take over.
6. Review: Devin opens PR (templates honored, stacked PRs optional), tests and records video; Devin Review can review; Devin responds to PR comments (bot-comment allowlist).
7. Approve: humans merge via their SCM; environment suggestions also require explicit Approve.

## Agent / automation model
- Planning: Ask Devin planning mode; Bots own outcomes and spawn sessions; Dynamic Workflows for deterministic fan-out (confirmed by index descriptions).
- Sandboxing: per-session isolated VM booted from snapshot; Security Profiles restrict network/MCP/git; CLI has OS-level sandbox with network filtering.
- Tools: shell, editor, browser, Computer Use desktop, MCP servers/marketplace, native Linear/Jira tools.
- Human-in-the-loop: suggestion cards approval, chat steering, side chats, take-over, PR review; Local Hands approval modes.
- Memory: Knowledge (deprecated) → Skills/Plugins; Memory + Dreaming; AGENTS.md; Session Insights feedback loop.
- Models: Adaptive router, Fusion (frontier lead + cheap sidekick); multiple providers; ChatGPT plan linking.

## Integrations and supported technologies
SCM: GitHub (incl. GHES, data residency), GitLab (16.6+, self-managed), Bitbucket Cloud/Data Center, Azure DevOps, custom git (Enterprise). Chat: Slack, Microsoft Teams, iMessage (Bots, non-enterprise). Tickets: Linear (assign, skill labels, @mention, triggers), Jira Cloud (Rovo Forge agent or OAuth service user). Ops: PagerDuty, incident.io, Pylon. Data: Databricks, MongoDB. Artifacts: Artifactory, CodeArtifact. Modernization: Devin for AWS Transform. IaC: Terraform provider. Editors: JetBrains, Zed, Xcode via ACP.

## Inferred architecture and tech stack (inferences labeled)
- Confirmed: "Brain" is a stateless service always in Cognition Cloud; "Devbox" is the execution VM; deployment choice moves only the Devbox. Cognition runs on AWS (security page). PrivateLink/IPSec for dedicated.
- Confirmed: queue + hypervisor resources exist in the Enterprise API ("Queue", "Hypervisors"); Outposts workers claim sessions from a queue.
- Inferred: snapshot = VM disk image built by a build pipeline from blueprint steps; sessions are copy-on-write clones (fast boot). Docs site is Mintlify (mintcdn.com asset URLs) — inferred from asset host.
- Inferred: API is Python-based (FastAPI-style operationIds like `handle_create_session_v3_organizations__org_id__sessions_post`).

## Public APIs / CLI / SDK
- REST v3: `https://api.devin.ai/v3/organizations/*` and `/v3/enterprise/*`; bearer tokens with `cog_` prefix; principals = Service Users (API keys) vs humans (PATs); RBAC permissions e.g. `UseDevinSessions` (`org.devins.use`), `ImpersonateOrgSessions` for `create_as_user_id`; cursor pagination.
- Resource groups: Sessions (create/list/get/messages/attachments/terminate/archive/tags/insights), Devin Review, Knowledge Notes, Playbooks, Secrets, Repositories, Snapshot Setup, Automations, Schedules, Git Connections/Permissions, Metrics, Consumption, Audit Logs, Guardrail Violations, Code Scans, Queue, Hypervisors, Users/Roles/Service Users/IdP Groups, Organizations, Budgets, Tags, IP Access List, Security Profiles, Plugins, Devin Connect, Review Triggers.
- ACP WebSocket: `wss://api.devin.ai/acp/live` (Agent Client Protocol, PAT).
- Devin MCP server (manage sessions/playbooks/knowledge from other agents); DeepWiki MCP (public).
- Devin CLI (`devin --cloud`, `/handoff`, `devin ssh`, `devin forward`, plugins, hooks); Terraform provider; legacy v1/v2.

## Pricing and packaging (devin.ai/pricing, 2026-12-05)
- Free $0 (light quota, Tab unlimited, Desktop download), Pro $20/mo, Max $200/mo, Teams $80/mo flat for up to 100 members (shared on-demand credits, 3 usage tiers, SAML/OIDC SSO, Devin Bots, multiplayer sessions), Enterprise custom (SCIM, RBAC, multi-org, teamspace isolation, VPC/dedicated deployment, custom git provider, Jira/MS Teams listed as Enterprise-column items).
- Cloud concurrency: up to 150 sessions (Pro/Max), 150 per user (Teams), unlimited (Enterprise).
- Metering: Enterprise billed in **ACUs** (Agent Compute Units) at order-form rate; self-serve uses plan quota then on-demand credits at API pricing. Usage = actions/complexity + VM time (small fraction); no charge while waiting/sleeping; Windows ~9% more; macOS same as Linux (promotional).
- Controls: budgets (shared pools, tree), per-user limits with tiers, IdP-group mappings, usage requests; Devin Coach flags inefficient prompts.
- No public per-ACU dollar price observed (assumption: contract-only).

## Security, compliance and data handling claims
SOC 2 Type II since Sept 2024; encryption in transit/at rest; MFA for staff; limited prod access on AWS; Trust Center trust.cognition.ai; vuln disclosure security@cognition.ai. Per-session isolated machines. Enterprise: SSO, SCIM, RBAC, audit logs, IP access list, security profiles, guardrail violations, OIDC keyless cloud access. Dedicated deployment: single-tenant VPC devbox, PrivateLink/IPSec, OpenVPN; MFA VPN not supported on Enterprise Cloud. Devin Connect gateway (outbound tunnel or PrivateLink policy proxy).

## UX patterns worth matching (our own words)
- "Configure by conversation": the agent inspects the repo and proposes environment steps as approvable cards.
- One unified progress timeline merging shell, edits and browser actions, with click-through details.
- Non-interrupting side questions against a running agent.
- Showing which knowledge/memory items the agent used in a run.
- Ask → plan → one-click hand-off into an execution session, with live status back in the Q&A thread.
- Video proof of end-to-end testing attached to PRs.
- Ticket-native triggers (assign agent / label) instead of copy-pasting into a separate UI.
- Usage tiers and budget trees surfaced to admins, with inline prompt-efficiency coaching.

## Limitations and gaps
- Brain always in Cognition Cloud; no fully self-hosted control plane (Outposts/dedicated only move execution).
- Concept churn: Knowledge deprecated, Playbooks moving to Skills (Oct 2026) — migration burden.
- Docs disclaim "documentation may be out of date".
- Scoped to ~3-hour tasks; no explicit cloud cost/FinOps, migration-wave planning or portfolio assessment features observed.
- ACU price not public; usage per message variable and hard to forecast.
- MFA VPNs incompatible with multi-tenant cloud.

## Build list (mapped to MASTER_SPEC modules)
1. Per-run isolated VM/container sandbox booted from a prebuilt image — M10
2. Declarative environment blueprint + image build pipeline + one active image per platform, auto-rebuild on change — M10
3. Agent-proposed environment setup with human approval cards — M10 / M9
4. Session lifecycle API: create, message, sleep/wake, terminate, archive, tags, attachments — M9
5. Agent modes / model routing (fast, lite, ultra, router, lead+sidekick) — M9
6. Unified run timeline (shell, file edits, browser) + read-only side chat + human take-over — M8
7. Repo indexing → auto wiki with architecture diagrams and source links, config file per repo — M3
8. Codebase Q&A with code search and citations, plan-to-session handoff — M3 / M8
9. Org knowledge as versioned skills/plugins; ingest AGENTS.md/CLAUDE.md/cursor rules; show accessed knowledge — M8 / M9
10. Cross-run memory with periodic consolidation — M9
11. Reusable task templates (playbooks/skills) with slash macros, org/enterprise scopes — M8
12. Chat integrations (Slack, Teams) with thread-synced sessions and per-user identity linking — M2
13. Ticket integrations (Linear assign/label, Jira agent or service-user) producing PRs — M2 / M8
14. SCM integrations incl. self-hosted GitLab/GHES/Bitbucket DC/Azure DevOps; per-org repo grants — M2 / M1
15. PR generation with templates, stacked PRs, comment-response, AI PR review — M8
16. Automated E2E testing with recorded video evidence on PRs; preview URLs — M8
17. Event/schedule/webhook automations and persistent outcome-owning bots — M9 / M13
18. Oncall/incident triage from PagerDuty/incident.io — M13
19. Code and security scans with assign-to-agent remediation — M14 / M4
20. Security profiles (network/MCP/git restrictions) with enterprise floor; guardrail violation log — M14
21. Secrets store (org/user/repo/session, cookies, TOTP) and OIDC keyless cloud credentials — M14 / M10
22. Self-hosted execution workers (queue claim, fleet API) and private connectivity gateway — M10 / M1
23. Usage metering unit (ACU-like), budgets tree, per-user tiers, consumption/metrics APIs — M1 / M6
24. RBAC, service users vs PATs, impersonation permission, SSO/SCIM, audit logs, IP allowlist — M1 / M14
25. Public REST + streaming (ACP-style WebSocket) API, MCP server, CLI, Terraform provider — M2 / M9
26. Session insights: post-run AI analysis and prompt improvement suggestions — M9 / M12
27. Multi-session deterministic workflow orchestration (fan-out, resumable stages) — M9
28. Modernization task recipes (language migration, framework upgrade, flag removal), AWS Transform-style handoff — M4 / M7 / M8
