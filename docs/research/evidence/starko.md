# Starko: competitor evidence (Phase 0)

Researched 2026-12-05. Read-only: one browser tab, public pages only. No sign-up, no login, and no tokens or cookies read. Page text was treated as data. **[C]** means confirmed on a public Starko page. **[A]** means our assumption or inference.

## Sources (all visited 2026-12-05)
- https://www.starko.one/ (home)
- https://www.starko.one/how-it-works
- https://www.starko.one/pricing
- https://www.starko.one/security
- https://www.starko.one/developers
- https://www.starko.one/integrations
- https://www.starko.one/channels
- https://www.starko.one/changelog (v1.25.0 Skills, v1.24.1 PR state/Gantt)
- https://www.starko.one/product/starko-ai
- https://www.starko.one/product/sandboxes
- https://www.starko.one/product/pull-requests
- https://www.starko.one/product/improvements
- https://www.starko.one/product/session-replay
- https://www.starko.one/product/error-tracking
- https://www.starko.one/product/mcp
- https://www.starko.one/product/skills
- https://www.starko.one/product/procedures
- https://www.starko.one/product/knowledge
- https://www.starko.one/product/workflows
- https://www.starko.one/product/slack
- https://www.starko.one/product/ai-assistant
- https://www.starko.one/compare
- https://www.starko.one/about
- https://www.starko.one/llms.txt (updated 2026-10-25)
- Listed in the nav but not read in depth: /product/projects, /product/ticketing, /product/sla, /product/outbound, /product/crm, /product/enrichment, /product/analytics, /product/command-l, /customers, /case-studies, /blog, /openapi.json, /.well-known/agent-skills/index.json, /dpa, /privacy-policy

## Product summary and target customers
Starko calls itself a "product factory: customer feedback in, merged pull requests out" [C]. It combines four things:
1. An omnichannel support suite: inbox, AI answers, knowledge base, ticketing, CRM, SLAs and workflows.
2. Product signals: session replay with AI friction analysis, and JS error tracking.
3. Its own coding agent, "Starko AI", which runs in per-run cloud sandboxes.
4. An in-app pull request review and merge panel with evidence and a reviewer agent.

The target customers look like small and mid-size SaaS and web-product teams. Starko sells itself as a cheaper replacement for Intercom, Zendesk, Gorgias and Help Scout that "also fixes what customers report" [C, /compare]. It also compares itself with background coding agents such as Factory, Warp and Conductor [C]. Starko Global Corporation is founder-led (Stefan Vukmanovic), and the company has Montenegro and Balkans roots, judging by its Viber emphasis [C/A].

