# Slack app (the bot in Slack)

Status: implemented, **unverified against real Slack** (all tests use a mocked Slack API).

## Platform owner setup (once)
1. Create a Slack app at api.slack.com/apps. OAuth redirect URL: `{ACF_PUBLIC_API_URL}/api/v1/integrations/slack/callback`.
2. Bot token scopes: `app_mentions:read`, `chat:write`, `commands`, `im:history`, `im:write`.
3. Event Subscriptions request URL: `{ACF_PUBLIC_API_URL}/webhooks/slack/events`; bot events `app_mention`, `message.im`, `app_uninstalled`, `tokens_revoked`. Enable the App Home messages tab so users can DM the bot.
4. Put in Infisical (never in git): `ACF_SLACK_CLIENT_ID`, `ACF_SLACK_CLIENT_SECRET`, `ACF_SLACK_SIGNING_SECRET`, `ACF_ENCRYPTION_KEY` (generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`). The catalogue shows Slack as *available* once all four are set.

## How it works
- Install: `GET /api/v1/integrations/slack/install` (needs `integration:manage`) returns the Slack authorize URL with a signed, 15-minute, audience-bound state. The callback exchanges the code at `oauth.v2.access` and stores one `integrations` row (`provider=slack`, `external_id=team id`). One Slack workspace belongs to one organization.
- Token storage (interim): the bot token is Fernet-encrypted with `ACF_ENCRYPTION_KEY` and stored as `enc:v1:…` in `credential_ref`; it is never logged or returned. **Production moves this to AWS Secrets Manager** (`credential_ref` then holds the secret ARN).
- Events: every request is verified (v0 HMAC, 5-minute window). Retries (`X-Slack-Retry-Num`) are acknowledged but not re-run. The team id is mapped to the organization through `acf.find_integration`, then everything runs under that organization's row-level security.
- Commands (mention or DM): `help`, `projects`, `review <project>`, `status <project>` (`<workspace>/<project>` when ambiguous). The bot acts as `system:slack` with the `developer` role's permissions at most: it can read and start reviews, nothing destructive. Slack users are not yet mapped to platform users.
- Notifications: `PUT /api/v1/projects/{id}/slack` `{integration_id, channel}` (channel id, e.g. `C0123456789`; invite the bot to the channel). When a review of that project completes, a summary is posted there.
