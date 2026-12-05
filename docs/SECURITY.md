# Security design and initial threat model

Status: Phase 0, 2026-12-05. Method: STRIDE per trust boundary (see ARCHITECTURE.md §2). No compliance certification is claimed.

## 1. Assets
Customer source code; cloud account access; integration credentials (OAuth tokens, App keys); customer support conversations (personal data); LLM provider keys; audit log integrity; tenant boundaries; the shared interim host (also runs Remote AI Platform and Meet-Date-Party).

## 2. Trust boundaries
B1 browser ↔ API · B2 API ↔ database · B3 orchestration ↔ LLM providers · B4 orchestration ↔ sandbox · B5 sandbox ↔ internet · B6 integration plane ↔ customer SaaS/cloud · B7 webhooks inbound · B8 interim host ↔ co-tenant apps.

## 3. Threats and controls

| # | Threat (STRIDE) | Boundary | Control | Phase |
|---|---|---|---|---|
| T1 | Cross-tenant data read via missing filter (I) | B2 | Postgres RLS + app checks + automated cross-tenant test suite | 1 |
| T2 | Session/token theft (S) | B1 | Hosted auth (OIDC), httpOnly SameSite cookies, short access tokens, MFA, CSRF tokens | 1 |
| T3 | Privilege escalation via role edit (E) | B1/B2 | Permission checks server-side; role changes are critical-approval + audited | 1 |
| T4 | Audit tampering (T, R) | B2 | Append-only table (no UPDATE/DELETE grants), hash chain per org, export | 1 |
| T5 | Credential leakage into prompts/logs (I) | B3 | Credentials never loaded in orchestration; redaction filters; prompt builder rejects secret-shaped strings | 2, 6 |
| T6 | **Prompt injection** from repo files, issues, feedback (T, E) | B3/B4 | Untrusted content wrapped and labelled; tools gated by policy not by model judgement; high-risk actions need human approval; no tool can change permissions, approvals or billing | 6 |
| T7 | **Sandbox escape** by malicious repo code (E) | B4/B8 | gVisor runtime, no caps, seccomp, read-only rootfs, non-root, resource limits; untrusted execution disabled on shared host until D-8 | 7 |
| T8 | Data exfiltration from sandbox (I) | B5 | Default-deny egress via proxy allowlist enforced outside sandbox; blocked attempts logged | 7 |
| T9 | Over-privileged cloud credentials (E) | B6 | Read-only role by default; write role separate and opt-in; STS sessions ≤1 h; apply only after critical approval | 2, 9 |
| T10 | Forged webhooks (S) | B7 | HMAC signature verification, replay window, idempotent processing | 2 |
| T11 | Agent merges/deploys without consent (E) | B4/B6 | Agent tokens lack merge permission; branch-protection check; org policy default "never auto-merge" | 8 |
| T12 | Runaway cost / denial of wallet (D) | B3 | Per-run, per-org budgets; token caps; stuck detection; kill switch | 6 |
| T13 | Noisy neighbour hurts RAP on shared host (D) | B8 | Compose caps, low cpu_shares, high oom_score_adj, max 1 sandbox; alert on host load | 1 |
| T14 | Supply-chain compromise of our build (T) | CI | Pinned deps + lockfiles, dependency/container scanning, signed images later; note Nov 2026 GitHub compromise history: no long-lived secrets in CI | 1, 13 |
| T15 | Personal data from support tools sent to LLM (I) | B3 | Per-org data policy; PII redaction before prompts; opt-in per source | 11 |
| T16 | Malicious MCP/tool server (T) | B3/B5 | MCP servers run inside sandbox network policy; allowlisted per org | 6, 7 |

## 4. Secrets
Infisical (existing) is the secrets backend for the interim deployment; AWS Secrets Manager + KMS in the AWS target. The database stores only `credential_refs` (backend, path, version, scopes, expiry). Rotation jobs per connector type. Nothing secret in git, images, logs or prompts.

## 5. Approval tiers
| Tier | Examples | Who |
|---|---|---|
| Auto | read-only analysis, sandbox build/test, drafting a PR | policy |
| Standard | open PR, post comment, create ticket | task owner |
| Critical | merge, deploy, terraform apply, DB migration on real DB, cloud write role use, customer-facing message, role/permission change | Approver/Admin, never the agent, optional two-person rule |

## 6. Compliance posture
Controls are designed against SOC 2, ISO 27001 and GDPR requirements (audit, access review, retention, deletion, DPA-ready data map). HIPAA only with a BAA-capable deployment. **No certification is claimed until independently audited.**
