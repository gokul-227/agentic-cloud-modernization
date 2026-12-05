# Architecture — Agentic Cloud Factory

Status: Phase 0 proposal, 2026-12-05. Decisions marked **[D-n]** are in `DECISIONS.md`; those marked *open* need the owner before Phase 1.

## 1. System context

```mermaid
flowchart LR
  U[Users: CTO, architects, devs, DevOps, data, security] --> WEB[Web app]
  EXT[Ticket / chat / support / webhooks] --> API
  WEB --> API[Control-plane API]
  API --> ORCH[AI orchestration plane]
  ORCH --> LLM[(LLM providers via gateway)]
  ORCH --> EXEC[Isolated execution plane]
  API --> INT[Integration plane]
  INT --> SCM[(GitHub / GitLab / Bitbucket / ADO)]
  INT --> CLOUD[(AWS / Azure / GCP accounts)]
  INT --> TOOLS[(Jira, Slack, Zendesk, Datadog, ...)]
  EXEC --> SCM
  API --> DATA[(Data & knowledge plane)]
  ORCH --> DATA
  ALL[All planes] -.-> OBS[Observability plane]
```

## 2. The six planes and trust boundaries

| Plane | Runs | Trust | Holds credentials? |
|---|---|---|---|
| Control plane | FastAPI API, auth, tenancy, RBAC, tasks, approvals, billing, audit | Trusted | Secret *references* only |
| Integration plane | Connector workers (sync, webhooks) | Trusted | Fetches short-lived tokens from secrets backend at call time |
| AI orchestration plane | Agent runtime workers, model gateway, memory, evaluation | Trusted code, **untrusted inputs** (repo text, tickets, feedback are data, never instructions) | LLM keys via gateway only; never sees customer credentials |
| Execution plane | Per-run sandboxes (clone, build, test, terraform plan) | **Untrusted** | Only a per-run scoped token (e.g. GitHub installation token limited to one repo, ≤1 h) |
| Data & knowledge plane | Postgres (+pgvector), object storage, Redis | Trusted | Encrypted at rest |
| Observability | OTel collector, logs, metrics | Trusted | Redacted logs only |

Rule: nothing from the execution plane can call the control plane except through the sandbox agent-server's authenticated event channel, which accepts only typed events for that run.

## 3. Three engines on one shared core

```mermaid
flowchart TB
  subgraph CORE[Shared core]
    T[Tenancy & RBAC] --- AU[Audit] --- K[Knowledge graph] --- TASK[Tasks & approvals] --- MET[Metering]
  end
  IE[Intelligence engine<br/>M3 M4 M5-read M6 M11 M12 M13-read] --> CORE
  AE[Agentic engineering engine<br/>M8 M9 M10] --> CORE
  CE[Cloud transformation engine<br/>M5 M6 M7] --> CORE
  IE -- findings become tasks --> AE
  CE -- IaC changes run as tasks --> AE
```

Every engine produces **tasks**; every change to code, IaC or data goes through the same run contract and the same approval policy.

## 4. Codebase layout (modular monolith first) [D-2]

```
apps/
  api/            FastAPI app: routers per domain, OpenAPI
  worker/         background jobs + agent runtime workers (same image as api, different entrypoint)
  sandbox-agent/  small server baked into sandbox images; executes typed actions, streams events
  web/            Next.js 16, TypeScript, Tailwind 4, shadcn/ui, TanStack Query, React Flow, Monaco
packages/
  acf_core/       config, db session, tenancy context, RBAC, audit, errors, logging (Python)
  acf_domains/    one package per bounded context: identity, workspace, integrations, repo_intel,
                  assessment, architecture, finops, migration, factory, agents, execution,
                  data_eng, product_intel, operations, security, billing
  acf_connectors/ connector plugins (github, gitlab, aws, azure, gcp, jira, slack, ...)
  acf_agents/     agent definitions, tools, skills, model gateway, evaluation
  ui/             shared React components
infra/
  compose/        local + Oracle VM compose files
  terraform/      modules: network, compute, database, storage, queue, events, monitoring, security, iam, execution
                  envs: aws (ECS Fargate target), azure/gcp provider abstractions
docs/
```

Domains talk through service interfaces and domain events, never by reaching into each other's tables. This allows extraction into services later without rewrites.

## 5. Data and tenancy [D-3]
- Single PostgreSQL 16 cluster, shared schema, `organization_id` on every tenant row.
- **Row-level security**: the API connects as a role without `BYPASSRLS`; each request sets `app.org_id` in the transaction; policies filter every tenant table. Application-layer checks remain (defence in depth).
- pgvector for embeddings (code chunks, docs, feedback). OpenSearch only if measured need.
- Object storage (S3 API: Oracle Object Storage now, S3 on AWS) for artifacts, reports, repo snapshots; keys prefixed by org.
- Redis: cache, rate limits, pub/sub for live run streaming.
- Full entity list and ERD: `DATABASE_DESIGN.md` (Phase 1).

