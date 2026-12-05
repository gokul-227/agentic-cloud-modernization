# GitHub Copilot — competitor evidence (Phase 0)

Research date: 2026-12-05. Method: chrome-devtools, one own tab, read-only, public pages only. Docs pages were read as public HTML text. No product UI was used, no settings were touched, and no tokens or cookies were read.

## Sources (all visited 2026-12-05)
- https://github.com/features/copilot (marketing and pricing cards)
- https://docs.github.com/en/copilot/concepts/copilot-surfaces/copilot-on-github (the old `concepts/agents/coding-agent/about-coding-agent` and `.../cloud-agent/about-cloud-agent` URLs both redirect here)
- https://docs.github.com/en/copilot/concepts/agent-capabilities/agent-powered-workflows-and-operations/code-review
- https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-the-firewall
- https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/customize-the-agent-environment
- https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/create-custom-agents
- https://docs.github.com/en/copilot/concepts/prompting-and-context/custom-instructions
- https://docs.github.com/en/copilot/concepts/customizations/mcp
- https://docs.github.com/en/copilot/concepts/prompting-and-context/spaces
- https://docs.github.com/en/copilot/reference/copilot-billing/request-based-billing-legacy/copilot-requests
- https://docs.github.com/en/copilot/get-started/plans
- https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/risks-and-mitigations
- Tried, returned 404: /en/copilot/concepts/agents/{cloud-sandboxes,automations,custom-agents}

Not covered: the changelog, the Trust Center, and video descriptions (time-boxed). There was no bundle or network analysis.

## Product summary and target customers
GitHub Copilot is positioned as an "AI coding agent" spanning a desktop app, CLI, IDEs (VS Code, Visual Studio, JetBrains, Xcode, Eclipse), github.com and GitHub Mobile. As of 2026 the core concept is "Copilot in the cloud": a session (conversation plus agent activity) runs in an environment (cloud sandbox, GitHub Actions runner, or a remote custom environment), and the user can move between clients. The "coding agent" has been renamed **Copilot cloud agent**. Targets range from individuals (Free to Max) to organizations and enterprises (Business, Enterprise, and "Copilot access" for GitHub Enterprise Cloud). It is not available on GitHub Enterprise Server.

## Capability inventory
| Capability | Description | Evidence | Status |
|---|---|---|---|
| Cloud agent (issue/PR to PR) | Start from an issue or PR. The agent plans, edits, tests and opens a draft PR on a `copilot/` branch. `@copilot` on a PR pushes to that PR's branch | copilot-on-github, risks-and-mitigations | confirmed |
| Parallel sessions | One session per task, tracked in one view (Agents tab, github.com/copilot) | features/copilot, copilot-on-github | confirmed |
| Cross-surface session continuity | Cloud-sandbox sessions resume across app, CLI, VS Code, web and mobile | copilot-on-github | confirmed |
| Three environment types | Cloud sandbox (can span repos in one org; data kept for the life of the account), Actions runner (one repo; data kept 28 days; self-hosted and larger runners allowed), Remote custom env (registered Linux machine or codespace) | copilot-on-github, customize-the-agent-environment | confirmed |
| Setup steps | The `copilot-setup-steps.yml` workflow preinstalls tools and can switch to larger, self-hosted or Windows runners or enable LFS. `copilot-code-review.yml` does the same for review | customize-the-agent-environment | confirmed |
| Agent firewall | Default-deny egress plus a recommended allowlist. Configured per org and per repo under "Internet access". Blocked calls are reported in the PR body or a comment | customize-the-firewall | confirmed |
| Automations | Reusable agent tasks run on demand, on a schedule or from triggers (e.g. a weekly missing-tests check) | features/copilot, copilot-on-github, risks | confirmed (trigger list not read) |
| Copilot code review | PR review that suggests fixes you can apply in a click. Available on web, CLI, Mobile, IDEs and Azure DevOps. Supports automatic reviews, an effort level, "Copilot approvals", MCP and skills in review, dependency scans and excluded files | code-review | confirmed (section titles only for some) |
| Review for unlicensed members | An org can let members without a license use review, billed as AI-credit usage | code-review | confirmed |
| Local change review | Review local changes before opening a PR | features/copilot | confirmed |
| Self-validation | The agent runs CodeQL, checks new dependencies against the Advisory DB (malware and High/Critical CVEs), runs secret scanning and gets a Copilot code review before finishing. Each check can be disabled | risks-and-mitigations | confirmed |
| Custom instructions | Personal, repository (including path-scoped) and organization levels with a precedence order. Prompt files for on-demand use | custom-instructions | confirmed |
| Skills and plugins | Repo "skills" for repeatable workflows; MCP servers, skills and plugins can be found on GitHub | features/copilot | confirmed (details not read) |
| Custom agents | Agent profiles at repo, org (`.github`/`.github-private`) and enterprise level | create-custom-agents | confirmed |
| MCP | Works on every surface. Repo and personal MCP servers. GitHub MCP server plus MCP Registry. Org policy (off by default) for Business and Enterprise | mcp | confirmed |
| Connectors | GitHub-verified MCP servers: connect once, use everywhere. Work in cloud sandboxes but not on Actions | mcp | confirmed |
| Spaces | Curated context (repos, code, PRs, issues, notes, images, uploads) that syncs automatically and can be shared with admin/editor/viewer roles, or publicly | spaces | confirmed |
| Memory | Copilot Memory: persistent understanding of repos and preferences across sessions | copilot-on-github | confirmed (not read in depth) |
| Model choice | Auto selection, manual pick, BYOK cloud providers, local models (Ollama, Foundry Local), "Copilot Fusion" multi-model tiers | features/copilot | confirmed |
| Third-party agents | Claude Code and Codex agents (Pro and above) | features/copilot | confirmed |
| Benchmarks | Public comparison of models and harnesses | features/copilot | confirmed |

