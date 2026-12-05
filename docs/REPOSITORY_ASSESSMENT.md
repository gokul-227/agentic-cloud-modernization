# Phase 0 — Repository and environment assessment (2026-12-05)

## Repository
New, empty repository (private: gokul-227/agentic-cloud-modernization). The only content is the master specification (docs/MASTER_SPEC.md). No existing application code, infrastructure, database, integrations or tests, so nothing needs to be preserved.

## Development environment (owner's Mac)
| Tool | Version | Use |
|---|---|---|
| Python | 3.15.2 (+ uv 0.11) | FastAPI backend, agents |
| Node | 26.14 (+ pnpm 12) | Next.js frontend |
| Docker | 29.5 | local stack, execution sandboxes |
| Terraform | 1.12 | IaC (OpenTofu not installed) |
| PostgreSQL client | 18.7 | migrations, debugging |
| gh | 2.96 | GitHub integration testing |

Git pushes over HTTPS through gh (SSH keys were rotated in Nov 2026).

## Hosting target (interim, owner decision)
Oracle Cloud VM shared with Remote AI Platform (RAP, real users) and Meet-Date-Party.
Measured 2026-12-05 20:59 UTC: 4 OCPU, 22 GB RAM (~10 GB available), 115 GB disk free, load 0.6–1.0, 21 containers.
Constraint: RAP must never be slowed. Use a separate compose project with hard CPU/memory caps, low cpu_shares and a high oom_score_adj, as MDP does. Agent sandboxes must have strict per-task limits on this host. AWS (ECS Fargate) remains the target architecture in Terraform, validated but not applied, until hosting is decided.

## Reusable patterns from sibling repos (patterns only, no shared runtime)
- remote-ai-platform/apps/api: FastAPI 0.142, SQLAlchemy 2.1 async, asyncpg, Alembic, Pydantic 2, pydantic-settings, PyJWT. Proven production stack on the same VM.
- remote-ai-platform/apps/web: Next.js 16, React 19, Tailwind 4.
- WorkOS AuthKit (SSO/SAML-ready) is already used by RAP and is a candidate for M1 SSO.

## Constraints carried from the owner
- No new payment cards; $0 spend, free tiers only.
- Secrets in Infisical; never in git.
- Competitor research: observe and build original equivalents; no copying of proprietary code or assets.
