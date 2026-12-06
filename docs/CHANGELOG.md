# Changelog

## 2026-12-06 — Docs
- Phase 2B report (`docs/phase-reports/PHASE-2B.md`), user guide (`docs/USER-GUIDE.md`), decisions D-12 to D-20, README refresh.

## 2026-12-06 — Customer architecture: current state → target per cloud
- New static analyzer `analyzers/architecture.py` (no code execution): extracts the customer's current architecture graph from Compose, Kubernetes, Dockerfiles, Procfile, Serverless/SAM, workspace layout, dependency manifests and env var names (names only, never values): components, ports, data stores, caches, queues, SaaS APIs, auth approach, jobs/cron, declared vs inferred edges, evidence paths. Stored in `profile.current_architecture`.
- `cloud_map.target_architectures`: deterministic component → managed-service mapping for AWS, Azure and Google Cloud with default strategy, plus Mermaid diagrams (current + each cloud) generated in code. Stored in `profile.target_architectures`.
- Non-functional gap rules (evidence paths): single-replica workloads, self-hosted data containers, missing health checks, stateful app containers, committed `.env` files, no database backup config, SQLite in a server app. (No IaC / CI / observability remain in the inventory analyzer.)
- AI narrative (small third call over the compact graph only): migration phases with rehost/replatform/refactor/retain/retire per component, risks, rationale; references to components not in the graph are dropped; stored in `profile.architecture_narrative` with `origin: "ai"`.
- Web: "Architecture" section on the review report with Current / Target AWS / Azure / Google Cloud tabs, client-rendered Mermaid diagrams (`mermaid` loaded lazily), component → service table with evidence, and AI-labelled migration phases.

## 2026-12-06 — Owner decisions: integrations and review AI
- Jira: sites dropped from a reconnect consent are marked `needs_reconnect` (ticket creation → 409 `needs_reconnect`; Integrations page shows a Reconnect badge/button). Sites skipped because another organization owns them are reported via `?skipped=` and a warning banner (the other organization is never revealed).
- Members can leave an organization (`DELETE /api/v1/members/me`); their Slack links are deleted, audited with reason `member_left`.
- AWS scanner: connections created with explicit `regions` scan only those (allow-list, `region_mode: allowlist`); otherwise all enabled regions are discovered (`all_enabled`). Mode recorded in scan stats.
- Review AI: no inline 30 s wait on a rate-limited cloud-options call. The review completes as partial and a background retry (2, 5, 10 min) fills the options in; state in `coverage.ai.cloud_retry`. The report shows "Cloud options are being generated" and refetches every 30 s while pending.

## 2026-12-05 — Phase 2B
- Integrations hub (connector catalogue with honest status), integrations table with RLS, MCP server at /mcp (6 tools, API-key auth, same RBAC/RLS as REST).

## 2026-12-05 — Phase 2A
- Product Review engine: requirements/zip/public-Git sources, 9-area analyzers, OSV dependency check, AI architecture/feature review via model gateway, review report UI. See docs/phase-reports/PHASE-2A.md.

## 2026-12-05 — Phase 1
- Control-plane API, RLS tenancy, RBAC, audit, web app, CI and container image. See docs/phase-reports/PHASE-1.md.

## 2026-12-05 — Phase 0
- Repository created with master specification.
- Competitor research (AWS Transform, GitHub Copilot, Devin, OpenHands, CAST Highlight, Starko, adjacent tools).
- PRD, architecture, security/threat model, roadmap + risk register, decision log, competitor matrix.