## End-to-end workflows
1. **Onboard**: pick a plan, or get a seat from an org. An org admin enables policies (cloud agent, code review, MCP, paid usage). The repo admin can disable Copilot per repo.
2. **Connect**: add context with the repo selector, the + menu or @mentions (repo, branch, file, issue, PR, space). Add connectors and MCP servers. Add custom instructions, skills and agents. Optionally add setup steps, firewall allowlist entries, secrets and variables.
3. **Analyze**: chat about the repo, or ask Copilot to plan (plan mode, `/plan` in the CLI).
4. **Act**: assign an issue to Copilot, mention `@copilot` on a PR, or start a session from github.com/copilot, the Agents tab, an IDE, the CLI or Mobile. The agent works in its environment and pushes to a `copilot/*` branch. Steering comments are allowed mid-session.
5. **Review**: the agent self-validates (CodeQL, dependencies, secrets, Copilot review). It opens a draft PR with a session-log link in each commit message. Humans review, and Copilot code review can be requested.
6. **Approve**: workflows wait for "Approve and run workflows" by a writer unless that is set to automatic. The agent cannot mark the PR ready, approve it or merge it. The requester cannot approve. Agent-identity PRs need one extra approval.

## Agent/automation model
- **Planning**: plan mode and `/plan`. Chat flows into agentic work within the same session.
- **Sandboxing**: ephemeral Actions runner, cloud sandbox or a custom host. The firewall covers the Bash tool and the built-in Playwright MCP. It does **not** cover other MCP servers or setup-step processes, and GitHub admits bypasses are possible.
- **Tools**: built-in tools (branch, file update, PR creation), Bash, Playwright MCP, user MCP servers and connectors.
- **Human in the loop**: write-access-only triggering (comments from non-writers are never shown to the agent), single-branch push, restricted credentials (no raw `git push`), draft PRs, a workflow approval gate, and extra-approval rules.
- **Prompt-injection mitigation**: hidden characters and HTML comments are stripped from issue and PR text.
- **Audit**: commits authored by Copilot with the requester as co-author, signed ("Verified"), plus session logs and audit-log events.
- **Memory**: Copilot Memory across sessions. Spaces provide shared, evergreen context.
- **Automations**: shared automations are attributed to Copilot and need an extra review. Personal automations are attributed to their creator.

## Integrations and supported technologies
IDEs: VS Code, Visual Studio, JetBrains, Xcode, Eclipse. Also github.com, GitHub Mobile, the Copilot CLI, the Copilot desktop app and Azure DevOps (review). Linux by default, Windows runners optional. Models: Haiku 4.5, GPT-5 mini, Opus (Pro+), BYOK and local models. Agents: Claude Code and Codex. MCP Registry and connectors. Code review is language-agnostic.

## Inferred architecture and tech stack (INFERENCES)
- *Inferred*: a session service decoupled from compute, with pluggable environment backends (Actions job, managed sandbox VM/container, remote agent on a customer host).
- *Inferred*: an egress proxy enforcing allowlists at the sandbox network layer for Bash and Playwright processes only.
- *Inferred*: the agent runs as a GitHub App identity with scoped, branch-restricted push. Commits are signed server-side.
- *Inferred*: a policy engine with enterprise, org and repo inheritance ("most restrictive" wins).
- Not analyzed: frontend bundles and network calls.

