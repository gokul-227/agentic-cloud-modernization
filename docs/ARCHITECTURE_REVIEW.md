# Principal Architect review — Agentic Cloud Factory

Status: 2026-12-05, written after Phase 0 per MASTER_SPEC §6 ("One additional instruction"). Inputs: MASTER_SPEC, PRD, ARCHITECTURE, SECURITY, DECISIONS (D-1..D-9 approved; D-6 open, `docs/research/free-ai-providers.md` does not exist yet), ROADMAP, research/evidence.
Scope is **not** reduced. Every finding below keeps the module and fixes the design under it.

Severity: **S1** must fix before Phase 1 code that it touches · **S2** fix before the phase that uses it · **S3** improvement.

Housekeeping found during the review: `DECISIONS.md` still labels D-1..D-5, D-7 and D-9 as *Proposed* although the owner approved them. Update the labels when that file is next edited (this review edits no other file).

---

## 0. Summary verdict

The plane split, the event-sourced runtime (D-5), Postgres RLS (D-3) and the "no untrusted code on the shared VM" rule (D-8) are sound. The weaknesses are in what sits *between* the planes. These pieces are missing or only implied:

1. A **credential broker / workload-identity issuer**. Without one, the cloud federation in ARCHITECTURE §9 cannot work from the Oracle VM, because there is no ambient cloud identity to federate from.
2. A **policy decision point** that binds approvals to the exact action that was approved.
3. A **transactional outbox**. Domain events, audit and webhooks otherwise drift from the database state.
4. A **runner gateway** for D-8 backends 1 and 2. This is the actual execution entry point, and no doc designs it.
5. **Entitlements, quota and budget reservation** placed before work starts, not metering after it.
6. A **hardened indexing worker**. Cloning and parsing hostile repositories on the shared VM is "not executing", but it still has an attack surface.
7. A **data retention and erasure service**. GDPR erasure conflicts with an append-only, hash-chained audit log unless the design plans for it.

The biggest risk to the interim deployment is cost and capacity, not code: Postgres + Redis + Next.js SSR + API + worker + indexer inside a ~4 GB cap, next to a product with real users.

---

## 1. Multi-tenant security and isolation

| # | Finding | Sev | Fix |
|---|---|---|---|
| 1.1 | RLS on each table does not stop a **cross-tenant foreign key**. A row in org A can reference `repository_id` of org B if only `id` is the FK. A join then leaks through whichever side has weaker policy, or an `ON DELETE CASCADE` crosses tenants. | S1 | Every tenant table has `UNIQUE (organization_id, id)`. Every tenant-to-tenant FK is **composite**: `FOREIGN KEY (organization_id, x_id) REFERENCES x (organization_id, id)`. Enforced by a migration lint in CI. See DATABASE_DESIGN §1. |
| 1.2 | Workers, schedulers and webhook handlers have no request, so `app.org_id` is easy to forget. The tempting fix is a `BYPASSRLS` worker role. | S1 | Three DB roles: `acf_app` (RLS, API and workers), `acf_system` (RLS **with** a narrow policy for cross-org queue claim on `job_queue` only), `acf_migrator` (DDL, not used at runtime). Every job row carries `organization_id`. The worker framework sets `SET LOCAL app.org_id` before invoking the handler and refuses jobs without it. No runtime role has `BYPASSRLS`. |
| 1.3 | `SET` vs `SET LOCAL` with a connection pooler. A session-level setting leaks to the next request on the same pooled connection. | S1 | Use only `SET LOCAL` / `set_config(..., true)` inside an explicit transaction. Add a pool checkout hook that asserts `current_setting('app.org_id', true)` is empty. Add a test that interleaves two orgs on a single pooled connection. |
| 1.4 | Unset GUC → `current_setting()` raises or returns `''`. A policy written as `organization_id::text = current_setting(...)` can match nothing (safe) or, with a careless cast/COALESCE, match everything. | S1 | One canonical policy function `acf.current_org()` returning `uuid`, which raises if the setting is unset. All policies use it. A policy text lint compares `pg_policies` to a template in CI. |
| 1.5 | `users` is global (one person, many orgs), so plain org RLS does not fit it. Leakage: listing users exposes emails across orgs. | S1 | `users` RLS: visible only if a membership row in the current org exists, or the row is the current user (`app.user_id`). The profile columns visible to other orgs are a view with only display fields. |
| 1.6 | **Vector search** with pgvector HNSW plus an `organization_id` filter is post-filtered. Small tenants get empty or low-recall results, and the cost scales with the global index. It is not a leak, but it pressures the design toward bypasses ("search globally, then filter in Python"). | S2 | Hash-partition `code_chunks` / `embeddings` by `organization_id` (16 partitions), use pgvector ≥0.8 `hnsw.iterative_scan = relaxed_order`, and always include `organization_id` and `repository_index_id` in the predicate. Large enterprise tenants get a dedicated partition. |
| 1.7 | Object storage "keys prefixed by org" is naming, not isolation. A presigned URL bug or path traversal crosses tenants. | S2 | Object keys are generated server-side only (`org/{org_id}/{kind}/{uuid}`). No user-supplied path segments. Presigned GETs are minted only after an RLS-checked row lookup of `execution_artifacts`, with TTL ≤ 5 min. Envelope encryption uses a per-org data key (KMS on AWS; on the interim host, a per-org key wrapped by a master key in Infisical). Crypto-shredding the org key is the erasure mechanism. |
| 1.8 | Redis pub/sub for live run streams. Any subscriber who guesses `run:{id}` receives events. | S2 | The SSE endpoint authorises the run through RLS first, then subscribes server-side. Channel names include the org (`org:{org}:run:{id}`). Clients never touch Redis. (Also see 12.3: Postgres `LISTEN/NOTIFY` can replace Redis on the interim host.) |
| 1.9 | **Cross-tenant learning.** Agent memory, "lessons" (AWS Transform pattern), skills and LLM prompt caches can carry one tenant's code into another tenant's prompts. | S1 | Memory, lessons and skills are org-scoped rows. Global (platform) skills are authored by us and are read-only. Any "learn from all customers" feature needs explicit per-org opt-in and a de-identification step, and is off by default. Provider prompt caching is keyed per org by putting org-specific content after the shared prefix only. |
| 1.10 | Workspace/project RBAC is in the app layer only, while RLS stops at the org. A bug in project permission checks leaks within an org (lower severity, but enterprises with internal walls care). | S3 | Keep RLS at org level (D-3). Add an optional second policy layer for tables with `project_id`: `project_id = ANY(acf.visible_projects())`, where `visible_projects` is computed once per transaction from memberships and set as a GUC array. Enable it per org via the setting `strict_project_isolation`. |
| 1.11 | Interim Postgres placement is unspecified. Sharing RAP's Postgres instance couples outages, upgrades and noisy queries. | S1 | Run a separate Postgres container for ACF (own volume, own `max_connections`, `shared_buffers=384MB`). Never share a cluster with RAP/MDP. |

