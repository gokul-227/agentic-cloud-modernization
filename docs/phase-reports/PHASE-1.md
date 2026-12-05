# Phase 1 completion report — Platform foundation (2026-12-05)

## Implemented
- **API** (`apps/api`, FastAPI, SQLAlchemy 2 async, Alembic): organizations, members, invitations, custom and scoped roles, API keys, workspaces, projects, environments, audit log with integrity verification, dev sign-in, `/me`, health.
- **Tenancy**: Postgres RLS on every tenant table through a non-owner role; composite tenant FKs; transaction-local tenant context; three narrow SECURITY DEFINER lookups.
- **RBAC**: 34 permissions; 11 built-in roles + platform Super Admin flag (= the spec's 12); custom roles; workspace/project role assignments; no-escalation rule (you can only grant permissions you hold); last-owner protection.
- **Auth**: dev HS256 tokens (refused outside development/test by config validation); WorkOS AuthKit JWT verification via JWKS (**unverified**: needs the owner's WorkOS client ID); API keys (sha256-hashed, prefix lookup, expiry, revocation, org-bound).
- **Audit**: append-only (no UPDATE/DELETE grant), hash-chained per org, tamper detection endpoint.
- **API conventions**: RFC 9457 problem+json, `X-Request-ID` correlation, cursor pagination, `Idempotency-Key` replay, Redis rate limiting (fails open), JSON logs with secret redaction, security headers.
- **Web** (`apps/web`, Next.js 16 static export, Tailwind 4, TanStack Query): landing, sign-in, onboarding, organization selection, invitation acceptance, dashboard (real data only), workspaces, projects, project detail with environments, members & roles, API keys, audit log with integrity check, settings; dark/light mode. All 30 in-app spec pages appear in navigation; unbuilt ones are disabled and labelled with their phase.
- **Ops**: multi-arch API Dockerfile (non-root, 374 MB); `compose.vm.yml` for the shared VM with hard caps, low CPU shares, high OOM score, own Postgres, no host ports; CI workflow (PR/manual triggers); `make ci`.

## APIs
`POST /api/v1/auth/dev-token` · `GET /api/v1/me` · `POST /api/v1/organizations` · `GET|PATCH|DELETE /api/v1/organizations/current` · `GET /api/v1/roles` · `POST /api/v1/roles` · `GET /api/v1/permissions` · `GET /api/v1/members` · `PATCH|DELETE /api/v1/members/{user_id}` · `POST|GET /api/v1/invitations` · `DELETE /api/v1/invitations/{id}` · `POST /api/v1/invitations/accept` · `POST|GET /api/v1/api-keys` · `DELETE /api/v1/api-keys/{id}` · `POST|GET /api/v1/workspaces` · `GET|PATCH|DELETE /api/v1/workspaces/{id}` · `POST /api/v1/workspaces/{id}/role-assignments` · `GET /api/v1/role-assignments` · `DELETE /api/v1/role-assignments/{id}` · `POST|GET /api/v1/projects` · `GET|PATCH|DELETE /api/v1/projects/{id}` · `POST /api/v1/projects/{id}/role-assignments` · `GET|POST /api/v1/projects/{id}/environments` · `DELETE /api/v1/environments/{id}` · `GET /api/v1/audit-events` · `GET /api/v1/audit-events/verify` · `GET /health/live|ready`. OpenAPI at `/api/v1/openapi.json`.

## Database migrations
`0001_phase1_tables`, `0002_phase1_rls_and_grants` (roles, policies, functions, grants). Applied to a fresh database in every test run.

## Tests
- API: **23 passed** against real Postgres 16 with RLS, including cross-tenant API attempts, RLS with no/other tenant context, write-check rejection, transaction-local context, composite-FK enforcement, append-only audit grants, audit tamper detection, privilege escalation, last-owner protection, scoped roles, API key lifecycle, idempotency, pagination, error contract.
- Web: **6 passed** (API client headers/errors, navigation honesty); lint, type-check and static build clean.
- Browser E2E (manual, Chrome): sign-in → onboarding → dashboard → create project → environments. Found and fixed a stale-cache redirect loop after onboarding. Screenshot: `phase1-project-detail.png`.
- Failed: none outstanding.

## Integrations
None in scope. WorkOS sign-in implemented but **unverified** until the owner creates the ACF WorkOS project and stores its client ID in Infisical.

## Known risks
- Invitation emails are not sent yet (link shown once to the inviter) — notification service, later phase.
- Rate limit counts per token/IP only; per-org quotas arrive with entitlements (Phase 6/13).
- CI is not triggered on push (shared Actions minutes); run `make ci` locally until the owner decides.
- Not deployed to the VM yet: needs Infisical secrets (`ACF_OWNER_DB_PASSWORD`, `ACF_APP_DB_PASSWORD`, `ACF_WORKOS_CLIENT_ID`), a Cloudflare Tunnel hostname and a Cloudflare Pages project.

## Next phase
Phase 2 (integrations): connector framework, Credential Broker + workload identity issuer (review R-A), GitHub App first, then GitLab/Bitbucket, AWS/Azure/GCP read-only connections. Complexity: large. Needs from the owner: a GitHub App registration (I provide the manifest) and test cloud accounts.
