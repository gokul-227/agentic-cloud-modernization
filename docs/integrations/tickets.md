# Jira and Linear — owner registration (one time)

Status: connectors implemented and tested against the providers' documented APIs (simulated responses only). **Unverified against live Atlassian / Linear tenants. Not registered yet.**

## What customers get
Connect a Jira Cloud site (OAuth 2.0 3LO) or a Linear workspace (OAuth 2) on the Integrations hub, then on a review report open a finding and choose *Create ticket* → tracker → Jira project / Linear team. The ticket carries the title, severity (Jira label `severity-<level>`, Linear priority), area, description, recommendation, evidence list and a link back to the report. One ticket per finding per tracker; repeating the request returns the existing ticket.

## Registering
1. Generate the token encryption key once: `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` → `ACF_ENCRYPTION_KEY` in Infisical. Losing or rotating it requires every tracker to be reconnected.
2. Jira: create an OAuth 2.0 (3LO) app at developer.atlassian.com; scopes `read:jira-work write:jira-work offline_access`; callback `https://api.<domain>/api/v1/integrations/jira/callback`. Store `ACF_JIRA_CLIENT_ID`, `ACF_JIRA_CLIENT_SECRET` in Infisical.
3. Linear: create an OAuth application in Linear settings; scopes `read,write`; callback `https://api.<domain>/api/v1/integrations/linear/callback`. Store `ACF_LINEAR_CLIENT_ID`, `ACF_LINEAR_CLIENT_SECRET`.
4. Restart the API; the hub shows the connector as Available only when its client id, secret and the encryption key are all set.

## Security
- Access and refresh tokens are sealed with Fernet (`enc:v1:` in `integrations.credential_ref`); never logged or returned by the API.
- Jira refresh tokens rotate: each refresh is committed in its own transaction under a row lock, so the new token survives a failed request and concurrent refreshes do not race.
- Install state is signed, 15-minute, bound to org + user + provider; membership is re-checked on callback. A site/workspace belongs to one organization.
- Creating tickets needs `pr:review` on the finding's project; every creation is audited (`finding.ticket_created`).
