# AWS Transform — competitor evidence

Researched 2026-12-05 via one chrome-devtools tab (read-only, public pages only, no sign-in, no tokens/cookies). Docs pages were read as text through same-origin fetches from the public user guide.

## Sources (all visited 2026-12-05)
- https://aws.amazon.com/transform/ (marketing overview)
- https://aws.amazon.com/transform/pricing/ (pricing + pricing FAQ)
- https://aws.amazon.com/transform/faqs/ (returned 404 on this date)
- https://docs.aws.amazon.com/transform/latest/userguide/toc-contents.json (doc TOC, 179 pages)
- https://docs.aws.amazon.com/transform/latest/userguide/what-is-service.html (overview + terminology)
- .../transform-environment.html (web UI layout, chat-driven job plan)
- .../transform-user-connectors.html (connectors, user traceability)
- .../collaborator-permissions.html (roles, HITL vs critical HITL)
- .../transform-engagements.html (engagements, partner/customer)
- .../developer-tools.html (Kiro Power, agent plugin, IDE plugin, MCP server)
- .../custom.html, custom-get-started.html, custom-workflows.html, custom-command-reference.html, transform-aws-customs.html (custom transformations, `atx` CLI)
- .../continuous-modernization.html, ct-remediation-plans.html
- .../vmware-jobs.html, transform-app-vmware-expert-mode.html (migrations)
- .../transform-containers-step-containerize.html
- .../transform-app-mainframe.html, transform-app-mainframe-workflow.html, transform-app-mainframe-reimagine-supported.html
- .../windows-full-stack.html
- .../data-protection.html, regions.html, change-log.html

## Product summary and target customers
AWS Transform is AWS's agentic migration/modernization service (confirmed). Tagline: reduce technical debt and get AI-ready. Three pillars on the marketing site: modernize infrastructure (VMware/Hyper-V/bare-metal → EC2), modernize applications (Windows/.NET + SQL Server, mainframe, custom code), and modernize continuously (always-on tech-debt remediation via PRs). Targets enterprises with large legacy estates, central platform teams owning many repos, and AWS partners/SIs (engagements, Partner Central, MAP agent, agent builder toolkit). Named case studies: Thomson Reuters, Bridgestone, CSL, ADP, IDEMIA. Claims Leader in 2026 Gartner MQ for AI Augmented Code Modernization Tools.