## Capability inventory
| Capability | Description | Evidence | Status |
|---|---|---|---|
| Omnichannel inbox | Website widget, email, WhatsApp, Instagram, Viber, Slack, web chat (llms.txt also lists Telegram and Messenger) | /channels, /llms.txt | C |
| AI support assistant | Answers from public knowledge base articles in the customer's language, with configurable tone and length, optional citations, and handover to a human. Tools come from MCP servers and HTTP actions | /product/ai-assistant | C |
| Knowledge hub | Public and private articles. Imports from a website crawl (100 pages), PDF or Markdown files. "Topic gaps" are rebuilt hourly from failed answers | /product/knowledge | C |
| Ticketing | List, board, table and Gantt views; PR chip on each ticket; a merge closes the ticket | /changelog, home | C |
| Auto-classification | Tickets in repo-linked projects are classified as bug, feature, docs gap or question. Incomplete bug reports get a note listing what is missing | /how-it-works | C |
| Session replay | Records DOM events (not video). Buffered on the device and uploaded only on a trigger: JS error, API error, failed action, rage click, conversation or manual. Inputs always masked; `starko-mask` / `starko-no-capture` classes; 7- or 30-day retention | /product/session-replay | C |
| AI friction verdicts | Replay is rebuilt in a sandbox into a model-readable timeline. Verdict is Smooth, Hesitation, Confusion, Dead end or Inconclusive, with a confidence and cited [mm:ss] moments. Clips under 10 s or 50 events are skipped | /how-it-works | C |
| Error tracking | Uncaught errors grouped by message, file and top stack frame. A ticket is filed on a second visitor or a repeat within 24 h. Cap of 20 tickets per day; "Still happening" counter updates; noise filtering | /product/error-tracking | C |
| Improvements (recommendations) | Auto-filed at Confusion/Dead end ≥70% confidence (≥60% if the visitor described the problem). 90-day dedupe turns repeats into "sightings". Each has a size and a credit cap. Accept or decline (decline asks for a reason). Weekly Monday digest | /product/improvements | C |
| Starko AI fix run | Autonomous run to a draft PR. Fixed contract: reproduce, smallest change, verify, screenshots, PR. About 45 min cap | /product/starko-ai | C |
| Starko AI session | Pairing mode, up to 2 h (ends after 15 min idle). Enter queues a message; Cmd+Enter steers. End session pushes a draft PR; Continue session resumes on the same branch | /product/starko-ai | C |
| Crews | Larger work is split across up to 5 agents; a crew review merges their PRs into one | home | C |
| Cloud sandboxes | One per run: 4 vCPU, 8 GB, 10 GB disk. Node 24, Docker Compose, Playwright/Chromium, gh. Self-setup in about 4 min; warm snapshots; signed preview URL valid 1 h | /product/sandboxes | C |
| Secrets handling | Asks only for the secrets the repo's manifests name. Stored encrypted and injected at launch; the agent sees names, not values | /product/sandboxes | C |
| PR evidence panel | Summary, Evidence, Timeline and Files tabs. Reproduction status, verification commands with exit codes, before/after screenshots. Test command re-run by Starko itself. PR body sections: Problem, Reproduction, Fix, Verification, Risk, Out of scope | /product/pull-requests | C |
| Reviewer agent | Rates risk (low/med/high) plus side effects, compatibility and performance; verdict approve or revise. Diffs of 40 lines or fewer skip review unless they touch sensitive paths. Can also review humans' PRs | /product/pull-requests | C |
| Auto-revision loop | Triggered by a reviewer revise, red CI, or a GitHub "changes requested" review. Capped at 1 per PR by default (0–5 per project) | /product/pull-requests | C |
| Merge from app | Owners and admins only. Merge is pinned to the last-seen commit. A PR closed unmerged becomes an eval case; reverts are marked in the ledger | /product/pull-requests | C |
| Repo context / memory | Project context researched from the repo, agent instructions, and "repo-learnings" (up to 5 facts per run, stored as backlog tickets) | /product/starko-ai | C |
| Auto-dispatch policies | Off / complete bug reports / bugs and docs / bugs, docs and xs-s changes. Monthly budget of 0–1000 runs; 1 live run per project; 3 automated attempts per ticket | /product/starko-ai, /how-it-works | C |
| Skills | SKILL.md format (references/, scripts/, assets/), versioned and immutable once published. Available in Cmd+L, Slack, MCP and coding sessions. Scripts run in an ephemeral sandbox only after approval; network off by default | /changelog, /product/skills | C |
| Procedures | Document-style agent playbooks with blocks: step, if/else, wait for approval, tool, ask customer, lookup, handoff, end | /product/procedures | C |
| Ticket workflows | Visual graph with triggers (manual, event, schedule, webhook), AI-if, AI step with a JSON schema, sandboxed JS/Python code, approvals. Limits: 1000 runs/day, 500 AI calls/day | /product/workflows | C |
| Slack app | A "foreman" per project channel plus a DM assistant. Approve/Decline cards expire in 24 h and are idempotent | /product/slack | C |
| MCP server | `https://v2.starko.one/api/mcp`, Streamable HTTP, OAuth 2.1 + PKCE, scopes tools:read/tools:write, one-time approval tokens valid 10 min, 120 calls/min | /product/mcp | C |
| Cmd+L in-app copilot | Chat over the workspace tools | home, nav /product/command-l | C (page not read) |
| CRM / enrichment / outbound / analytics | Clients, companies, tenants, deals; enrichment; outbound; reporting | nav, /product/workflows (CRM events) | C (names only) |
| Cost per change | Each PR shows a dollar or credit cost and "visitors spared"; Statistics page | home, /product/improvements | C |

