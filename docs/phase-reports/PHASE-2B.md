# Phase 2B report — Integrations, multi-cloud options and architecture extraction (2026-12-05/06)

Builds on Phase 2A (Product Review engine). Focus (owner decision D-19): analyse the customer's code and product; cloud-account scanning is secondary. Code is still read, never executed.

## What shipped

### Integrations
- **Integrations hub** with a connector catalogue that shows honest status (Available only when its configuration is complete).
- **GitHub App** (`docs/integrations/github-app.md`): install flow, private-repository snapshots, HMAC-verified webhooks, per-request installation tokens (never stored). **Pull-request review bot**: opt-in per project, reports only issues introduced in the files the PR changes (compared with the base branch), one comment per PR updated on new commits.
- **Slack bot** (`docs/integrations/slack.md`): OAuth install, signed events, commands `help`, `link`, `projects`, `review`, `status`, review-complete notifications to a channel. **Account linking** is required; commands run with the linked user's own permissions (D-14).
- **Jira (multi-site) and Linear** (`docs/integrations/tickets.md`): turn a finding into a ticket (one per finding per tracker). Jira: one connection per site with a shared refreshable grant, issue-type picker, `needs_reconnect` state and skipped-site warning (D-12, D-13).
- **MCP server** at `/mcp`: API-key auth, same RBAC and row-level security as REST. Tools: `list_projects`, `list_reviews`, `get_review`, `list_findings`, `start_review`, `update_finding_status`.
- **Cloud connectors**: read-only AWS connector (external-id role, cloud and cost scan, all enabled regions unless an allow-list is set, D-15); Azure and GCP connectors are implemented but unverified.
- Members can leave an organization; their Slack links are removed.

### Review engine
- **Multi-cloud options**: deterministic mapping from the detected stack to AWS, Azure and Google Cloud managed services (shown without AI), plus AI options per cloud with strengths, trade-offs and relative cost (no invented prices), headed "Our recommendation" (D-18).
- **Architecture extraction** (static): Docker Compose, Kubernetes, Dockerfiles, Procfile, Serverless/SAM, Helm charts (templates neutralised, not rendered), Terraform, CloudFormation/SAM, Bicep/ARM, Pulumi, and code-level signals (queues, schedules, outbound hosts, data access, gRPC, AI SDKs). Env var names are read, values never stored. Output: current architecture graph, target architecture per cloud, Mermaid diagrams, component-to-service table with evidence, default and AI migration strategy per component, AI migration phases. Non-functional gap findings (single replica, missing health checks, self-hosted data containers, committed `.env`, no backup config, SQLite in a server app, Helm limits/PDB).
- **Security flow rules** (`analyzers/security_flow.py`): intra-file source-to-sink tracking for JS/TS, Python, Java, Go, PHP and Ruby (SQL/NoSQL/command/code injection, SSRF, open redirect, path traversal, XSS, insecure deserialization) plus configuration rules (autoescape off, CSRF disabled, CORS wildcard with credentials, unverified JWT, weak password hashing, ECB/weak ciphers, TLS verification off, hard-coded secrets, redacted). Findings carry CWE and OWASP 2021 category.
- **Noise reduction**: vendored, minified, generated code and lockfiles excluded (counts shown in coverage); one dependency finding per package; topic de-duplication across analyzers and AI; Docker-root downgraded when Kubernetes enforces non-root; Compose data-service severity lowered when other deploy config exists (D-18); calibrated scoring with diminishing returns.
- **AI gateway reliability**: process-wide Groq pacing honouring rate-limit headers, JSON mode, lenient JSON repair with one re-ask, a second Cloudflare Workers AI model as fallback, hallucination guard on cloud claims. Failed or rate-limited AI calls are retried in the background (D-16) and resumed on API startup; the report shows the pending state.

### Platform
- **Demo auth**: `ACF_AUTH_MODE=demo`, passcode sign-in (D-17).
- **VM demo deployment** (`docs/deploy/vm-demo.md`): capped `acf-*` containers on the shared Oracle VM, Caddy serving the static web app and proxying the API, Cloudflare quick tunnel for the public URL, secrets from Infisical, `scripts/deploy-vm.sh`.

## Verified
- Automated API and web test suites cover the work above (integrations against simulated provider responses, tenant isolation, analyzers, retries).
- Security flow rules detect the six NodeGoat issues the Phase 2A rules missed (per commit 633baba).
- VM demo: compose file, Caddy image and deploy script committed (0109eb6); live reachability is not recorded in the repository and should be rechecked after each tunnel restart.

## Not verified
- GitHub App, Slack, Jira and Linear against real provider tenants: none are registered yet (all tests use mocked APIs).
- Azure and GCP connectors against real accounts.
- AWS connector against a broad real estate (multi-region behaviour tested with simulated responses).

## Known limitations
- Static analysis only: taint tracking is intra-file and heuristic; cross-file flows are not followed.
- Architecture graphs are truncated for very large repositories (most connected components kept, labelled as truncated).
- Free-tier AI limits can make reviews partial until background retries finish.
- Reviews still run in the API process (no separate worker yet).
- Integration tokens are Fernet-encrypted in the database for now; production moves them to a secrets manager.

## Open items
- **Product name and domain pending (D-11)** → GitHub App, Slack app, Jira and Linear OAuth app registrations are deferred until then.
- **Quick-tunnel URL changes on every `acf-cloudflared` restart**; rerun `scripts/deploy-vm.sh` to pick up the new URL. A named tunnel needs the domain.
