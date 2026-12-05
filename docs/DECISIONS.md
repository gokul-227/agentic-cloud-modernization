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

## D-6 LLM providers and keys — **Open**
The gateway supports Anthropic, Bedrock, OpenAI, Gemini and OpenAI-compatible APIs. Question for the owner: which provider accounts may the platform use, given $0 spend and no new cards? Options: Gemini API free tier (no card); existing Anthropic/OpenAI keys already in Infisical (if any, and billed to whom); OpenRouter free models. Keys go into Infisical by the owner; Claude never asks for key values.

## D-7 Sandbox technology — Proposed
Measured: Oracle VM is aarch64, no /dev/kvm, runc only. Firecracker/Kata impossible there. Recommendation: Docker + gVisor `runsc` (systrap) on Linux hosts, egress proxy outside sandbox; Firecracker or ECS-task sandboxes on AWS later.

## D-8 Where untrusted repository code executes — **Open**
Running customer repos (build/test) on the VM that serves RAP's real users risks RAP if an isolation bug is exploited. Options: (a) keep untrusted execution off the shared VM; run sandboxes on a separate host (the owner's planned second Oracle account, or AWS later); (b) allow it on the shared VM under gVisor with strict caps and accept the residual risk; (c) only analysis without execution until a separate host exists. Recommendation: (a), with (c) as the interim behaviour; development and testing on the owner's Mac.

## D-9 Frontend stack — Proposed
Next.js 16 + React 19 + TypeScript + Tailwind 4 + shadcn/ui + TanStack Query + React Flow + Monaco, matching the spec and the owner's existing RAP stack.