## Capability inventory
| Capability | Description | Evidence URL | Status |
|---|---|---|---|
| Workspaces | Container for jobs/connectors/artifacts; permission boundary; pins AWS Region | what-is-service.html, vmware-jobs.html | confirmed |
| Jobs / plans / tasks / worklog | Long-running job (weeks-months) built from a user objective into a plan of tasks + collaborator requests; worklog of agent+human actions | what-is-service.html | confirmed |
| Chat-driven plan editing | NL edits to job plan ("add a testing phase…"), re-run prior tasks | transform-environment.html | confirmed |
| HITL / critical HITL | Collaboration pane for human inputs; critical actions (merge to main, graph decomposition, prod deploy) restricted to Approver/Admin; separate APIs | collaborator-permissions.html | confirmed |
| RBAC | Admin, Approver, Contributor, ReadOnly per workspace (doc says five roles, table shows four) | collaborator-permissions.html | confirmed |
| Connectors | Cross-account / third-party asset access; request + acceptor approval; IAM role with sts:SetContext | transform-user-connectors.html | confirmed |
| User traceability | IAM Identity Center background sessions propagate user identity into CloudTrail for agent actions | transform-user-connectors.html | confirmed |
| Engagements | Groups workspaces; cross-tenant partner/customer invites; scoped chat with memory; MAP agent | transform-engagements.html | confirmed |
| Artifact store | Output deliverables stored per job; downloadable | transform-environment.html | confirmed |
| Migration: discovery | Discovery tool appliance (VMware, Hyper-V, Linux), inventory import | TOC (discovery-tool-*) | confirmed (TOC titles) |
| Migration: assessment / TCO | Compute, DB, storage, analytics, business case | TOC (transform-app-assessments-*) | confirmed (TOC titles) |
| Migration: planning | App grouping, dependencies, waves, 7Rs report, diagrams, app-owner questionnaire | what-is-service.html, TOC | confirmed |
| Landing zone | Multi-account foundation; IaC-only option | what-is-service.html, TOC | confirmed |
| Network migration | Source network → VPC; LB migration; security posture; generated artifacts | TOC | confirmed (TOC titles) |
| Server rehost | Waves: setup, validate inventory, replication agents (MGN), replicate, test, cutover | TOC | confirmed |
| Preset job types + expert mode | 7 job templates; expert mode collects inputs upfront, pauses only on errors/approvals | vmware-jobs.html, expert-mode | confirmed |
| Containerization | Agent generates Dockerfile, builds/tests image, iterates, scans for hardcoded secrets; deploy to ECS/EKS | transform-containers-step-containerize.html | confirmed |
| Mainframe | z/OS COBOL/PL/I/JCL/CICS/BMS/Db2/VSAM, Fujitsu GS21; analysis, docs, business rules extraction, decomposition, COBOL→Java refactor, IaC; build agent (preview) with requirement coverage report | transform-app-mainframe*.html | confirmed |
| Windows full-stack | .NET Framework → cross-platform .NET; SQL Server → Aurora PostgreSQL (schema, synthetic data, app code) | windows-full-stack.html | confirmed |
| Custom transformations | NL/doc/sample-defined "transformation definitions" (now SKILL.md + references/), versioned, publishable, shareable cross-account | custom*.html | confirmed |
| AWS-managed transformations | Catalog e.g. AWS/java-version-upgrade, python-, nodejs-, lambda runtime, dotnet-lambda, oracle-java-to-corretto, AWS/dotnet-modernization | transform-aws-customs.html | confirmed |
| Continual learning | Lessons extracted per run; opt-out flag; share lessons to owner | custom-command-reference.html | confirmed |
| Campaigns | Multi-repo campaign management in web app | pricing page, custom-get-started.html | confirmed (mention only) |
| Continuous modernization | Scheduled analysis of connected repos (GitHub/GitLab/Bitbucket), findings by severity, cross-repo grouping, remediation plans, one PR per repo, specialized skill generation, safety bar checks, AWS Health readiness, chat with proposed actions | continuous-modernization.html, ct-remediation-plans.html, change-log.html | confirmed |
| Developer surfaces | Web app, `atx` CLI, VS Code/Open VSX plugin, Visual Studio VSIX, Kiro Power, agent plugin (Claude Code/Codex/Cursor), MCP server (19 tools) | developer-tools.html | confirmed |
| Agent builder toolkit | Partners/customers build agents that run inside AWS Transform | developer-tools.html | confirmed (mention only) |
| Localization | 13 UI languages for migrations workflow | transform-environment.html | confirmed |

## End-to-end user workflows
**Web (migration example)**: onboarding = enable service in an AWS account, sign in via IAM Identity Center → create workspace (chooses Region) → chat "create a job" → pick preset job type or customize steps → connect: create connectors to target accounts / S3, target admin accepts → analyze: discovery tool/inventory upload, assessment + business case, 7Rs and wave plan → act: landing zone, network, server waves (replicate, test, cutover) → review: Collaboration pane HITL prompts, Artifacts view, Worklog, Dashboard → approve: Approvals tab; critical actions need Approver/Admin.

**Mainframe**: upload source/data/config/SMF/glossary/test data to S3 → create workspace and job (Kickoff step mandatory, S3 connector) → assess & reimagine (domain identification, business rules extraction, modernization requirements) or refactor → optional build agent produces Java + coverage report into S3.

**Custom (CLI)**: install `atx` (Node 22+, git) → `atx custom def list` → `atx custom def exec -n <td> -p . -c "<build>"` interactively, or with `-x -t` in CI → agent plans, edits, builds/tests on the client, learns lessons → result in local repo; `/usage` shows agent minutes; `--limit` caps spend; pause/resume (24h max pause).