## 2. Multi-cloud account integrations

| # | Finding | Sev | Fix |
|---|---|---|---|
| 2.1 | **Federation needs a source identity.** AWS cross-account `AssumeRole` needs base AWS credentials. Azure federated credentials and GCP WIF need an OIDC token from an issuer they trust. The Oracle VM has none of these. The design implies long-lived keys would appear somewhere. | S1 | Add a **Workload Identity Issuer** inside a new **Credential Broker** service. It publishes `/.well-known/openid-configuration` + JWKS on a public URL (Cloudflare Tunnel). It mints short-lived JWTs (`sub = org:{org}:conn:{conn}`, `aud` per provider) signed by a key held in Infisical (KMS on AWS). Customers trust *that issuer*: AWS `AssumeRoleWithWebIdentity` with an IAM OIDC provider, Azure federated identity credential, GCP workload identity pool. Zero stored cloud secrets. The `sub` binding to org+connection means a token for org A cannot assume org B's role. |
| 2.2 | Confused deputy on AWS if the external ID is user-chosen or reused. | S1 | The external ID is generated by us (random 32 bytes), one per connection, never editable, shown once in the CloudFormation/Terraform onboarding template. With 2.1 the `sub` claim condition replaces it, and the external ID is kept for the legacy role path. |
| 2.3 | Credentials are fetched "at call time" by the integration plane, so every worker can read every secret path in Infisical. | S1 | Only the **Credential Broker** has Infisical/Secrets Manager read rights. Workers request `credential_ref_id + purpose + scope`. The broker checks RLS ownership and policy, then returns a **derived short-lived token**: GitHub installation token scoped to one repo, an STS session with a session policy, or a GCP downscoped token. Every issuance is an audit event. |
| 2.4 | Read-only vs write role is called "separate, opt-in", but nothing models it. | S2 | `cloud_accounts` has 1..n `cloud_account_roles(access_level = read|plan|write)`. A write role can only be used by a workflow step carrying a valid `approvals` row of tier critical whose `action_hash` matches (see 4.3). |
| 2.5 | Connector sync for big estates (thousands of resources × accounts × regions) runs inside the general worker. | S2 | Resource inventory runs as a workflow with one step per (account, region, service), with per-provider rate-limit buckets in Postgres (token bucket rows) and cursors in `integration_sync_state`. Results are upserted into `cloud_resources` keyed by `(organization_id, cloud_account_id, provider_resource_id)` with `last_seen_at`. Resources not seen for N syncs are tombstoned. |
| 2.6 | Webhooks: verifying the signature before enqueue is good, but there is no dedupe or DLQ. | S2 | A `webhook_deliveries` table (unique `(source, delivery_id)`) with a dead-letter state and replay from the UI. Return 2xx only after the transactional insert. |
| 2.7 | GitHub App private key compromise has already happened to the owner's account (Nov 2026). | S2 | The App key lives only in the Credential Broker's secret path. Rotation runbook. Installation tokens are always repo-scoped (`repositories=[one]`) with minimal permissions per purpose (read for indexing, `contents:write` only for the PR service, see 4.4). |

## 3. Repository indexing and persistent codebase memory

