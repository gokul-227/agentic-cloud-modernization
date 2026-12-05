# Agentic Cloud Factory

Agentic engineering and cloud-modernization platform: understand, design, modernize and operate software and cloud estates on AWS, Azure and GCP, with every change delivered as a reviewed pull request.

Status: Phase 1 (platform foundation) complete. See `docs/ROADMAP.md` and `docs/phase-reports/`.

## Run locally
```bash
make dev-up        # Postgres (pgvector) + Redis in Docker, then migrations
make api           # API on http://127.0.0.1:8000  (docs: /api/docs)
make web           # Web app on http://localhost:3000
make ci            # lint, type-check, tests, build (same as CI)
```
Local sign-in uses development tokens (`ACF_AUTH_MODE=dev`); production requires WorkOS (`ACF_AUTH_MODE=workos`).

## Layout
`apps/api` FastAPI control plane · `apps/web` Next.js static web app · `infra/compose` local and VM deployment · `docs/` specification, research, architecture, decisions, phase reports · `AGENTS.md` rules for AI coding sessions.
