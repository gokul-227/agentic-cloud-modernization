# Agentic Cloud Factory

Product and cloud-modernization review platform. It reads a customer's requirements, code and configuration (never executing them), reviews the product across nine areas, extracts the current architecture and proposes target architectures on AWS, Azure and Google Cloud. Results flow into Jira/Linear tickets, GitHub pull-request comments, Slack and MCP-capable AI assistants. Scanning live cloud accounts is a secondary capability.

Status: Phase 2B (integrations, multi-cloud options, architecture extraction) complete. Product name and domain are pending, so the GitHub, Slack, Jira and Linear apps are not registered yet. See `docs/phase-reports/PHASE-2B.md`.

## Run locally
```bash
make dev-env       # create .env.dev with random local DB passwords
make dev-up        # Postgres (pgvector) + Redis in Docker, then migrations
make api           # API on http://127.0.0.1:8000  (docs: /api/docs)
make web           # web app on http://localhost:3000
make test          # API and web tests
make ci            # lint, type-check, tests, build (same as CI)
make dev-down      # stop local containers
```
Local sign-in uses development tokens (`ACF_AUTH_MODE=dev`); the demo uses a passcode (`demo`); production uses WorkOS (`workos`). Secrets come from Infisical, never from git.

## Deploy
Demo on the shared Oracle VM: `docs/deploy/vm-demo.md` (`scripts/deploy-vm.sh`).

## Docs
- Using the product: `docs/USER-GUIDE.md`
- Product and plan: `docs/PRD.md`, `docs/ROADMAP.md`, `docs/MASTER_SPEC.md`
- Architecture and security: `docs/ARCHITECTURE.md`, `docs/ARCHITECTURE_REVIEW.md`, `docs/DATABASE_DESIGN.md`, `docs/SECURITY.md`
- Decisions and changes: `docs/DECISIONS.md`, `docs/CHANGELOG.md`
- Phase reports: `docs/phase-reports/`
- Integrations setup: `docs/integrations/github-app.md`, `docs/integrations/slack.md`, `docs/integrations/tickets.md`
- Research: `docs/research/`, `docs/COMPETITOR_MATRIX.md`

## Layout
`apps/api` FastAPI control plane · `apps/web` Next.js static web app · `infra/compose` local and VM deployment · `scripts/` deploy scripts · `docs/` · `AGENTS.md` rules for AI coding sessions.
