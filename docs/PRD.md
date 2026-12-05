# Product requirements — Agentic Cloud Factory

Status: Phase 0 draft, 2026-12-05. Source of truth for scope: `MASTER_SPEC.md`. Research basis: `COMPETITOR_MATRIX.md`, `research/`.

## 1. Problem
Companies modernizing software and cloud estates buy separate tools for assessment (CAST), migration (AWS Transform, Azure Migrate), coding agents (Copilot, Devin), FinOps (Vantage) and feedback triage (Starko). None share context, so findings become slides and tickets that humans re-explain to each tool. Multi-cloud decisions are made without comparable designs or traceable costs.

## 2. Product
One platform with three engines sharing one organization, project, repository, knowledge and audit context:
1. **Intelligence engine**: understands code, cloud, architecture, data, customers and production (M3, M4, M5, M6, M11, M12, M13 read side).
2. **Agentic engineering engine**: plans, changes, tests, reviews and opens PRs (M8, M9, M10).
3. **Cloud transformation engine**: designs, migrates, provisions and optimizes on AWS, Azure and GCP (M5, M6, M7).

Brand is configuration (`BRAND_NAME`, default "Agentic Cloud Factory"; alternative "Agentic Cloud Modernization", domain agentic-cloud-modernization.com).

## 3. Personas
| Persona | Spec role | Job to be done |
|---|---|---|
| CTO / Head of Eng | CTO, Org Owner | See estate health, cost and modernization progress; approve big changes |
| Cloud architect | Cloud Architect | Compare target architectures and costs, plan migrations |
| Software architect / dev | Software Architect, Developer | Assign bugs/features to agents, review PRs |
| Platform / DevOps | DevOps Engineer | Drift, incidents, CI failures, IaC changes |
| Data engineer | Data Engineer | Pipeline lineage, cost, Spark/SQL fixes |
| Security | Security Engineer | Policies, findings, audit, approvals |
| Consultant/partner | Org Admin in client org | Run engagements for SMB clients |

## 4. Functional requirements (by module)
Each requirement is testable; IDs are used in `FEATURE_MATRIX.md` (created in Phase 1).

**M1 Workspace & SaaS** — FR-1.1 orgs, workspaces, projects, environments; FR-1.2 12 spec roles + custom fine-grained permissions with enterprise→org→workspace→project inheritance (most restrictive wins); FR-1.3 OIDC/SAML SSO, MFA, API keys, service accounts; FR-1.4 append-only audit trail with actor (human or agent-on-behalf-of-human); FR-1.5 usage metering (agent-minutes, tokens, sandbox-minutes) and budgets; FR-1.6 subscriptions/billing; FR-1.7 notifications and activity feed; FR-1.8 partner engagements across orgs.

**M2 Integrations hub** — FR-2.1 connector plugin interface (auth, scopes, test, sync, webhooks, retry, rate limit, audit, revoke); FR-2.2 GitHub App first, then GitLab, Bitbucket, Azure DevOps; FR-2.3 AWS (cross-account role + external ID), Azure (workload identity), GCP (workload identity federation), read-only by default, write requires separate approved role; FR-2.4 ticketing/chat/support/monitoring connectors per spec list; FR-2.5 credentials stored only as references to a secrets backend, never in prompts; FR-2.6 public REST API and MCP server.

**M3 Repository intelligence** — FR-3.1 clone into sandbox, language/framework/dependency detection; FR-3.2 AST symbol and call/import graph (tree-sitter); FR-3.3 API endpoint, DB schema/ORM, config, CI/CD, Docker/K8s/Terraform/CloudFormation discovery; FR-3.4 persistent knowledge graph with incremental re-indexing by commit diff; FR-3.5 generated repo wiki with diagrams and source citations; FR-3.6 code Q&A with citations; FR-3.7 interactive architecture explorer.

**M4 Assessment** — FR-4.1 original scoring model (health, debt, cloud readiness, modernization readiness, OSS risk) with published rule catalog and editable weights; FR-4.2 business-context survey; FR-4.3 7R advisor with explanation and override; FR-4.4 reports, risk ranking, effort estimates; FR-4.5 finding → task conversion.

**M5 Multi-cloud architecture** — FR-5.1 workload profile extraction; FR-5.2 three target designs (AWS, Azure, GCP) plus "optimize in place"; FR-5.3 service-mapping knowledge base recording non-equivalence; FR-5.4 diagrams, ADRs, network, security, HA/DR designs; FR-5.5 side-by-side comparison; FR-5.6 Terraform generation, validated in sandbox.