**Continuous modernization**: connect GitHub/GitLab (OAuth) or Bitbucket → choose recurring analyses → deploy remediation stack once in own account → Findings tab (Recommended/Groups/Skill generations/All) → add groups to remediation plan, approve each group's transformation or generated skill (auto-approve optional) → PRs per repo → human merges.

## Agent/automation model
- Planning: objective → plan of tasks; plan editable by chat (confirmed).
- Multi-agent: per-domain agents (VMware, mainframe, .NET, SQL Server, containerization, custom); pricing example shows coding agent + debugging agent in parallel (confirmed). Mainframe reimagine "runs several specialized agents" (confirmed).
- Execution location: custom transformations run builds/tests on the client machine, server side does reasoning (confirmed via billing rules). Continuous modernization remediation and skill generation run on customer-owned infrastructure in the customer account (confirmed).
- Tool permissions: CLI prompts per tool; `-t` trusts all; `alwaysPromptCommands` list still forces prompts (confirmed).
- HITL: standard vs critical tasks with role gating; expert mode does not bypass approvals (confirmed).
- Memory: continual learning "lessons" per transformation definition; engagement chat retains context scoped to engagement; conversation resume in CLI (confirmed).
- Validation: builds and tests used to validate transformation output; partial results returned on failure (confirmed).
- Underlying model provider: not stated; cross-Region inference mentioned (Bedrock assumed).

## Integrations and supported technologies
Sources: VMware, Hyper-V, bare metal, Linux; IBM z/OS, Fujitsu GS21; .NET Framework, SQL Server; Java, Python, Node.js, TypeScript, Spring Boot, React, Angular, Django, Pandas, CDK/Terraform/CloudFormation etc. Targets: EC2, ECS, EKS, Aurora PostgreSQL, Lambda, Graviton. Code hosts: GitHub, GitLab, Bitbucket; S3 for uploads. AWS services: MGN, Migration Hub, CloudFormation, KMS, CloudTrail, IAM Identity Center, Budgets, Cost Explorer, AWS Health, AWS Security Agent, PrivateLink (custom). IDEs/agents: VS Code, Visual Studio, Kiro, Claude Code, Codex, Cursor, any MCP client. Partner Central.

## Inferred architecture and tech stack (inferences labelled)
- Control plane: multi-tenant AWS service with tenant → workspace → job → task hierarchy; artifacts in service or customer S3 (confirmed: "Using your own S3 bucket").
- Inferred: job orchestration via durable workflow engine (long-running, pausable, resumable jobs).
- Inferred: chat UI + side panes as a SPA under AWS console-style auth; marketing site emits AWS telemetry ("TangerineBox") errors — unrelated to product UI.
- Client/server split for custom: thin Node.js CLI executes tools locally; server agents reason (confirmed by billing semantics).
- Two HITL APIs (standard vs critical) for IAM-level separation (confirmed).

## Public APIs/CLI/SDK surface
- `atx` CLI: `atx`, `--resume`, `--conversation-id`, `-x "<prompt>" -t` headless; `atx custom def exec|list|get|delete|publish` with flags `-n -p -c -x -t -d --tv -g --limit --share-learnings`; `atx ct source add --auth oauth`, `atx ct source connect`.
- MCP server `awslabs.aws-transform-mcp-server` (PyPI, 19 tools: workspace, job, HITL, artifact, connector, chat, resource browsing); auth via SSO or IAM profile.
- Agent plugins: `awslabs/agent-plugins` (plugins/aws-transform); Kiro powers repo.
- Service principal `transform.amazonaws.com`; AWS managed IAM policies exist (TOC).

## Pricing and packaging
- Free: assessment, Windows modernization, mainframe, VMware migration agents; AWS-managed .NET transformation up to 50,000 agent minutes/month.
- Paid: custom transformation agent and continuous modernization at $0.035 per agent minute (1-minute increments); only active server-side agent work billed, not client builds/idle; parallel agents add up.
- Examples: Node SDK upgrade ~3k LOC ≈ 20 min ($0.70); Java upgrade ~17k LOC ≈ 72 min ($2.52); Python ~4k LOC ≈ 37 min ($1.30).
- Security analyses billed by AWS Security Agent. Spend controls: AWS Budgets, `--limit`, pause/stop. Downstream AWS resources billed normally.