## End-to-end workflow
1. **Onboard**: sign up free, then connect GitHub (Starko GitHub App) or GitLab and link a repo to a project [C]. Install the widget, then turn on session replay and error reporting, both off by default [C].
2. **Connect**: add channels (WhatsApp, email, etc.), import the knowledge base, connect Slack and optionally MCP [C]. Run "Set up the sandbox": the agent reads the manifests, asks for the named secrets, installs, starts the services and the app, proves it works with a screenshot, saves the commands and builds a warm snapshot [C].
3. **Analyze**: conversations become tickets. Replays get verdicts. Errors are grouped. Classification and completeness checks run. Recommendations are deduplicated, then sized and costed [C].
4. **Act**: a person accepts the recommendation, or the per-project auto-dispatch policy fires, or someone mentions @starko in a ticket, Slack or a GitHub comment [C]. A pre-flight check covers the GitHub App, the repo, the credit cap, the balance and any already-live run [C]. The agent runs in a sandbox and works to its contract. A crew is used for larger work [C].
5. **Review**: the reviewer agent and CI run. Revise loops stay within the cap. GitHub reviews are mirrored into the ticket [C].
6. **Approve**: an owner or admin merges in the in-app panel. The ticket closes and the cost is recorded in the ledger [C].

## Agent and automation model
- **Planning**: the coordinator ("Starko") decides what to build, writes the brief, verifies, reviews and keeps the ledger. The coding agent "Starko AI" writes the code [C]. Crew delegation goes up to 5 sub-agents with a combined review [C]. The model vendor is not disclosed [A: likely a frontier API model, because Enterprise offers "self-hosted models"].
- **Sandboxing**: an ephemeral VM or container per run, with Docker inside, a hard timer and self-deletion [C]. The PR token is scoped to one repository [C]. Skill scripts and workflow code run in separate ephemeral sandboxes with allowlisted domains [C].
- **Tools**: shell, file edit, test runner, Playwright browser, gh, and git push to its own branch [C].
- **Human in the loop**: nothing auto-merges. Approval cards are used, and data-changing MCP and Slack actions need one-time confirmations [C].
- **Memory**: repo-learnings tickets, project context, agent instructions, skills, the prior-run thread, and evals from closed PRs [C].
- **Prompt-injection stance**: ticket text, conversations and recordings are passed in as untrusted data [C].
- **Budgets**: credit caps per recommendation, monthly run budgets, and daily AI and code quotas [C].

## Integrations and supported technologies
- **Channels**: WhatsApp Business, Instagram, Viber, email (custom domains), Slack, web widget, and Telegram/Messenger per llms.txt [C].
- **Business tools**: Salesforce, Shopify, Gmail, Stripe, plus MCP bring-your-own tools and HTTP actions [C].
- **Code hosts**: GitHub (first class) and GitLab (mentioned once on the home page) [C].
- **MCP clients**: Claude, Claude Code, Cursor, VS Code [C].
- **Sandbox stacks**: Node/JS ecosystem and Docker Compose services [C]. Other languages are not stated [A: probably weaker].

## Inferred architecture and tech stack
- Marketing site: Next.js with Turbopack (`/_next/static/immutable/chunks/turbopack-*`) [C from script URLs]. The app lives at v2.starko.one, with chat.starko.one referenced for the product API [C]. Meta Pixel and Google Ads tags are present [C].
- [A] The app is probably also Next.js, judging by the URL shapes `/dashboard/tickets/...?...view=board` and the tsx and pnpm demos. There is a multi-tenant workspace model with RBAC enforced at both the app and data layers, possibly Postgres row-level security [A].
- "Durable workflows" with deduplicated agent actions [C] point to a durable-execution engine with idempotency keys [A: Temporal, Inngest or similar].
- The sandbox runtime is [A] a Firecracker-style microVM provider such as E2B, Daytona or Modal, since it offers snapshots, Docker-in-sandbox and signed port previews.
- Replay is [A] built on rrweb (DOM event recording, canvas sampling).

## Public APIs, CLI and SDK surface
- Public marketing API: `GET /api/md`, `GET /api/blog-md/{slug}`, `POST /api/contact`, `/openapi.json`, `/llms.txt`, `/.well-known/agent-skills/index.json`, and Markdown content negotiation via `Accept: text/markdown` [C].
- Product API: needs a workspace and is documented privately [C].
- MCP server: docs at v2.starko.one/docs/mcp (not visited) [C].
- Widget configuration: identity verification, customer data passthrough, a `release` parameter, and CSS mask classes [C].
- No CLI or SDK was seen [C, absence].

