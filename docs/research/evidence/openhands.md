# OpenHands — competitor evidence (Phase 0)

Research date: 2026-12-05. Method: one chrome-devtools tab (opened, then closed), read-only; shallow clones of the public repos (no code run, no dependencies installed). No sign-ups, tokens or cookies were used.

Important finding up front: the brief's URLs are out of date. `all-hands.dev` now redirects to **openhands.dev**, and `github.com/All-Hands-AI/OpenHands` redirects to **github.com/OpenHands/OpenHands**. That repo is **no longer the Python agent monorepo**. It is now "Agent Canvas", a React/TypeScript/Electron frontend (`@openhands/agent-canvas` v1.49.0). The agent controller, event stream, runtime, LLM layer, condensers and security analyzer were rebuilt in the "V1" rework and moved to **github.com/OpenHands/software-agent-sdk**. So I cloned that repo as well. The V0 names in the brief map to V1 code like this: AgentController -> `Agent.step` plus `LocalConversation.run`; EventStream -> append-only event log and `EventStore`; Runtime -> `Workspace` and Agent Server; microagents -> "skills".

## Sources (all visited 2026-12-05)
Web (one tab):
- https://www.all-hands.dev -> redirected to https://www.openhands.dev/ (home)
- https://www.openhands.dev/pricing
- https://www.openhands.dev/enterprise
- https://docs.openhands.dev/llms.txt (full docs index, ~97 KB)
- https://docs.openhands.dev/openhands/usage/cloud/openhands-cloud.md
- https://docs.openhands.dev/openhands/usage/agent-canvas/backends.md
- https://docs.openhands.dev/openhands/usage/agent-canvas/acp-agents.md
- https://docs.openhands.dev/openhands/usage/agent-canvas/prebuilt-automations.md
- https://docs.openhands.dev/openhands/usage/agent-canvas/architecture.md
- https://docs.openhands.dev/openhands/usage/api/v1.md
- https://docs.openhands.dev/sdk/arch/overview.md
- https://docs.openhands.dev/sdk/arch/design.md
- https://docs.openhands.dev/sdk/arch/security.md
- https://docs.openhands.dev/sdk/guides/agent-server/docker-sandbox.md
- https://docs.openhands.dev/openhands/usage/settings/security-settings.md (404)

Source code (shallow clones, read only):
- https://github.com/All-Hands-AI/OpenHands -> OpenHands/OpenHands @ 4788dd6 (2026-12-05), at `/private/tmp/claude-501/s/434089023084/scratchpad/openhands`
- https://github.com/OpenHands/software-agent-sdk @ 5e7f386 (2026-12-05), at `/private/tmp/claude-501/s/434089023084/scratchpad/openhands-sdk`

Referenced but not cloned: OpenHands/automation (Automation Server), OpenHands/extensions (skills registry), OpenHands/sandbox-server (REST V1 control plane), OpenHands/OpenHands-CLI.

## License per directory (confirmed from clones)
| Repo / directory | License |
|---|---|
| OpenHands/OpenHands (root `LICENSE`, whole repo) | MIT ("Copyright 2025 OpenHands contributors"). There is **no `enterprise/` directory** at HEAD, so the "MIT except enterprise dir" note in the task no longer applies to this repo. I found no other LICENSE files. Enterprise features now appear to be closed or separately distributed (assumed). |
| software-agent-sdk (root `LICENSE`): `openhands-sdk/`, `openhands-tools/`, `openhands-workspace/`, `openhands-agent-server/` | MIT ("Copyright 2026 OpenHands contributors") |
| software-agent-sdk `clients/typescript/LICENSE` | Own LICENSE file (the TypeScript client) |
| software-agent-sdk `tests/fixtures/plugins/.../LICENSE` | Test fixture only |
| Dependency: litellm | Pinned in `openhands-sdk/pyproject.toml` (`litellm>=1.108.3,<1.109`). It is MIT-licensed upstream (assumed from general knowledge, not checked here). |

## Product summary and target customers
OpenHands bills itself as "the open platform for agentic software development". It has four product surfaces (confirmed, home page navigation):
1. **Agent Canvas**: a self-hosted control center (web or Electron) for conversations and automations. It can switch between several "backends".
2. **OpenHands Cloud**: a hosted backend at app.all-hands.dev. You log in with GitHub, GitLab or Bitbucket.
3. **Agent Control Plane / Enterprise**: self-hosted in your VPC on AWS, Azure or GCP, with RBAC, SSO, audit logs, budgets and policies.
4. **Software Agent SDK**: Python, TypeScript and REST APIs. It is the engine behind the CLI, Cloud and Canvas. Its README reports a SWE-Bench score of 77.6.

