# Roadmap and risk register

Phases follow MASTER_SPEC §11; none is skipped. Each phase ends with tests, docs updates and a completion report in `phase-reports/`. A phase starts only when the previous phase's acceptance criteria pass.

| Phase | Scope | Exit criteria (abridged) | Relative size |
|---|---|---|---|
| 0 | Discovery, research, architecture | This doc set reviewed; open decisions resolved | done pending review |
| 1 | Foundation: monorepo, API, web, Postgres+RLS, auth, orgs/workspaces/projects, RBAC, audit, config, logging, CI | Create org → invite → role-gated actions; cross-tenant tests pass; CI green | L |
| 2 | Integrations: connector framework, credentials, GitHub App, then GitLab/Bitbucket; AWS/Azure/GCP read-only connections | Connect real GitHub test org + repo; connection test, sync, webhook; cloud connections marked unverified until owner supplies test accounts | L |
| 3 | Repository intelligence: clone (sandboxed, no execution), detection, tree-sitter graph, endpoints/schema/IaC discovery, incremental index, wiki + Q&A | Index a real public repo; graph and wiki render with citations; re-index after commit touches only changed files | XL |
| 4 | Architecture intelligence: diagrams, cloud inventory, assessment scoring, debt, security findings, 7R advisor, reports | Assessment report for test repo + test AWS inventory with reproducible scores | L |
| 5 | Multi-cloud architecture: workload profile, 3 designs, service-mapping KB, pricing from official APIs, comparison, Terraform generation + validate | Three designs for the test app; `terraform validate` passes for each; every cost cites source | XL |
| 6 | Agent platform: model gateway, registry, event-sourced runtime, tools, approvals, memory, skills, budgets, evaluation harness | Agent run survives worker kill and resumes; eval suite produces metrics | XL |
| 7 | Secure execution: sandbox provider, gVisor, egress proxy, limits, cleanup, scoped creds; security tests | Escape/egress/resource-abuse test suite passes before untrusted execution is enabled | L |
| 8 | Software factory: task → plan → change → test → self-checks → review → draft PR; coding sessions; PR review | End-to-end acceptance workflow #1 (spec §13) on a test repo | XL |
| 9 | Migration factory: inventories, dependency graph, waves, strategy, IaC, preflight/dry-run, approvals | Acceptance workflow #2 (spec §13) against a test AWS account | XL |
| 10 | Data engineering: Spark/Airflow/dbt/Glue/Kafka/SQL analysis, lineage, optimization PRs | Pipeline fix PR on a sample data repo validated on synthetic data | L |
| 11 | Product intelligence: support/feedback ingestion, classify, dedupe, impact, task → PR traceability | Feedback item traced to merged PR in test setup | L |
| 12 | DevOps operations: monitoring connectors, CI failure, drift, incidents, RCA, corrective PRs | Seeded incident produces RCA + corrective PR | L |
| 13 | Enterprise readiness: SSO/SCIM, policies, billing, metering, compliance reports, DR, backup/restore, load/pen/DR tests, runbooks | Measured results recorded; nothing called enterprise-ready without evidence | XL |

## Dependencies
1 → everything. 2 → 3, 4, 9, 11, 12. 6 + 7 → 8 → 9, 10, 11, 12 (all change workflows). 3 → 4 → 5 → 9.

## Risk register

| # | Risk | Likelihood | Impact | Mitigation | Owner |
|---|---|---|---|---|---|
| R1 | Untrusted code on the shared VM compromises RAP (real users) | Medium | Critical | Execution disabled on shared host until D-8; gVisor; separate host preferred | Owner decision |
| R2 | LLM cost with $0 budget | High | High | Free-tier providers first, strict budgets, cached analysis, deterministic analysis before LLM | Owner decision D-6 |
| R3 | Scope size (14 modules) causes shallow implementations | High | High | Phase gates, acceptance tests per phase, no placeholder integrations | Claude |
| R4 | Integrations untestable without accounts (Azure, GCP, Jira, Zendesk, Datadog…) | High | Medium | Implement against official APIs + contract tests; mark "unverified" until owner provides free test accounts | Owner |
| R5 | Shared VM capacity (10 GB RAM free, 4 ARM cores) | Medium | Medium | Caps, 1 sandbox at a time, move execution elsewhere when needed | Claude |
| R6 | ARM64 host: some sandbox images/tools x86-only | Medium | Low | Multi-arch images; x86 work on AWS later | Claude |
| R7 | Pricing data accuracy for estimates | Medium | Medium | Only official price APIs, timestamped, labelled estimate | Claude |
| R8 | Competitor IP concerns | Low | High | Original implementation; evidence files record public sources only | Claude |
| R9 | GitHub account security history (Nov 2026 compromise) | Low | High | GitHub App with minimal scopes; no long-lived tokens in CI | Owner + Claude |