**M6 FinOps** — FR-6.1 inventory and cost import from provider billing exports; FR-6.2 idle/overprovisioned detection; FR-6.3 forecasts, anomalies, budgets; FR-6.4 estimates from official price APIs only, each figure labelled estimate vs billed with source and date.

**M7 Migration factory** — FR-7.1 any-to-any among AWS/Azure/GCP/on-prem; FR-7.2 source/target inventory, dependency graph, waves; FR-7.3 per-project strategy, tasks, risk, rollback, validation, cost; FR-7.4 dry-run and preflight; FR-7.5 execution steps gated by critical approvals.

**M8 Software factory** — FR-8.1 task intake from UI, ticket, chat, feedback, finding; FR-8.2 run contract: plan → reproduce → change → test → self-checks (SAST, deps, secrets) → AI review → draft PR with evidence; FR-8.3 interactive coding sessions with steer, checkpoints, cancel/retry; FR-8.4 PR review agent with risk rubric and capped revise loop; FR-8.5 never merge/deploy unless org policy allows and a human approves.

**M9 Orchestration** — FR-9.1 agent registry (18 spec agents) with capabilities and tool permissions; FR-9.2 event-sourced runs (append-only typed events, replay, resume); FR-9.3 model gateway with routing by task type/cost/latency and fallback; FR-9.4 memory and versioned skills (SKILL.md-compatible); FR-9.5 budgets, token and cost tracking, stuck detection, context condensation; FR-9.6 evaluation harness and metrics.

**M10 Secure execution** — FR-10.1 one isolated sandbox per run, never shared, destroyed after; FR-10.2 CPU/memory/time/disk limits; FR-10.3 default-deny egress with allowlists enforced at the network boundary; FR-10.4 short-lived scoped credentials; FR-10.5 logs and artifacts captured; FR-10.6 no untrusted code in the control plane.

**M11 Data engineering** — FR-11.1 Spark/Airflow/dbt/Glue/Kafka/SQL discovery; FR-11.2 lineage and schema analysis; FR-11.3 SQL/Spark/partition/file-format recommendations; FR-11.4 pipeline-fix PRs validated on non-production data.

**M12 Product intelligence** — FR-12.1 ingest Intercom/Zendesk/Freshdesk/Jira/Linear/Slack/email/API; FR-12.2 classify, dedupe into recommendations with sightings and impact; FR-12.3 human accept → task → M8 → PR with traceability back to feedback; FR-12.4 no automatic customer replies without approval.

**M13 DevOps & operations** — FR-13.1 CI/CD failure analysis; FR-13.2 drift detection; FR-13.3 logs/metrics/traces analysis via monitoring connectors; FR-13.4 incident correlation, RCA, post-incident report; FR-13.5 SLO tracking; FR-13.6 corrective PRs.

**M14 Security & governance** — FR-14.1 tenant isolation (app layer + Postgres RLS); FR-14.2 secrets management and rotation; FR-14.3 encryption in transit/at rest; FR-14.4 policy-as-code for agent tools and approvals; FR-14.5 prompt-injection handling of untrusted content; FR-14.6 dependency/container/IaC scanning; FR-14.7 retention/deletion workflows; FR-14.8 compliance evidence reports (no certification claims).

## 5. Non-functional requirements
| Area | Requirement |
|---|---|
| Security | Zero credentials in prompts, logs or git; every agent action attributed and audited; sandbox egress default-deny |
| Tenancy | Every row carries `organization_id`; RLS enforced by DB role; cross-tenant test suite in CI |
| Reliability | Agent runs resumable after worker crash (event log); API p99 < 500 ms for CRUD; graceful degradation when an LLM provider fails |
| Scalability | Stateless API and workers; sandboxes scheduled on separate execution hosts |
| Cost | Hard per-run and per-org budgets; interim host must never degrade RAP |
| Observability | OpenTelemetry traces, structured JSON logs with correlation IDs, metrics |
| Portability | Runs on docker-compose (local, Oracle VM) and AWS (ECS Fargate via Terraform) from the same images |
| Accessibility | WCAG 2.2 AA for the web app |
| Honesty | No hardcoded statistics; empty/loading/error states; unverified integrations labelled |

## 6. Out of scope for v1
Mainframe COBOL transformation; IDE plugins; session-replay capture SDK; our own SCA fingerprint database (we use OSV/manifest-based SCA).

## 7. Success metrics
Task completion rate, test pass rate, PR acceptance rate, defect introduction rate, cost per task, mean run time, human intervention rate (spec §9), plus time from repo connect to first assessment.