Targets: individual developers (free OSS), teams (Teams plan), and enterprises running agents across the SDLC. The enterprise page names C3.ai as a customer and offers a whitepaper titled "Modernizing Legacy Applications with AI Agents" (confirmed). Positioning is "bring your own agent" and "bring your own LLM": it runs OpenHands, Claude Code, Codex, Gemini CLI, Pi and OpenCode through ACP.

## Capability inventory
| Capability | Description | Evidence | Status |
|---|---|---|---|
| Conversational coding agent | Agent edits files, runs terminal commands and browses, inside a workspace | sdk README; `openhands-tools/openhands/tools/{terminal,file_editor,browser_use}` | confirmed |
| Multi-backend switching | Canvas connects to local, Docker, VM, Cloud or DigitalOcean backends. Settings, LLMs, MCP and automations are scoped per backend. | docs agent-canvas/backends | confirmed |
| Third-party agents through ACP | Agent Server spawns the Claude Code, Codex, Gemini, Pi or OpenCode CLI and talks JSON-RPC over stdio | docs acp-agents; `agent/acp_agent.py` | confirmed |
| Automations (cron and webhook) | Scheduled or event-driven runs, with templates for PR review, issue-to-PR, Slack monitor, CI fix, security remediation and Linear/Jira triage | home page; docs automations/*; prebuilt-automations | confirmed |
| Automations as code with Git sync | Export, import and sync automations to a Git repo or CI | docs agent-canvas/git-sync, ci-deployment | confirmed (from index) |
| "Software Factory" use case | Four automations take a GitHub issue through dev, review, test and merge | docs use-cases/software-factory (index entry) | confirmed (title and summary only) |
| Skills (formerly microagents) | Repo, keyword, path-glob, task, org/user and global skills, with a public registry | docs overview/skills*; `sdk/skills/trigger.py` | confirmed |
| Plugins | Bundle skills, hooks, MCP servers, agents and commands | docs overview/plugins; `sdk/plugin` | confirmed |
| MCP support | MCP servers as tools, including MCP OAuth | `sdk/mcp`; `agent_server/mcp_router.py` | confirmed |
| Context condensation | LLM-summarizing condenser with soft and hard triggers | `sdk/context/condenser/README.md` | confirmed |
| Security analyzer and confirmation | Risk level per action (LOW, MEDIUM, HIGH, UNKNOWN). Policies: AlwaysConfirm, NeverConfirm, ConfirmRisky. Analyzers: LLM-based, ensemble, GraySwan, and shell-AST "policy rails". | `sdk/security/*`; docs sdk/arch/security | confirmed |
| Stuck detection | Detects repeated action/observation pairs, repeated errors, monologues and alternating patterns | `sdk/conversation/stuck_detector.py` | confirmed |
| Critic / goal judge | Critic implementations (agent_finished, empty_patch, API); goal runner and judge | `sdk/critic/impl`, `sdk/conversation/goal/` | confirmed (code), purpose partly inferred |
| Sandboxes | Docker, Apptainer, remote API, cloud, "agent_sandbox", and a warm pool with deferred init | `openhands-workspace/*`; docs agent-server guides | confirmed |
| Sub-agents and delegation | delegate, task and child_conversation tools; sub_agents router | `openhands-tools/.../delegate`, `task`, `child_conversation` | confirmed |
| Ask-user / HITL | ask_user tool and endpoint, reactions, message edit | `event_router.py` (`/ask_user`, `/reactions`) | confirmed |
| Budget and cost tracking | Cost per workspace and conversation stats. Budgets on Teams and Enterprise. | `workspace/base.py register_cost`; `conversation_stats.py`; pricing | confirmed |
| RBAC, SSO/SAML, audit logs | Teams and Enterprise only | pricing, enterprise | confirmed (marketing claim) |
| Integrations | GitHub, GitLab, Bitbucket, Slack, Linear, Jira, Notion, Microsoft Teams, Datadog (mentioned) | home, docs index, README | confirmed |
| VS Code in the sandbox | vscode router and code-server proxy | `agent_server/vscode_router.py`, `code_server_proxy.cjs` | confirmed |
| Legacy modernization | Whitepaper only; no product module | enterprise page | confirmed (content only) |

## End-to-end user workflows
Confirmed from docs and the home page unless noted otherwise.
1. **Onboarding**: download Agent Canvas (OSS) or start a Teams trial. Cloud uses GitHub, GitLab or Bitbucket OAuth plus ToS acceptance. First-time setup covers choosing an agent (OpenHands or ACP), connecting a backend, adding an LLM, and launching a first automation.
2. **Connect**: add a backend (name, host URL, API key) under Manage Backends. Add LLM profiles and secrets. Install the Git provider app or Slack app. Add MCP servers and skills under "Customize".
3. **Analyze**: start a conversation on a repo and branch (the last pick is remembered per backend). The agent explores using terminal, file editor, glob/grep and browser tools. Skills are injected by keyword, path or repo.
4. **Act**: the agent edits code in its workspace, runs tests, and opens a PR through the Git provider. Automations do the same on a cron schedule or webhook.
5. **Review**: the UI streams the event feed (actions and observations). Users can see files, diffs (`git_changes`) and VS Code, and can react to or edit messages.
6. **Approve**: in confirmation mode, risky actions stop and wait for user approval (ConfirmRisky threshold). Engineers keep "review, approval, and merge" (home page). The enterprise page also says "From event to PR, no human in the loop", with runs governed by cost and security policy.

## Agent/automation model
- **Loop**: `Agent.step()` (`openhands-sdk/openhands/sdk/agent/agent.py`) builds an LLM view from the event log, calls the LLM with tools, turns tool calls into `ActionEvent`s, runs security analysis and confirmation, executes them (with a parallel executor for batches), and emits `ObservationEvent`s. `LocalConversation.run()` (`conversation/impl/local_conversation.py`) drives the steps under a state lock and handles pause, cancel and stuck detection.
- **Planning**: task_tracker and planning_file_editor tools, plus "planning conversations" in Canvas. The goal runner and judge live in `conversation/goal/`.
- **Sandboxing**: isolation is optional by design ("Optional Isolation over Mandatory Sandboxing", per the design doc). Docker, Apptainer and remote or cloud workspaces run the Agent Server inside the sandbox, and the SDK talks to it over REST/WS (`RemoteConversation`).
- **Tools**: terminal, file_editor, apply_patch, glob, grep, browser_use, task_tracker, delegate/task/child_conversation, ask_user, MCP tools, and client tools.
- **Human in the loop**: confirmation policies, ask_user, pause and resume, reactions, and message edits.
- **Memory**: the append-only event log is the only mutable state (`ConversationState`) and is persisted, so a conversation can be replayed or resumed. Condensation adds summaries as tombstone events. `context/memory.py` and project_memory exist on the server (purpose assumed).

## Integrations and supported technologies
Git hosts: GitHub, GitLab, Bitbucket. Chat: Slack, Microsoft Teams. PM and issues: Linear, Jira. Docs: Notion. LLMs: any model through LiteLLM, with LLM profiles, a router and fallback strategy. Agents: OpenHands, Claude Code, Codex, Gemini CLI, Pi, OpenCode (ACP). Runtimes: local, Docker, Apptainer, VM, DigitalOcean Managed Agents, Sail, OpenHands Cloud, Kubernetes (agent_sandbox `deploy`, assumed). Clouds for Enterprise: AWS, Azure, GCP.

## Inferred architecture and tech stack
Confirmed from code and docs:
- **Agent Canvas**: React, React Router, Vite, Tailwind, Electron, i18n, MSW mocks, Playwright E2E, PostHog telemetry. Helm chart in `helm/`. Distributed as the npm package `@openhands/agent-canvas`.
- **Agent Server**: FastAPI (APIRouters for `/conversations`, `/conversations/{id}/events`, `/bash`, `/file`, `/git`, `/mcp`, `/skills`, `/hooks`, `/acp`, `/init`, `/auth`, `/settings`, `/vscode`, ...), with WebSocket event streaming (`sockets.py`, `pub_sub.py`). Docker runtime provisioning lives in `docker_runtime/`.
- **SDK**: Python, Pydantic immutable models with discriminated unions, LiteLLM.
- **Automation Server** is a separate service. **Sandbox Server** exposes `/api/v1` (app-conversations, sandboxes start/pause/resume, sandbox-specs).
- Marketing site: Next.js/React on Vercel (inferred from React error #418 and Vercel scripts in the CSP), with HubSpot and PostHog. Docs are on Mintlify.

Inferred: the Cloud and Enterprise control plane is a closed service that creates one sandbox per conversation, each hosting an Agent Server (the architecture doc states this at a high level).

## Public APIs/CLI/SDK surface
- Python SDK: `LLM`, `Agent`, `Conversation`, `Tool`, Workspaces (`DockerWorkspace`, `DockerDevWorkspace`, Apptainer, Remote/Cloud).
- Agent Server REST/WS API (OpenAPI in `agent_server/openapi.py`), including endpoints to set a conversation's security analyzer, force condensation, and get or sync skills.
- TypeScript client (`clients/typescript`, separate repo `OpenHands/typescript-client`).
- Sandbox Server REST V1 (`/api/v1/app-conversations`, `/api/v1/sandboxes`, `/api/v1/sandbox-specs/search`).
- OpenHands CLI (separate repo). Agent images: `ghcr.io/openhands/agent-server:latest-python`.

## Pricing and packaging (confirmed, pricing page)
| Plan | Price | Notes |
|---|---|---|
| Open Source | Free | MIT, laptop or shared VM, single or shared identity, BYO LLM key, any agent, automations, community support |
| Teams | $500/month, 10 users included, +$50/user/month, 30-day trial | Self-hosted, multi-user identity and RBAC, built-in integrations, budgeting, SSO/SAML, 1 org, capped at 5,000 sessions/month, best-effort email support |
| Enterprise | Custom | Unlimited seats and orgs, enterprise agreement, SLA support, CSM, uncapped usage |

All plans are listed as self-hosted. The hosted Cloud backend is documented separately; its pricing was not seen on this page.

## Security, compliance and data handling claims
- Trust Center hosted on Vanta (app.vanta.com/openhands.dev/trust/...). I did not open it, so no specific certifications are confirmed here.
- Claims (enterprise page): self-host in your VPC; code, data and execution stay within your security boundary; RBAC; SSO; centralized policies; sandboxed execution; centralized audit logs; usage and cost attribution; budgets.
- Code-level controls (confirmed): secret registry and redaction (`_secret_redaction.py`, `secret_registry.py`, `SkipSecretMasking`), action risk analysis, confirmation policies, shell-AST policy rails, and Agent Server API key auth (`auth_router.py`). The README points to SELF_HOSTING.md for hardening guidance.

## UX patterns worth matching (our own words)
- A single home launcher with a prompt box, repo and branch picker, model picker, and a "recommended automations" shelf.
- A backend switcher that switches all scoped settings at once. The last selection is remembered per backend and checked again quietly in the background.
- Automation cards that show the schedule, LLM profile, last status and repo, plus a recent-activity timeline.
- A template gallery organised by SDLC area (code review, CI/CD, incident response, security, project management).
- A six-stage pipeline that reads like a story: signal, plan, execute, validate, ship, monitor.
- Event-feed transcripts with live diffs and an embedded VS Code for inspection.

## Limitations and gaps
- General-purpose SDLC coding agent: it has no cloud architecture discovery, FinOps, migration-wave planning or IaC estate analysis. Modernization appears only in a whitepaper.
- Teams is capped at 5,000 sessions per month. Governance features (RBAC, SSO, budgets) are paywalled.
- Sandboxing is opt-in by default, so the local mode runs tools in the host process.
- The product is split across many repos (Canvas, SDK, automation, sandbox-server, extensions, CLI), and the docs still contain old URLs (app.all-hands.dev).
- Security analysis relies on LLM-predicted risk plus heuristics. Risk can come back as UNKNOWN.

## Build list (mapped to MASTER_SPEC modules)
1. Event-sourced agent run log (append-only, typed events, replayable) — M9, M10
2. Agent step loop with a parallel tool executor and stuck detection — M9
3. Pluggable workspace abstraction (local, Docker, remote, K8s) with a warm pool — M10
4. Agent server per sandbox with a REST and WebSocket event stream — M10
5. Risk-scored actions, confirmation policies and shell policy rails — M14, M10
6. Approval inbox for risky actions and ask-user prompts — M8, M14
7. Context condenser (summarize the older half; soft and hard triggers) — M9
8. Provider-agnostic LLM layer with profiles, routing, fallback and cost tracking — M9, M6
9. Skills registry (repo, keyword, path, org and global) plus a plugin bundle format — M8, M9
10. MCP client with OAuth plus a tool registry — M2, M9
11. ACP adapter so third-party agent CLIs (Claude Code, Codex, Gemini) can run — M9
12. Automation engine (cron and webhooks) with templates: PR review, CI fix, issue-to-PR, security remediation — M8, M13
13. Automations-as-code with Git sync — M8, M13
14. Multi-backend and multi-tenant workspace management with RBAC, SSO and budgets — M1, M14
15. Git provider integrations (GitHub, GitLab, Bitbucket) and chat and PM integrations (Slack, Teams, Jira, Linear) — M2
16. Sub-agent delegation and child conversations — M9
17. Critic or goal judge to validate completion (empty-patch check, finished check) — M8
18. Secret registry with output redaction — M14
19. Per-run cost attribution dashboards — M6, M14
20. Embedded IDE/diff viewer for reviewing a run — M8

## Architecture patterns to adopt
All paths are relative to `software-agent-sdk/` (clone at `/private/tmp/claude-501/s/434089023084/scratchpad/openhands-sdk`) unless noted. The code is MIT; we would adopt the patterns and write our own implementation.

1. **Single mutable state with an append-only event log.** All agents, tools and LLM configs are immutable Pydantic models. Only `ConversationState` mutates. Files: `openhands-sdk/openhands/sdk/conversation/state.py`, `conversation/event_store.py`, `event/base.py` (frozen `Event` with id and timestamp), `sdk/arch/design` doc.
2. **Typed action/observation events.** LLM-convertible events (`event/llm_convertible/{action,observation,message,system}.py`) form the only interface between the LLM and the tools. Non-LLM events cover condensation, security, hooks, user actions and errors.
3. **Tool = Definition + Executor + declared resources.** Files: `openhands-sdk/openhands/sdk/tool/tool.py` (`ToolDefinition`, `ToolExecutor`, `ToolAnnotations`, `DeclaredResources` used for safe parallelism), `tool/registry.py`, `tool/spec.py`. Parallel execution is in `agent/parallel_executor.py`.
4. **Agent step separated from the run loop.** The `Agent` is stateless (`agent/agent.py`: `step`, `_get_action_event`, `_requires_user_confirmation`, `_execute_actions`). The conversation owns locking, pause, cancel and persistence (`conversation/impl/local_conversation.py`). A remote twin with the same interface talks to the server (`conversation/impl/remote_conversation.py`).
5. **Workspace abstraction for sandboxes.** `openhands-sdk/openhands/sdk/workspace/base.py` (`execute_command`, `file_upload/download`, `git_changes`, cost registration). Implementations are in `openhands-workspace/openhands/workspace/{docker,apptainer,remote_api,cloud,agent_sandbox}`. Docker provisioning and proxying are in `openhands-agent-server/openhands/agent_server/docker_runtime/`.
6. **The agent server runs inside the sandbox.** A FastAPI router per concern is at `openhands-agent-server/openhands/agent_server/*_router.py`; event pub/sub over WebSocket is in `pub_sub.py`, `sockets.py`, `event_service.py`; deferred init and the warm pool are in `init_router.py`; leases are in `conversation_lease.py`.
7. **Security analyzer plus confirmation policy as separate, pluggable parts.** `sdk/security/analyzer.py` (`SecurityAnalyzerBase.security_risk`, `analyze_pending_actions`), `risk.py` (ordered LOW, MEDIUM, HIGH, UNKNOWN), `confirmation_policy.py` (AlwaysConfirm, NeverConfirm, ConfirmRisky), `ensemble.py`, `llm_analyzer.py`, and deterministic shell rails in `defense_in_depth/policy_rails.py` with `_shell_ast.py`.
8. **Condensation as tombstone events and a View.** `sdk/context/condenser/{base,llm_summarizing_condenser,pipeline_condenser}.py`, `event/condenser.py` (`Condensation.apply`), `context/view/view.py` with properties that preserve tool-call pairing. Soft triggers vs hard reset are described in `context/condenser/README.md`.
9. **LLM abstraction over LiteLLM.** `sdk/llm/llm.py`, `llm_registry.py`, `fallback_strategy.py`, `router/`, `llm_profile_store.py`, plus `exceptions/` (context-window classifier). Pinned at `openhands-sdk/pyproject.toml`.
10. **Skills with typed triggers (successor to microagents).** `sdk/skills/trigger.py` (KeywordTrigger, TaskTrigger, PathTrigger), `skills/skill.py`, `skills/fetch.py` (public registry sync); org, user and repo scopes are covered in the docs.
11. **Stuck detection.** `sdk/conversation/stuck_detector.py` (thresholds for repeated action/observation pairs, action errors, monologue, alternating pattern).
12. **Hooks and critics.** `sdk/hooks/` (conversation hooks), `sdk/critic/impl/{agent_finished,empty_patch}.py`, goal judge in `sdk/conversation/goal/`.
13. **ACP bridge for external agents.** `sdk/agent/acp_agent.py`, `agent_server/acp_router.py`.
14. **Frontend to server contract discipline** (OpenHands/OpenHands `AGENTS.md`): the server contract comes first, then a generated typed TS client, then the UI. Canvas declares a `compatibility.minimumAgentServer` version in `config/defaults.json`.