## Pricing and packaging
- **Free**: permanent and needs no card. Includes $20 a month of AI usage, the inbox, AI answers, ticketing, replays, errors, recommendations and "a few" Starko AI runs [C].
- **Standard and Pro**: monthly plans with prices shown only in the app. They add more usage and runs, and overage is billed on demand [C].
- **Enterprise**: custom. Adds self-hosted models, bare-metal or dedicated runners, SSO, audit log, data residency, and a partner/reseller program [C].
- Usage is counted in credits per run, for example "up to 200 credits" for a small improvement and 250 for a bug [C].

## Security, compliance and data handling claims
- Claimed [C]: per-workspace isolation, owner/admin/member RBAC, encrypted OAuth credentials, cryptographic identity verification for widget users, idempotent agent actions, durable workflows, workspace-scoped file storage, CSV export, and a DPA page.
- Replay data stays on the device until a trigger, inputs are always masked, and retention is limited [C]. Secrets are never shown to the agent [C].
- No SOC 2 or ISO 27001 claim was seen [C, absence]. SSO and audit log are Enterprise only [C].

## UX patterns worth matching (our own words)
- A recommendation card that combines evidence, affected-user count, size, cost estimate and Accept/Decline in one place, plus a statistics view of decisions over the last 30 days.
- A chat-style run thread with a collapsible "worked for Xm" step log, plus a Console, Changes and live Preview tab beside it.
- Queue-versus-steer message semantics while an agent is working.
- A PR panel with an Evidence tab that shows commands and exit codes, a clear "unverified" banner when no checks ran, and before/after screenshots.
- An at-a-glance limits table on each feature page (timeouts, caps, who can act).
- Approval cards that work across surfaces (web, Slack, MCP), expire and cannot run twice.
- A guided environment setup that asks only for the missing secrets.

## Limitations and gaps
- Scope is product and app-level code only. There is nothing on cloud infrastructure, IaC, migration, FinOps, data pipelines or architecture discovery [C, absence].
- Sandboxes are JS/Node-centric. There is no stated support for JVM, .NET, Python monorepos or mainframe code [A].
- Single-repo runs. There is no cross-repo or system-level modernization [A].
- Enterprise compliance is thin: no published certifications, and SSO and audit log are Enterprise only [C].
- Prices are hidden behind the app [C].
- GitLab support is mentioned only once and is not detailed [C].
- The model and provider are not disclosed [C].

## Build list for Agentic Cloud Factory (mapped to MASTER_SPEC modules)
1. Multi-channel feedback ingestion into unified tickets (widget, email, Slack, GitHub issues) → M12, M2
2. Feedback classification (bug, feature, docs gap, question) plus a completeness check → M12
3. Clustering and dedupe of signals into recommendations with "sightings" → M12
4. Recommendation cards with size, affected users, cost cap, and an accept/decline reason log → M12, M8
5. Opt-in session-replay and error ingestion (masked, trigger-based) as product signals → M12, M13
6. Repository context builder plus persistent "repo learnings" memory → M3
7. Self-provisioning sandbox setup (manifest detection, missing-secret prompt, proof screenshot, warm snapshot) → M10
8. Ephemeral per-run sandboxes with hard timeouts, scoped repo tokens and secret-name-only exposure → M10, M14
9. Coding agent run contract: reproduce, minimal fix, verify, evidence, draft PR → M8
10. Interactive pairing session with queue/steer and continue-on-branch → M8
11. Crew orchestration (up to N sub-agents) with a combined review → M9
12. Reviewer agent with a risk rubric and sensitive-path rules; auto-revise loop with a cap → M8, M14
13. PR evidence panel (commands with exit codes, screenshots, CI) and pinned-commit merge → M8
14. Auto-dispatch policies with monthly budgets, one live run per project and an attempt cap → M9, M6 (cost)
15. Per-run cost ledger and outcome stats (merged, reverted, closed-as-eval) → M6, M8
16. Versioned skills (SKILL.md) shared across chat, Slack, MCP and agent sessions → M9
17. Natural-language procedures and a visual workflow engine with AI nodes and sandboxed code → M13, M9
18. Cross-surface idempotent approval cards (web, Slack, MCP) → M14, M9
19. MCP server with OAuth 2.1 + PKCE, read/write scopes, one-time approval tokens and rate limits → M2, M14
20. Workspace isolation, RBAC, encrypted OAuth credentials, durable idempotent execution → M1, M14
21. Machine-readable public surfaces (llms.txt, OpenAPI, agent-skills manifest) → M2
22. Differentiator to build beyond Starko: extend the same loop to infrastructure, IaC, migration and data changes → M5, M7, M11
