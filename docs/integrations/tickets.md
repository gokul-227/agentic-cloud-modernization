# Jira and Linear — owner registration (one time)

Status: connectors implemented and tested against the providers' documented APIs (simulated responses only). **Unverified against live Atlassian / Linear tenants. Not registered yet.**

## What customers get
Connect a Jira Cloud site (OAuth 2.0 3LO) or a Linear workspace (OAuth 2) on the Integrations hub, then on a review report open a finding and choose *Create ticket* → tracker → Jira project / Linear team (→ Jira issue type, default `Task`, else `Bug`, else the project's first type; `GET /api/v1/integrations/{id}/targets/{project_key}/issue-types` lists them, sub-tasks excluded; `POST /api/v1/findings/{id}/ticket` takes optional `issue_type`, name or id, unknown → 422 `unknown_issue_type`). The ticket carries the title, severity (Jira label `severity-<level>`, Linear priority), area, description, recommendation, evidence list and a link back to the report. One ticket per finding per tracker; repeating the request returns the existing ticket.

## Registering
1. Generate the token encryption key once: `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` → `ACF_ENCRYPTION_KEY` in Infisical. Losing or rotating it requires every tracker to be reconnected.
2. Jira: create an OAuth 2.0 (3LO) app at developer.atlassian.com; scopes `read:jira-work write:jira-work offline_access`; callback `https://api.<domain>/api/v1/integrations/jira/callback`. Store `ACF_JIRA_CLIENT_ID`, `ACF_JIRA_CLIENT_SECRET` in Infisical.
3. Linear: create an OAuth application in Linear settings; scopes `read,write`; callback `https://api.<domain>/api/v1/integrations/linear/callback`. Store `ACF_LINEAR_CLIENT_ID`, `ACF_LINEAR_CLIENT_SECRET`.
4. Restart the API; the hub shows the connector as Available only when its client id, secret and the encryption key are all set.

## Security
- Access and refresh tokens are sealed with Fernet (`enc:v1:` in `integrations.credential_ref`); never logged or returned by the API.
- One connection per Jira site (owner decision 2026-12-06): if a consent grants several sites (`accessible-resources`), the callback creates or refreshes one Integration per site (`external_id` = cloudid). A site already connected to another organization is skipped; the others connect.
- Shared grant: those rows hold the same OAuth grant. Chosen approach: each row stores its own sealed copy of the token bundle and `config.grant_id` (random, new on every consent). Jira refresh tokens rotate, so per-site independent refresh would invalidate the other copies; instead a refresh locks every row of that `grant_id` (in id order, no deadlocks), refreshes once and writes the new sealed bundle to all of them, in its own committed transaction so the new token survives a failed request. Concurrent refreshes serialise on those locks and the second sees the fresh token. A reconnect issues a new `grant_id` to the sites it returns; a site no longer in the new consent keeps the old grant (refreshed among the rows still sharing it) until reconnected or removed.
- Install state is signed, 15-minute, bound to org + user + provider; membership is re-checked on callback. A site/workspace belongs to one organization.
- Creating tickets needs `pr:review` on the finding's project; every creation is audited (`finding.ticket_created`).
