# Changelog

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