## Public APIs/CLI/SDK surface
Copilot CLI (`/plan`, prompts), the GitHub MCP server, the MCP Registry, `@copilot` mentions and issue assignment, config files (`.github/workflows/copilot-setup-steps.yml`, `copilot-code-review.yml`, repo instruction files, agent profiles in `.github`/`.github-private`), and Actions variables (legacy firewall config). The REST endpoints for agent tasks were not checked.

## Pricing and packaging (confirmed 2026-12-05)
| Plan | Price | AI credits (base + flex = total) |
|---|---|---|
| Free | $0 | allowance; 2,000 completions/mo; auto model only |
| Student | free | allowance; no third-party agents |
| Pro | $10/user/mo | 1,000 + 500 = 1,500 (page card says "$15 monthly total credits") |
| Pro+ | $39 | 3,900 + 3,100 = 7,000 ($70 credits); premium models, audit logs |
| Max | $100 | 10,000 + 10,000 = 20,000 ($200 credits); priority models |
| Business | $19/seat | 1,900 per user |
| Enterprise | $39/seat | 3,900 per user |
| Copilot access | $0 (GHEC) / $10 standalone | metered only |

Usage-based "GitHub AI Credits" have applied since June 2026. Under the legacy request billing, code review costs 13 premium requests, the cloud agent 1 per session (times the model multiplier) plus 1 per steering comment. Cloud and Actions compute draw on a separate monthly account allowance, and code review also uses Actions minutes. A promo offers 30% off Fusion until Dec 31.

## Security, compliance and data handling claims
Firewall with a recommended allowlist, plus the HITL controls listed above. Chat data retention is 28 days on Actions and the life of the account in cloud sandboxes. Content exclusions, SSO enforcement for org data, and a read-only session without write access. Validation is built in without needing GHAS licenses. The Trust Center and certifications were not reviewed.

## UX patterns worth matching (our own words)
- A single "home" where you start a task and monitor many parallel agent sessions.
- Sessions as first-class objects that you can resume from any client, with a log linked from every commit.
- Report blocked network calls inline in the PR so users can widen the allowlist.
- Agent output is always a draft PR. The agent can never self-approve, and CI waits for a human click.
- Layered instruction and config files checked into the repo, with clear precedence.
- Shareable curated context bundles that stay in sync with their sources.

## Limitations and gaps
- The firewall does not cover MCP servers or setup steps, and can be bypassed.
- Actions sessions are limited to one repo and cannot hand off across clients. Cloud sandboxes lack custom compute and self-hosted runners.
- Spaces that mix data from several orgs may break in the cloud.
- Not available on GHES. The Free tier cannot use Copilot in the cloud.
- Pricing is complex (credits, flex, compute allowance, review cost).
- There is no cloud-migration, FinOps or modernization-assessment focus. It is a general coding agent.

## Build list (mapped to MASTER_SPEC modules)
1. Issue/ticket to agent task to draft PR pipeline on a dedicated agent branch — M8
2. Parallel agent session dashboard with live logs and mid-run steering — M8/M9
3. Session object that is portable across web, CLI and IDE clients — M9
4. Pluggable execution backends: managed sandbox, CI runner, customer-hosted runner — M10
5. Repo-declared environment setup file (tools, runner size, OS) — M10
6. Default-deny egress firewall with org/repo allowlists and inline blocked-request reports; also cover MCP processes (a gap in Copilot) — M10/M14
7. Agent self-validation gate: SAST, dependency CVE/malware check, secret scan, AI review before the PR — M8/M14
8. AI PR reviewer with effort levels, auto-review rules and one-click fixes; allowed for unlicensed seats via metered billing — M8
9. HITL guardrails: write-access triggers, no self-approve or merge, CI approval gate, extra approval for bot PRs — M14
10. Prompt-injection sanitizing of untrusted issue and comment text — M14
11. Signed, co-authored agent commits that link to session logs, plus audit-log events — M14
12. Layered custom instructions (user, org, repo, path) and prompt files — M9
13. Custom agent profiles at repo, org and enterprise level — M9
14. MCP client plus a curated registry and connect-once connectors — M2
15. Shared context "spaces" with RBAC and auto-sync — M3
16. Persistent per-repo agent memory — M3/M9
17. Scheduled and event-triggered automations with clear attribution — M13
18. Model router (auto, manual, BYOK, local) with cost/quality tiers — M9
19. Delegation to third-party agents (Claude Code, Codex-style) — M9
20. Tiered seat plus credit billing with spend policies and metered overage — M1
21. Enterprise, org and repo policy inheritance (most-restrictive wins) — M1/M14
