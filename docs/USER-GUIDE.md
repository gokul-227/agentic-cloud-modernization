# User guide

How to use the product end to end. The product reads your code and documents to review your product and plan its move to the cloud. It never runs your code.

## 1. Sign in
Open the web app and sign in. Production uses your company login (WorkOS, SSO where configured); the demo uses a shared passcode you receive from us.

## 2. Organization, workspace, project
- **Organization**: your company. Invite colleagues under *Members* and give them roles (owner, admin, member, read-only, or custom roles).
- **Workspace**: a group of projects, for example a team or business unit.
- **Project**: one product or service you want reviewed.
You can leave an organization from *Settings* (the last owner cannot leave).

## 3. Add sources to a project
Open the project and add one or more sources:
- **Requirements / idea text**: paste what the product should do. Useful even before any code exists.
- **Code archive**: upload a `.zip` (up to 50 MB).
- **Public Git repository**: paste the GitHub URL.
- **Private repository**: connect the GitHub App on *Integrations* and pick the repositories you allow.
- **Cloud account** (optional): connect a read-only AWS role (Azure and Google Cloud are in preview) to include what is already running.

## 4. Run a review
Click *Run review*. It usually takes a few minutes. If the AI service is busy, the review finishes with the automatic checks first and fills in the AI parts later by itself; the report says so while it waits.

## 5. Read the report
- **Summary and scores**: one score per area (requirements, architecture, cloud, features, bugs, security, code quality, performance, cost). An area that could not be analysed shows "—" rather than a guess. *Coverage* explains what was checked and which AI model was used.
- **Architecture**: your current architecture drawn from your configuration and code, and the target architecture on AWS, Azure and Google Cloud, with diagrams, a component-to-service table with evidence, the default and the AI-suggested migration strategy for each component, and migration phases.
- **Cloud options**: the three clouds compared, with "Our recommendation". If you said you prefer a different cloud, the report explains why we suggest another one.
- **Findings**: each issue with severity, evidence (file and line), explanation and a recommendation. Security findings include CWE and OWASP categories. Secrets are always hidden. AI-generated content is labelled.

## 6. Act on the results
- **Tickets**: connect Jira or Linear on *Integrations*, open a finding and choose *Create ticket*. For Jira, pick the site, project and issue type. Each finding creates at most one ticket per tracker. If a Jira site shows *Reconnect*, click it and grant that site again.
- **Finding status**: mark findings as accepted, dismissed or fixed to track progress.
- **Pull-request comments**: turn on PR review for a project. On each pull request the bot comments only on new issues in the changed files and updates its comment on new commits.
- **Slack**: add the Slack app, then run `link` in a direct message to the bot and confirm in the browser. After linking you can ask `projects`, `review <project>` and `status <project>`, and get a message in a channel when a review finishes. Commands run with your own permissions.
- **MCP (AI assistants)**: create an API key under *API keys* and point your MCP-capable assistant at `/mcp`. It can list projects, reviews and findings, start a review and update finding status, with the same permissions as the key.
