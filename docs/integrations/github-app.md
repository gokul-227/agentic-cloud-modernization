# GitHub App — owner registration (one time)

Status: connector implemented and tested against GitHub's documented API (simulated responses). **Not registered yet**: waiting for the product name and domain (D-11).

## What customers get
Install the app on selected repositories → private-repo snapshots for reviews; later automatic reviews on pull requests and `@bot` mentions. Permissions requested: contents read, metadata read, pull requests write, issues write, checks write. Events: pull_request, issue_comment, push, installation_repositories.

## Registering (when name + domain are decided)
1. Start the API locally (`ACF_ENVIRONMENT=development`, `ACF_PUBLIC_API_URL=https://api.<domain>`).
2. `GET /api/v1/integrations/github/manifest?name=<App name>` returns the manifest; submit it to `https://github.com/settings/apps/new` (the web app will provide a button).
3. GitHub redirects to `/api/v1/integrations/github/manifest-callback`; credentials are written to `var/data/github-app.credentials.json` (mode 0600, never logged).
4. Move `ACF_GITHUB_APP_ID`, `ACF_GITHUB_APP_SLUG`, `ACF_GITHUB_PRIVATE_KEY`, `ACF_GITHUB_WEBHOOK_SECRET` into Infisical, delete the file, restart the API. The hub then shows GitHub as Available.

## Security
- Installation tokens are minted per request (1 h validity) and never stored; only the installation id is.
- Webhooks are HMAC-SHA256 verified; unknown installations are ignored.
- An installation belongs to exactly one organization; the install callback uses a signed, 15-minute state bound to org + user and re-checks membership.
- Snapshots are limited to repositories the customer selected in the installation.