## Security, compliance and data handling claims
Shared responsibility model; data stored in Region of profile; cross-Region inference within geography; encryption (KMS mentioned); CloudTrail with per-user identity propagation; workspace RBAC; connector two-party approval; PrivateLink endpoints for custom; continuous modernization runs in customer account, changes only via PRs; content may be used for service improvement (opt-out page exists); FIPS endpoints referenced. Specific certifications (SOC/ISO) not verified on visited pages.

## UX patterns worth matching (own words)
- Three-pane layout: view switcher rail, central conversation, right-hand "needs your input" panel that appears only when the agent is blocked.
- Plan as a living checklist the user reshapes by talking to the agent.
- Preset job templates plus add/remove steps.
- "Expert mode": gather all answers up front, then run hands-off with optional review checkpoints.
- Findings grouped by shared root cause across repos, one plan → one PR per repo.
- Explicit cost meter (`/usage`) and hard spend limit per run.
- Chat proposes actions as buttons; nothing executes without a click.

## Limitations and gaps
- AWS-only targets; no Azure/GCP architecture or migration.
- Workspace pinned to Region; limited Region list, some capabilities only in specific Regions.
- Localization only for migrations.
- Containerization excludes Windows/Xcode/proprietary builds.
- `atx ct` not supported on native Windows.
- Agent minutes accrue even if result fails to build.
- Public FAQ page 404 on research date; role count inconsistency (five vs four) in docs.
- No customer-feedback/product-intelligence or incident-response features observed.

## Build list (mapped to MASTER_SPEC modules)
1. Tenant → workspace → job → task → worklog data model with per-workspace RBAC (Admin/Approver/Contributor/Reader) — M1, M14
2. Standard vs critical HITL tasks with separate approval endpoints and role gating — M9, M14
3. Connectors with two-party approval and scoped cross-account credentials — M2, M14
4. Per-user identity propagation into audit logs for every agent action — M14
5. Engagements grouping workspaces with cross-tenant partner invites and scoped chat memory — M1
6. Chat-to-plan job builder with editable plan, preset job templates and expert mode — M9
7. Artifact store per job (reports, IaC, diagrams) with download — M1, M7
8. Discovery collector (agentless/appliance + file import) and inventory model — M3, M7
9. Migration assessment with TCO/business case and 7Rs recommendations — M4, M6
10. Wave planning with dependency grouping and app-owner questionnaires — M7
11. Landing-zone and network IaC generation (deploy or IaC-only) — M5, M7
12. Rehost wave runner (replicate, test, cutover) via provider adapters — M7, M13
13. Containerization agent: Dockerfile gen, build/test loop, secret scan — M8, M10
14. Legacy code analysis: documentation + business rules extraction + domain decomposition — M3, M4
15. Language/framework transformation engine with reusable transformation definitions (skill format), versioning, sharing — M8
16. Managed transformation catalog (runtime/SDK/framework upgrades) — M8
17. Continual learning: per-definition lessons with opt-out — M9
18. Headless CLI + CI mode with tool-trust policy and spend limit — M8, M10
19. MCP server + IDE/agent plugins exposing workspaces/jobs/HITL/artifacts — M2
20. Continuous modernization: scheduled repo analysis, cross-repo grouped findings, remediation plans, one PR per repo, safety-bar checks — M3, M8, M13
21. Generated "specialized skill" for uncovered findings, human-reviewed before run — M8, M9
22. Cloud provider lifecycle-deadline readiness analysis (multi-cloud equivalent of AWS Health) — M5, M13
23. Usage metering per agent-minute with budgets and per-run caps — M6, M1
24. Execution split: server reasoning, customer-side build/test sandbox — M10
25. Database modernization (SQL Server → PostgreSQL schema + app code) — M11