## 6. Durable workflows and agent runtime [D-4, D-5]
Two layers, as the spec separates them:
1. **Business workflows** (repo analysis, migration waves, task→PR pipeline, approvals): durable state machines persisted in Postgres (`workflow_runs`, `workflow_steps`), executed by workers from a Postgres-backed queue (SKIP LOCKED). Portable to Step Functions via an adapter in the AWS deployment.
2. **Agent reasoning** (inside one step): our own event-sourced runtime, modelled on patterns observed in the OpenHands SDK but written from scratch:
   - append-only `agent_events` (typed: message, action, observation, approval_request, condensation, error) are the single source of truth; state is rebuilt by replay, so a crashed worker resumes;
   - step loop with tool executor, stuck-loop detection, context condensation recorded as an event;
   - risk analyzer scores every action; a separate **approval policy** decides auto-run vs ask-human;
   - LangGraph may be used inside individual agents later where graph-shaped reasoning helps, but it does not own persistence.

## 7. Model gateway [D-6]
Provider interface (`complete`, `stream`, `embed`, `tool_call`) with adapters: Anthropic, Amazon Bedrock, OpenAI, Google Gemini, OpenAI-compatible. Routing table by task type, cost ceiling, latency and availability; fallback chain; per-call token and cost records into `usage_records`. Structured outputs validated with Pydantic; invalid output = retry with error, then escalate.

## 8. Execution plane [D-7]
- Interface `SandboxProvider` with implementations: `DockerSandbox` (runtime `runsc`/gVisor when installed, else `runc` with hardening for local dev only), later `FirecrackerSandbox` / `EcsTaskSandbox` / customer-hosted runner.
- Each run: fresh container from a pinned image, non-root, read-only root FS + tmpfs workspace, seccomp, no capabilities, cgroup CPU/mem/pids limits, wall-clock timeout, disk quota, destroyed afterwards.
- Network: sandbox attached to a dedicated network whose only route is an **egress proxy** enforcing per-org allowlists (package registries, SCM host). Blocked requests are logged and shown in the run timeline. This covers MCP and setup processes too, because enforcement is outside the sandbox.
- Credentials: per-run GitHub installation token scoped to one repo; cloud work uses `terraform plan` with read-only short-lived role sessions; apply requires a critical approval and a separate role.
- **Interim host fact (measured):** Oracle VM is aarch64 without `/dev/kvm`, so microVMs are unavailable there; gVisor (systrap platform) is the strongest isolation available.

## 9. Integration plane
Connector plugin contract: `describe()`, `authorize()`, `test()`, `sync(cursor)`, `handle_webhook()`, `revoke()`, with declared scopes. Shared retry (exponential backoff + jitter), rate-limit buckets per provider, error tracking and audit events. Webhooks verified by signature before enqueue.
Cloud access patterns: AWS cross-account IAM role with external ID; Azure app registration with federated credential; GCP workload identity federation. Read-only role first; write role is a separate, opt-in connection.

## 10. API
Versioned REST under `/api/v1/...` (spec §8 list), OpenAPI generated. Cursor pagination, filtering, sorting, `Idempotency-Key` on POST, RFC 9457 problem+json errors, `X-Request-ID` correlation, rate limits per key/org. Live run streams over SSE (`/api/v1/agent-runs/{id}/events`). Long work returns `202` + job resource. MCP server exposes the same capabilities to external agents.

## 11. Deployment
| Stage | Where | How |
|---|---|---|
| Local dev | Mac | `docker compose up`: postgres, redis, minio, api, worker, web, egress-proxy |
| Interim prod | Oracle VM (shared with RAP, MDP) | Separate compose project `acf`, hard caps (proposal: 1.5 CPU, 4 GB total incl. sandboxes, max 1 concurrent sandbox), `cpu_shares` low, `oom_score_adj` high, Cloudflare Tunnel; **untrusted-repo execution stays disabled on this host until D-8 is decided** |
| Target | AWS | Terraform: VPC, private subnets, ALB+WAF, ECS Fargate (api, worker, web), RDS PostgreSQL, S3, SQS, EventBridge, Step Functions adapter, Secrets Manager, KMS, CloudWatch; sandboxes on isolated ECS tasks or Firecracker hosts |

## 12. Observability
OpenTelemetry SDK in api/worker/web → collector → (interim) Grafana-compatible free tier or local Prometheus/Loki; JSON logs with `request_id`, `org_id`, `run_id`; secret redaction filter on all log sinks.