| # | Finding | Sev | Fix |
|---|---|---|---|
| 3.1 | "Static analysis on the shared VM reads files, never runs them" — but `git clone` (hooks, filters, LFS, submodules over arbitrary URLs, `core.fsmonitor`, symlinks) and parsers fed hostile input (tree-sitter grammars, YAML bombs, zip bombs, multi-GB files) are attack surface on the host that serves RAP. | S1 | Make the **Indexer** a separate container: gVisor runtime if installed (runsc works without KVM), otherwise hardened runc. Read-only rootfs, no capabilities, seccomp, `pids/mem/cpu` caps, egress only to the SCM host. Fetch with `git -c core.hooksPath=/dev/null -c protocol.file.allow=never -c core.symlinks=false fetch --depth=1 --filter=blob:limit=1m`, no submodules or LFS by default. File-size, file-count and total-bytes limits. Parse with per-file timeouts. This fits D-8: it is analysis, isolated. |
| 3.2 | Index identity is ambiguous: per branch? per commit? | S1 | The index is **content-addressed**. `repository_indexes` is keyed by `(repository_id, commit_sha)`, and file and chunk rows are keyed by **blob SHA**, shared across commits and branches. Incremental re-index = diff of tree SHAs → only new blobs are parsed and embedded. A branch points to an index; old indexes are GC'd per retention. DeepWiki's "Last indexed: <sha>" UX falls out of this. |
| 3.3 | "Knowledge graph" storage is unspecified. A graph DB would be another heavy service. | S2 | Store it in Postgres: `code_symbols`, `code_edges(kind = calls|imports|reads_table|exposes_endpoint|deploys_to)`, `architecture_components` / `architecture_relationships` as the abstracted layer. Recursive CTEs cover the needed depth. Revisit (Apache AGE or Neo4j) only on measured need. |
| 3.4 | Embeddings with a $0 budget: a local embedding model on 4 shared ARM cores competes with RAP. A paid API breaks the budget. | S1 | Retrieval is **hybrid and deterministic-first**: symbol graph + Postgres full-text (`tsvector`) + trigram on identifiers handle most code Q&A. Embeddings are an optional layer: computed lazily for queried areas only, through the gateway's `embed` (a free-tier provider when D-6 resolves), capped per org per day, and never on the shared VM CPU. |
| 3.5 | "Persistent codebase memory" mixes two things: the **index**, which can be rebuilt from git, and **memory** (decisions, lessons, human corrections, accepted conventions), which is authoritative and cannot be rebuilt. | S1 | Separate tables and lifecycles. `repository_indexes` / `code_*` are a disposable cache (GC'd). `knowledge_items` (memory) are versioned, attributed, org-scoped, carry citations to `(commit_sha, path, line range)`, are re-validated when cited files change (marked `stale`), and are human-editable. Wiki pages are a materialised view over both. |
| 3.6 | Large monorepos: clone + parse + store could exceed the interim disk and RAM. | S2 | Per-plan limits on repo size and index size (entitlements, see §11). Store the chunk text in object storage (zstd), not Postgres, and keep only hashes and offsets in rows. |

## 4. Secure autonomous agent execution

| # | Finding | Sev | Fix |
|---|---|---|---|
| 4.1 | **Where the agent loop runs vs where tools run is undefined for D-8 backend 1** (customer GitHub Actions). If the loop runs in the runner, LLM keys must reach the customer's CI. If the loop runs centrally, every tool call needs a round trip to an ephemeral runner. | S1 | The loop **always runs centrally** (orchestration plane, D-5). The runner hosts the `sandbox-agent`, which executes **typed actions** (`run_cmd`, `read_file`, `apply_patch`, `run_tests`) received over a **Runner Gateway**. LLM keys never leave us. The runner authenticates with the **GitHub Actions OIDC token** (`aud = acf`, `repository`, `run_id` claims checked against the expected run). There is no static secret in the customer repo. Transport: outbound WebSocket/long-poll from the runner (works for customer-hosted runners behind NAT too). |
| 4.2 | GitHub Actions limits: 6 h per job, queueing delays, and runners that die mid-task. | S2 | A sandbox lease with heartbeats in `execution_sandboxes`. The workflow step times out and resumes on a fresh runner by replaying `agent_events` plus restoring the workspace from the last **checkpoint** (git commit on the agent branch + artifact tarball). That is the D-5 resume story, extended to the sandbox. |
| 4.3 | Approvals are by tier, but nothing binds **what** was approved. A prompt-injected agent can get "approve terraform apply" for plan A and then apply plan B. | S1 | `approvals.action_hash = sha256(canonical action spec + plan artifact digest + target)`. The executor recomputes the hash before a critical action and refuses on mismatch. Approvals expire. The approver cannot be the run initiator when the two-person rule is set. Agents cannot create, modify or answer approvals (enforced by the DB grant: `approvals` decisions are inserted only through the `approval` service role path, which requires a human session). |
| 4.4 | The sandbox holding a GitHub token with `contents:write` can push to any branch, including the default branch when branch protection is weak. | S1 | The **sandbox gets read-only tokens only**. It emits a patch/commit bundle as an artifact. A separate **PR service** in the control plane validates the bundle (no workflow-file changes unless explicitly allowed, no submodule or URL changes, size limits, secret scan), pushes to `acf/*` branches with its own token and opens a *draft* PR. This also blocks the classic "agent edits `.github/workflows` to exfiltrate secrets" attack. |
| 4.5 | The egress proxy cannot be enforced on customer CI runners (backend 1) or customer-hosted runners (backend 2). | S2 | State it in the trust model. On those backends egress is the customer's responsibility. We ship a recommended runner config (`step-security/harden-runner` style egress policy for Actions, a container with proxy for self-hosted). The run record stores `egress_enforcement = platform|customer|none`, and policy can forbid `none` for sensitive orgs. |
| 4.6 | Prompt-injection control relies on "tools gated by policy". There is no policy engine. | S1 | Add a **Policy Decision Point** module using Cedar (Apache-2.0, `cedarpy`) or OPA. Input: principal (agent run + initiating human), action (typed tool call), resource, context (risk score, data labels, `taint` = whether untrusted content entered context). Taint tracking: once untrusted content is in context, auto-approval is restricted to the read/build/test tier. Policies are versioned rows (`policies`) and evaluated in-process. |
| 4.7 | MCP servers "run inside sandbox network policy", but MCP servers configured by users could run in the trusted orchestration plane if not careful. | S2 | Third-party MCP servers run **only** in the execution plane, never in API/worker processes. Remote MCP over HTTP goes through the egress proxy with an allowlist. Tool descriptions from MCP servers are untrusted text (tool-poisoning) and are wrapped like repo content. |

## 5. Multi-agent orchestration

| # | Finding | Sev | Fix |
|---|---|---|---|
| 5.1 | Eighteen spec agents become 18 services or 18 free-chatting peers: cost explosion and unclear audit. | S2 | An agent = **configuration** (`agents` + versioned `agent_configurations`: prompt, tools, model policy, budget), all executed by one runtime. Topology: **supervisor with typed handoffs**. A parent run spawns child runs (`agent_runs.parent_run_id`) with an explicit input contract and returns a structured result. No open-ended agent-to-agent chat. |
| 5.2 | Budget is per run, but child runs multiply spend. | S1 | Budget is a **tree reservation**. The root run reserves from the org budget (§11.2). Children draw from the parent's remainder, and the runtime refuses to spawn when it is insufficient. Per-org max concurrent runs is enforced in the queue claim. |
| 5.3 | Model choice per agent is static. With D-6 pending, provider availability may be free-tier and flaky. | S2 | The gateway routes by `(task_type, required_capabilities: tools/json/long_ctx)` with health-scored fallback. Agent configs declare **capabilities, not model names**. Every call records the model actually used for reproducibility and eval. |
| 5.4 | Evaluation harness (Phase 6) lacks a contract with production. | S3 | Eval runs reuse the runtime against fixture repos with `organization_id = platform eval org`. Results go to `eval_results` tied to `agent_configuration_id`, and a config version cannot be promoted to default without passing its suite. |

## 6. Long-running workflows

| # | Finding | Sev | Fix |
|---|---|---|---|
| 6.1 | The Postgres engine (D-4) needs more than state + SKIP LOCKED: **timers** (wait 3 days for approval), **signals** (approval granted, webhook arrived), **leases/heartbeats**, **idempotent side effects** and **definition versioning** (in-flight runs when code changes). None is specified. | S1 | `workflow_runs` (definition name + **definition version** pinned at start), `workflow_steps` (attempt, lease_owner, lease_expires_at, idempotency_key, output), `workflow_timers(fire_at)`, `workflow_signals`. Workers wake via `LISTEN/NOTIFY` with a polling fallback. Each step's external side effect goes through the outbox with the step's idempotency key. Old definition versions remain in code until no run references them (a CI check queries counts). |
| 6.2 | The Step Functions adapter means two engines with different semantics (payload limits, retries, timers). Tests pass on one and fail on the other. | S2 | **Run the same Postgres engine on AWS (RDS)**. Defer the Step Functions adapter until a customer requirement exists, and keep the `WorkflowEngine` interface. ⚠ This partially conflicts with D-4 as approved ("Step Functions adapter in the AWS deployment"); it is a sequencing change, not a removal. |
| 6.3 | Job queue in Postgres on a small instance: vacuum bloat from high-churn rows. | S3 | Separate `job_queue` table with `fillfactor=70` and aggressive autovacuum. Completed jobs are moved to monthly-partitioned `job_history` and dropped after retention. |
| 6.4 | Domain events "between domains" have no delivery guarantee. | S1 | **Transactional outbox** (`outbox_events` written in the same transaction as the state change) + dispatcher → in-process subscribers now, SQS/EventBridge on AWS later. The audit event is written in the same transaction too (see 10.1). |

## 7. Cross-cloud infrastructure generation

| # | Finding | Sev | Fix |
|---|---|---|---|
| 7.1 | Generating Terraform directly per cloud from LLM output gives three inconsistent designs and hallucinated resource arguments. | S1 | Pipeline: workload profile → **cloud-neutral design IR** (components, SLOs, data classes, network zones; JSON Schema, versioned) → deterministic mapping through the service-mapping KB → **template modules we own** (per provider, pinned provider versions) parameterised from the IR. The LLM fills the IR and the rationale, not raw HCL. Free-form HCL only for gaps, labelled as such. |
| 7.2 | `terraform validate` proves syntax only. `plan` needs credentials and runs provider plugins plus any `external` data sources, which is code execution. | S1 | Validation ladder: `fmt` → `validate` → `tflint` → `checkov`/`trivy config` (policy) → `plan` **in the execution plane** with a broker-issued read/plan session. Generated code may not use `external`, `local-exec` or `http` data sources (lint rule). Module sources are restricted to our registry plus a pinned allowlist. |
| 7.3 | Terraform state location unspecified; storing customer state = holding secrets. | S1 | State **always lives in the customer's backend** (their S3/Blob/GCS). We store only plan JSON with sensitive values redacted (`terraform show -json` + mask) as an artifact. |
| 7.4 | Pricing: official APIs differ (AWS Price List bulk files, which are huge; Azure Retail Prices REST; GCP Cloud Billing Catalog needs an API key). | S2 | A **Pricing Catalog** service: scheduled import into `price_points(provider, sku, region, unit, price, effective_at, source_url, fetched_at)`. Estimates are computed from the IR. Each line cites `price_point_id`. Imports run off-peak with a CPU cap. AWS uses the per-service, per-region offer files, never the full index. |

## 8. Data engineering modernization

| # | Finding | Sev | Fix |
|---|---|---|---|
| 8.1 | No data-plane access model: analysing Spark/dbt/Airflow needs warehouse metadata, query history and sometimes samples, which is customer data. | S1 | Connector classes: **code** (repo: dbt manifest, DAGs, Spark jobs; already covered), **metadata** (information_schema, query history, job runs; read-only role), **data samples** (off by default, per-dataset opt-in, PII classifier, never sent to an LLM without a redaction pass). Each `integration` declares `data_classes_accessed`. |
| 8.2 | "Validated on synthetic/non-production data" has no generator or runtime. | S2 | Synthetic data generator from schema + column profiles (metadata only), run in the execution plane: DuckDB for SQL/dbt (`dbt-duckdb`) and local-mode Spark for PySpark on x86/ARM images. Output equivalence checks (row counts, checksums, schema diff) are stored as `test_executions`. |
| 8.3 | Lineage storage separate from the code graph would duplicate concepts. | S3 | Reuse `architecture_components` (kind = dataset/table/job/topic) and `architecture_relationships` (kind = reads/writes/produces). Ingest OpenLineage events through the webhook path. |

## 9. Feedback-to-PR workflows

| # | Finding | Sev | Fix |
|---|---|---|---|
| 9.1 | Support conversations contain personal data, and the plan says "PII redaction before prompts" but names no component. | S1 | A **Redaction service** (Presidio-style recognisers + org custom patterns), applied at ingest. Stored raw text is encrypted with the per-org key. The redacted form is what LLMs and embeddings see. Raw access is permissioned and audited. |
| 9.2 | Ingest bursts (a Zendesk backfill of 100k tickets) would starve agent work on the shared VM. | S2 | Per-org, per-source ingest quotas. Backfill runs as a low-priority workflow class. Classification and dedupe are batched, use deterministic clustering first (MinHash/trigram), and use the LLM only for cluster labelling. |
| 9.3 | Traceability chain feedback → recommendation → task → run → PR → deploy is described, not modelled. | S1 | FKs plus a generic `trace_links(from_type, from_id, to_type, to_id, relation)` for many-to-many edges (one PR closes several issues; one issue has many sightings). The PR merge webhook closes the loop and can trigger an approved customer reply draft (critical tier, never auto-sent). |
| 9.4 | Starko's "nothing gets built until someone accepts it" is a policy, not a code path. | S2 | `product_issues.status` state machine. An `engineering_task` with `source = feedback` requires `accepted_by` (human) at creation (DB CHECK + service rule). |

## 10. Auditability and governance

| # | Finding | Sev | Fix |
|---|---|---|---|
| 10.1 | A per-org hash chain needs strict ordering. Concurrent writers serialize on the chain head, which becomes a hot row under agent load. | S2 | The audit insert takes `pg_advisory_xact_lock(hashtext(org_id))` only at commit through a deferred trigger, and uses `seq bigint` per org. Alternative at scale: **batched anchoring** (each minute, a Merkle root over the new rows per org is written to `audit_anchors` and, on AWS, to S3 Object Lock). Use the anchoring design from the start; it avoids the hot row. |
| 10.2 | Append-only + hash chain vs GDPR erasure. | S1 | Audit rows store **identifiers, not PII** (actor_id, not email). Free-text and payloads that may contain PII go to `audit_payloads` encrypted with the per-org key, and the hash covers the ciphertext digest. Erasure = crypto-shred, and the chain stays verifiable. |
| 10.3 | `agent_events` vs `audit_events` overlap. | S2 | `agent_events` = full-fidelity runtime log (large, shorter retention). `audit_events` = security-relevant facts (who/what/approved/changed), long retention. Every agent action that changes external state emits **both**, linked by `agent_event_id`. |
| 10.4 | Governance policies (agent tool rules, approval tiers, data policies) are only described in docs. | S2 | Store them as `policies` rows (Cedar/OPA text, version, scope = org/workspace/project, most-restrictive-wins per FR-1.2) evaluated by the PDP (4.6). A change to a policy is itself a critical-approval action. |
| 10.5 | Missing: admin "break-glass" for platform operators to support customers. | S2 | No standing operator access to tenant data. Break-glass = time-boxed grant row + reason + customer-visible audit entry + `acf_support` role with RLS policy `org_id IN active_grants`. |

## 11. Usage metering and billing

| # | Finding | Sev | Fix |
|---|---|---|---|
| 11.1 | `usage_records` per LLM call + per sandbox minute + per index job is a high-volume insert stream in the main DB. | S2 | Monthly range partitions, `idempotency_key` unique per partition, an hourly rollup to `usage_rollups(org, meter, hour)`. Raw rows are dropped after 13 months. Invoices read rollups only. |
| 11.2 | Metering after the fact cannot enforce budgets. A runaway run overspends before the meter is read. | S1 | An **Entitlements and Quota** service: `entitlements` from the subscription plan + `budget_reservations`. A run reserves an estimated amount before start, decrements as it goes (gateway checks remaining before each LLM call), and commits or releases at the end. A hard stop when reservations are exhausted is the T12 kill switch, made concrete. |
| 11.3 | Billing provider unspecified; coupling to one would leak into domain code. | S3 | A `BillingProvider` interface. `subscriptions`/`invoices` are our records, synced from the provider. Nothing billable is enabled without owner approval (constraint carried from D-1 / no-new-cards). |
| 11.4 | Meters should distinguish what costs us from what costs the customer. Customer-CI execution minutes cost us nothing; our sandbox minutes and LLM tokens do. | S3 | `usage_records.cost_bearer = platform|customer` and `meter` (llm_tokens_in/out, sandbox_seconds, index_bytes, agent_minutes, storage_gb_days). Pricing to customers can be "agent minutes" (AWS Transform pattern) while internal cost tracking stays per token. |

## 12. Scalability and infrastructure cost (interim VM)

Facts: 4 aarch64 cores, ~10 GB RAM free, shared with RAP (real users) and MDP; $0; no KVM.

| # | Finding | Sev | Fix |
|---|---|---|---|
| 12.1 | The proposed cap (1.5 CPU, 4 GB incl. sandboxes) is fine. Sandboxes don't run here anyway (D-8), so release that budget to the indexer. | S1 | Compose budget (hard `mem_limit`, `cpus`): Postgres 1.0 GB/0.75 CPU, API 384 MB, worker (runtime + workflows) 512 MB, indexer 768 MB/0.5 CPU (runs one job at a time, `nice 19`), web 256 MB, Caddy/none (Cloudflare Tunnel). Total ≈ 3 GB. `oom_score_adj=800`, `cpu_shares=256` on all ACF containers. |
| 12.2 | Next.js SSR on the VM costs RAM and CPU for every page view. | S2 | Build the authenticated app as a **static export / client-rendered SPA** (Next.js `output: 'export'`) served from Cloudflare Pages free tier. Marketing pages are static too. The VM serves only the API. This keeps D-9's stack and removes the `web` container. |
| 12.3 | Redis is a sixth process for features Postgres can do at this scale. | S3 | Interim: `LISTEN/NOTIFY` for run streaming, Postgres token-bucket rows for rate limits, no cache. A `Cache`/`PubSub` interface with a Redis adapter turned on for AWS. |
| 12.4 | Single Postgres = single point of failure and the backup story is undefined. | S2 | Nightly `pg_dump` (+ WAL archiving via `wal-g` to Oracle Object Storage free 20 GB), encrypted. Monthly restore drill recorded in phase reports. |
| 12.5 | LLM cost is the real scaling cost and D-6 is open. | S1 | Deterministic-first everywhere (parsers, rules, graph). Cache LLM outputs keyed by `(prompt template version, input digest)` per org. The gateway refuses non-free providers unless the org's `cost_bearer` is the customer (BYO key). **BYO key per org** (stored as `credential_refs`) is the main way to give customers real capacity at $0 to us. |
| 12.6 | AWS target scaling: ECS Fargate for API/worker is fine, but sandboxes on Fargate cannot use gVisor. Fargate is Firecracker-based, so a task is already a microVM boundary. | S3 | Use the ECS task-per-run backend on Fargate (one task per run, own ENI/SG = egress control via an SG + proxy), plus customer runners. Add a separate EC2 bare-metal/Firecracker pool only if per-run start latency or cost demands it. |

---

## 13. Missing services (consolidated)

| Service | Why | Placement (modular monolith module unless noted) |
|---|---|---|
| Credential Broker + Workload Identity Issuer | 2.1, 2.3 | Separate process (only holder of secret-backend creds) |
| Policy Decision Point | 4.3, 4.6, 10.4 | Library + `policies` tables |
| Runner Gateway | 4.1, 4.2 | Separate process (internet-facing, authenticated by OIDC) |
| PR service | 4.4 | Module in worker; only holder of SCM write tokens |
| Outbox dispatcher | 6.4 | Worker loop |
| Workflow timers and signals | 6.1 | Part of workflow engine |
| Entitlements and quota | 11.2 | Module |
| Redaction (PII and secrets) | 9.1, T5, T15 | Library |
| Indexer (hardened) | 3.1 | Separate container |
| Pricing Catalog | 7.4 | Module + scheduled workflow |
| Notification service | spec §7 `notifications`, approvals waiting for days | Module (email via free tier, Slack, in-app) |
| Retention and erasure | 10.2, DATABASE_DESIGN lifecycle | Scheduled workflow |
| Webhook ingress + DLQ | 2.6 | Module |
| Eval service | 5.4 | Module, platform org |

## 14. Coupling and bottleneck notes

- **Tasks as the universal contract** (ARCHITECTURE §3) is good, but engines must not write each other's tables. Define `engineering_tasks` creation as one service API with a `source_type/source_id` and use `trace_links`. Other engines call it and never insert directly.
- **Model gateway inside the worker** is fine. Keep provider SDKs out of domain code (lint rule) so the gateway can be split out later.
- **One worker image doing workflows + agent loops + indexing**: an index job blocks agent latency. Use separate queues/classes (`interactive`, `agent`, `index`, `bulk`) with per-class concurrency. The indexer is its own container (3.1).
- **Audit hot row** (10.1) and **usage insert volume** (11.1) are the first DB bottlenecks. Both are addressed above.
- **SSE long-lived connections** on a small API process: cap per org, and use one shared listener that fans out in-process.

---

## 15. Improved architecture

```mermaid
flowchart TB
  subgraph Clients
    UI[Web SPA<br/>static, Cloudflare Pages]
    MCPc[External agents via MCP]
    WH[Webhooks: SCM, tickets, support, monitoring]
  end

  subgraph CP[Control plane - trusted]
    API[API FastAPI<br/>REST, SSE, MCP server]
    PDP[Policy Decision Point]
    APPR[Approvals]
    ENT[Entitlements and quota]
    AUD[Audit + anchoring]
    NOTIF[Notifications]
    WHI[Webhook ingress + DLQ]
  end

  subgraph ORC[Orchestration plane - trusted code, untrusted inputs]
    WF[Workflow engine<br/>runs, steps, timers, signals]
    RT[Agent runtime<br/>event-sourced, supervisor + child runs]
    GW[Model gateway<br/>routing, budgets, cache]
    RED[Redaction]
    PRS[PR service<br/>only SCM writer]
    OUT[Outbox dispatcher]
  end

  subgraph INTEL[Intelligence workers]
    IDX[Indexer<br/>hardened container]
    INV[Cloud inventory sync]
    PRC[Pricing catalog]
    FB[Feedback ingest + cluster]
  end

  subgraph SEC[Secrets boundary]
    CB[Credential broker<br/>+ OIDC workload issuer]
    SB[(Infisical / Secrets Manager + KMS)]
  end

  subgraph EXEC[Execution plane - untrusted]
    RG[Runner gateway<br/>OIDC-authenticated]
    R1[Customer CI runner<br/>GitHub Actions]
    R2[Customer-hosted runner]
    R3[Platform sandbox<br/>gVisor or ECS task]
    EP[Egress proxy]
  end

  subgraph DATA[Data plane]
    PG[(Postgres + RLS + pgvector)]
    OBJ[(Object storage<br/>per-org envelope keys)]
  end

  LLM[(LLM providers / BYO keys)]
  CUST[(Customer SCM + clouds + SaaS)]

  UI --> API
  MCPc --> API
  WH --> WHI --> OUT
  API --> PDP & APPR & ENT & AUD
  API --> WF
  WF --> RT
  RT --> PDP
  RT --> GW --> LLM
  GW --> ENT
  RT --> RED
  RT --> RG
  RG <--> R1 & R2 & R3
  R3 --> EP --> CUST
  RT --> PRS --> CB
  IDX --> CB
  INV --> CB
  CB --> SB
  CB -. short-lived tokens .-> CUST
  PRS --> CUST
  CP & ORC & INTEL --> PG
  ORC & INTEL & RG --> OBJ
  OUT --> NOTIF
  CP & ORC -->|same txn| OUT
```

## 16. Database relationship diagram (core, tenant boundary = `organization_id`)

Every entity except `users`, `permissions`, global `agents`/`agent_tools` templates and `price_points` carries `organization_id`, and every FK between tenant entities is composite `(organization_id, *_id)`. Full columns are in `DATABASE_DESIGN.md`.

```mermaid
erDiagram
  ORGANIZATIONS ||--o{ MEMBERSHIPS : "org_id"
  USERS ||--o{ MEMBERSHIPS : "user_id (global)"
  ROLES ||--o{ MEMBERSHIPS : "role_id"
  ROLES ||--o{ ROLE_PERMISSIONS : ""
  PERMISSIONS ||--o{ ROLE_PERMISSIONS : "global catalog"
  ORGANIZATIONS ||--o{ WORKSPACES : ""
  WORKSPACES ||--o{ PROJECTS : ""
  PROJECTS ||--o{ ENVIRONMENTS : ""
  ORGANIZATIONS ||--o{ INTEGRATIONS : ""
  INTEGRATIONS ||--o{ CREDENTIAL_REFS : ""
  INTEGRATIONS ||--o{ REPOSITORIES : ""
  PROJECTS ||--o{ REPOSITORIES : "linked"
  REPOSITORIES ||--o{ REPOSITORY_BRANCHES : ""
  REPOSITORIES ||--o{ REPOSITORY_INDEXES : "(repo, commit_sha)"
  REPOSITORY_BRANCHES }o--|| REPOSITORY_INDEXES : "current_index"
  REPOSITORY_INDEXES ||--o{ ARCHITECTURE_COMPONENTS : ""
  ARCHITECTURE_COMPONENTS ||--o{ ARCHITECTURE_RELATIONSHIPS : "src/dst"
  INTEGRATIONS ||--o{ CLOUD_ACCOUNTS : ""
  CLOUD_ACCOUNTS ||--o{ CLOUD_RESOURCES : ""
  ENVIRONMENTS ||--o{ CLOUD_ACCOUNTS : "maps"
  PROJECTS ||--o{ ASSESSMENT_REPORTS : ""
  ASSESSMENT_REPORTS ||--o{ MODERNIZATION_RECOMMENDATIONS : ""
  PROJECTS ||--o{ MIGRATION_PROJECTS : ""
  MIGRATION_PROJECTS ||--o{ MIGRATION_WAVES : ""
  MIGRATION_WAVES ||--o{ MIGRATION_TASKS : ""
  PROJECTS ||--o{ INFRASTRUCTURE_PLANS : ""
  CLOUD_ACCOUNTS ||--o{ COST_REPORTS : ""
  AGENTS ||--o{ AGENT_CONFIGURATIONS : "versions"
  AGENT_CONFIGURATIONS }o--o{ AGENT_TOOLS : "grants"
  PROJECTS ||--o{ ENGINEERING_TASKS : ""
  ENGINEERING_TASKS ||--o{ WORKFLOW_RUNS : ""
  WORKFLOW_RUNS ||--o{ WORKFLOW_STEPS : ""
  WORKFLOW_STEPS ||--o{ AGENT_RUNS : ""
  AGENT_CONFIGURATIONS ||--o{ AGENT_RUNS : "pinned version"
  AGENT_RUNS ||--o{ AGENT_RUNS : "parent_run_id"
  AGENT_RUNS ||--o{ AGENT_EVENTS : "append-only"
  AGENT_RUNS ||--o| CODING_SESSIONS : ""
  AGENT_RUNS ||--o{ EXECUTION_SANDBOXES : ""
  EXECUTION_SANDBOXES ||--o{ TEST_EXECUTIONS : ""
  EXECUTION_SANDBOXES ||--o{ EXECUTION_ARTIFACTS : ""
  AGENT_RUNS ||--o{ APPROVALS : "action_hash"
  ENGINEERING_TASKS ||--o{ PULL_REQUESTS : ""
  PULL_REQUESTS ||--o{ CODE_REVIEWS : ""
  SUPPORT_CONVERSATIONS ||--o{ CUSTOMER_FEEDBACK : ""
  CUSTOMER_FEEDBACK }o--o{ PRODUCT_ISSUES : "sightings"
  PRODUCT_ISSUES ||--o{ ENGINEERING_TASKS : "accepted"
  ORGANIZATIONS ||--o{ AUDIT_EVENTS : "seq per org"
  ORGANIZATIONS ||--o{ USAGE_RECORDS : "partitioned"
  ORGANIZATIONS ||--o{ SUBSCRIPTIONS : ""
  SUBSCRIPTIONS ||--o{ INVOICES : ""
  USERS ||--o{ NOTIFICATIONS : "per org"
```

## 17. Service dependency diagram

```mermaid
flowchart LR
  API --> Identity[Identity / WorkOS]
  API --> Tenancy[Tenancy + RBAC]
  API --> PDP
  API --> Approvals --> PDP
  API --> Workflow
  Workflow --> Runtime[Agent runtime]
  Workflow --> Indexer
  Workflow --> Inventory[Cloud inventory]
  Workflow --> Pricing
  Workflow --> FeedbackIngest
  Runtime --> Gateway[Model gateway]
  Gateway --> Entitlements
  Runtime --> PDP
  Runtime --> Approvals
  Runtime --> RunnerGW[Runner gateway]
  Runtime --> PRSvc[PR service]
  Runtime --> Knowledge[Knowledge + index read]
  FeedbackIngest --> Redaction
  Runtime --> Redaction
  PRSvc --> Broker[Credential broker]
  Indexer --> Broker
  Inventory --> Broker
  RunnerGW --> Broker
  Broker --> Secrets[(Secret backend)]
  Tenancy & Approvals & Runtime & PRSvc & Inventory --> Outbox
  Outbox --> Audit
  Outbox --> Notifications
  Outbox --> Metering --> Entitlements
  Entitlements --> Billing[Billing provider adapter]
  WebhookIngress --> Outbox
```

Rule: arrows only go one way. Nothing depends on `API`. Only `Broker` touches the secret backend. Only `PRSvc` holds SCM write.

## 18. Deployment architecture

```mermaid
flowchart TB
  subgraph Edge[Cloudflare free]
    CFP[Pages: static web SPA]
    CFT[Tunnel: api.domain, runner.domain, oidc.domain]
  end

  subgraph VM[Oracle VM aarch64 4c / shared with RAP + MDP]
    direction TB
    subgraph ACF[compose project acf - capped ~3 GB, cpu_shares 256]
      A1[api]
      A2[worker: workflows + runtime + gateway + PR svc]
      A3[indexer: hardened, gVisor if present]
      A4[credential-broker + OIDC issuer]
      A5[runner-gateway]
      A6[(postgres 16 + pgvector, own volume)]
    end
    RAP[RAP stack - priority]
    MDP[MDP stack]
  end

  subgraph ExecNow[Execution backends - no untrusted code on VM]
    GHA[Customer GitHub Actions runner]
    CHR[Customer-hosted runner]
    DEV[Owner Mac: Docker + gVisor for dev]
    DED[Future dedicated exec host]
  end

  subgraph Store[Storage free tiers]
    OOS[(Oracle Object Storage: artifacts, WAL backups)]
    INF[(Infisical)]
  end

  subgraph AWS[AWS target]
    ALB[ALB + WAF] --> ECSAPI[ECS Fargate: api]
    ECSW[ECS Fargate: worker, indexer, broker, runner-gw]
    RDS[(RDS Postgres Multi-AZ)]
    S3[(S3 + Object Lock audit anchors)]
    SM[(Secrets Manager + KMS)]
    SQS[SQS / EventBridge outbox sink]
    SBX[ECS task per run sandbox<br/>private subnet, SG + egress proxy]
  end

  CFP --> CFT --> A1
  CFT --> A5
  CFT --> A4
  GHA & CHR -->|outbound WSS, OIDC| A5
  A2 --> A6
  A1 --> A6
  A2 --> OOS
  A4 --> INF
  ECSAPI --> RDS
  ECSW --> RDS & S3 & SM & SQS
  ECSW --> SBX
```

## 19. Implementation dependency graph

Keeps all 14 phases from ROADMAP. New nodes are the services from §13, slotted where they are first needed.

```mermaid
flowchart LR
  P1a[P1 tenancy core:<br/>composite FKs, RLS fn, roles, pool guard] --> P1b[P1 identity WorkOS, RBAC, memberships]
  P1a --> P1c[P1 audit + anchors + outbox]
  P1a --> P1d[P1 workflow engine:<br/>steps, leases, timers, signals]
  P1c --> P1e[P1 PDP + policies + approvals w/ action_hash]
  P1d --> P2a
  P1b --> P2a[P2 credential broker + OIDC issuer]
  P2a --> P2b[P2 GitHub App + webhook ingress/DLQ]
  P2a --> P2c[P2 cloud connections AWS/Azure/GCP]
  P2b --> P3a[P3 hardened indexer, content-addressed index]
  P3a --> P3b[P3 graph, FTS, wiki, knowledge items]
  P2c --> P4[P4 inventory + assessment]
  P3b --> P4
  P4 --> P5a[P5 design IR + mapping KB]
  P5a --> P5b[P5 pricing catalog + estimates]
  P5a --> P5c[P5 TF template modules + lint ladder]
  P1e --> P6a[P6 runtime + entitlements/reservations + gateway]
  P1d --> P6a
  P6a --> P6b[P6 redaction + eval harness]
  P6a --> P7a[P7 runner gateway + sandbox-agent protocol]
  P7a --> P7b[P7 backends: GHA, customer runner, local gVisor]
  P7b --> P7c[P7 escape/egress test suite]
  P7c --> P8[P8 PR service + software factory]
  P3b --> P8
  P8 --> P9[P9 migration factory]
  P5c --> P9
  P8 --> P10[P10 data eng: metadata connectors, synthetic data]
  P8 --> P11[P11 product intel: ingest, cluster, trace_links]
  P6b --> P11
  P8 --> P12[P12 DevOps ops]
  P4 --> P12
  P9 & P10 & P11 & P12 --> P13[P13 enterprise: SSO/SCIM, billing adapter, DR drills, retention/erasure, break-glass]
```

## 20. Decisions this review asks the owner to confirm

| Ref | Proposal | Relation to approved decisions |
|---|---|---|
| R-A | Add the Credential Broker + self-hosted OIDC workload issuer (2.1) | Extends D-1/D-3; no conflict |
| R-B | Agent loop always central; runners execute typed actions via Runner Gateway authenticated by Actions OIDC (4.1) | Implements D-8; no conflict |
| R-C | Defer the Step Functions adapter; run the Postgres engine on AWS too (6.2) | **Partial conflict with D-4** (sequencing only) |
| R-D | Static web SPA on Cloudflare Pages; no SSR container (12.2) | Keeps D-9 stack; changes rendering mode. Minor tension with D-9 if SSR was intended |
| R-E | Redis optional on interim (12.3) | Spec lists Redis; no approved decision covers it |
| R-F | Separate Postgres instance from RAP (1.11) | No conflict |
| R-G | BYO LLM keys per org as first-class (12.5) | Feeds open D-6 |
