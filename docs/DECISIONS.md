# Architecture decision log

Format: context → options → decision → consequences. *Proposed* = recommended, awaiting owner review at the end of Phase 0. *Open* = owner input required.

## D-1 Identity provider — Proposed
Options: (a) WorkOS AuthKit, own project in the owner's existing WorkOS team (free up to 1M MAU; SSO/SCIM connections billed per connection when used); (b) self-built auth (passwords, MFA, SAML) — large security surface; (c) Keycloak self-hosted — heavy for the VM.
Recommendation: (a). Enterprise SSO is then a configuration, not a build. Local dev uses a dev-only signed-token provider behind the same interface.
Constraint: no billable feature is enabled on WorkOS without owner approval (card on file).

## D-2 Modular monolith first — Proposed
Options: microservices from day one; modular monolith with strict domain packages. Recommendation: modular monolith (one API image, one worker image, sandbox image) with domain boundaries enforced by import rules. Extract services when load or team size demands it.

## D-3 Tenancy model — Proposed
Shared schema + `organization_id` + Postgres RLS + app-layer checks. Rejected: schema-per-tenant (migration cost) and DB-per-tenant (cost). Dedicated DB remains an enterprise deployment option.

## D-4 Durable business workflows — Proposed
Options: AWS Step Functions (spec preference, AWS-only, not available on the interim host); Temporal (strong, but another heavy service on the VM); Postgres-backed state machines + SKIP LOCKED queue. Recommendation: Postgres-backed engine behind a `WorkflowEngine` interface; Step Functions adapter in the AWS deployment.

## D-5 Agent runtime — Proposed
Options: LangGraph as the runtime; adopt OpenHands SDK as a dependency (MIT); our own event-sourced runtime. Recommendation: own runtime using the event-sourcing pattern, so persistence, tenancy, approvals and audit are ours; LangGraph allowed inside individual agents. OpenHands SDK can be added later as one optional "agent backend", like Claude Code/Codex delegation.

## D-6 LLM providers — **Decided 2026-12-05**
Owner: use every provider Remote AI Platform uses plus every free AI service available. Research: docs/research/free-ai-providers.md.
Decision: the model gateway implements adapters for all of them (OpenAI-compatible base for Groq, Cloudflare Workers AI, OpenRouter, Z.ai, Cerebras, Mistral, OpenAI, Ollama/vLLM; native Gemini, Anthropic, Bedrock). Every request carries a **data classification** (`customer` or `public`). Only providers whose terms exclude training on inputs may receive `customer` data; Gemini free tier, OpenRouter models that collect data, and non-EU-reviewed processors (Z.ai) are restricted to `public` data or development. Default routing: planning/coding Groq gpt-oss-120b → Cloudflare Workers AI → local Ollama/vLLM; review on a different model family (Cloudflare); classification Groq gpt-oss-20b; embeddings local (nomic-embed-text/bge-m3) → Cloudflare. Provider limits enforced client-side; 429/402 trigger fallback. Paid providers stay disabled until the owner adds keys and budgets. Keys live in Infisical; the owner adds them.

## D-7 Sandbox technology — Proposed
Measured: Oracle VM is aarch64, no /dev/kvm, runc only. Firecracker/Kata impossible there. Recommendation: Docker + gVisor `runsc` (systrap) on Linux hosts, egress proxy outside sandbox; Firecracker or ECS-task sandboxes on AWS later.

## D-8 Where untrusted repository code executes — **Decided 2026-12-05**
Owner instruction: follow how the competitors do it. Evidence (docs/research/evidence): every competitor separates the reasoning control plane from execution, and none runs customer code on hosts shared with other products. Copilot: ephemeral GitHub Actions runner, managed cloud sandbox, or customer-registered host. Devin: dedicated VM per session; Outposts/dedicated Devbox move execution into the customer's network while the "brain" stays central. OpenHands: Docker/K8s/remote workspaces, self-hosted. AWS Transform: build/test on the customer's machine or account. Starko: dedicated ephemeral cloud sandbox per run.
Decision: pluggable `SandboxProvider` backends, in this order:
1. **Customer CI runner** (Copilot pattern): the run executes as a GitHub Actions workflow in the customer's own repository, on their runners and minutes, with our sandbox-agent streaming events back. Zero untrusted code on our hosts.
2. **Customer-hosted runner** (Devin Outposts / OpenHands self-hosted pattern): a small runner the customer installs in their network; it claims runs from our queue over outbound HTTPS.
3. **Local Docker + gVisor**: development on the owner's Mac and, later, a dedicated execution host (second Oracle account or AWS) that runs nothing else.
The shared Oracle VM never executes untrusted code; there the platform runs control, orchestration and analysis only (static analysis reads files, never runs them).

## D-9 Frontend stack — Proposed
Next.js 16 + React 19 + TypeScript + Tailwind 4 + shadcn/ui + TanStack Query + React Flow + Monaco, matching the spec and the owner's existing RAP stack.

## D-10 Architecture review adoptions — Decided 2026-12-05
From `ARCHITECTURE_REVIEW.md` §20. None conflicts with D-1…D-9.
- Adopted in Phase 1: composite tenant foreign keys + `UNIQUE (organization_id, id)` (1.1); transaction-local tenant settings only, tested (1.3); NULL-safe `acf.current_org()` used by every policy (1.4); `users` RLS limited to self and co-members (1.5); separate Postgres for ACF on the VM (1.11, R-F); static client-rendered web app, no SSR container (12.2, R-D); Redis optional, rate limiter fails open (12.3, R-E).
- Scheduled: Credential Broker + OIDC workload issuer (R-A, Phase 2); Runner Gateway with Actions OIDC (R-B, Phase 7); transactional outbox and policy decision point (Phase 6); BYO LLM keys per org (R-G, Phase 6); Step Functions adapter deferred, Postgres engine on AWS too (R-C).

## D-11 Product name, domain and bot identity — Pending owner
The owner has not chosen the final product name or bought a domain (2026-12-06). Impact: GitHub App and Slack app registration, public webhook URL, and deployment hostname wait for this. Mitigation: brand name, public URLs and app slug are configuration (`ACF_BRAND_NAME`, `ACF_PUBLIC_BASE_URL`, `ACF_PUBLIC_API_URL`, `ACF_GITHUB_APP_SLUG`), so renaming needs no code change. Connectors are built and tested against documented APIs meanwhile and marked unverified.
