# Database design

Status: Phase 1 tables implemented (migrations `0001`, `0002`). Later-phase entities from MASTER_SPEC §7 are designed in `ARCHITECTURE_REVIEW.md` §16 and are added with the phase that uses them.

## Tenancy rules (apply to every table)
1. Tenant tables carry `organization_id` and `UNIQUE (organization_id, id)`.
2. References between tenant tables are composite FKs `(organization_id, x_id) → x(organization_id, id)`, so cross-tenant references are impossible even for the owner role.
3. RLS is `ENABLE` + `FORCE`; policies compare with `acf.current_org()` / `acf.current_user_id()` / `acf.current_principal()` (NULL when unset → no rows).
4. Runtime role `acf_app`: `NOBYPASSRLS`, no DDL. Migrations run as `acf_owner`.
5. Pre-tenant lookups use three narrow `SECURITY DEFINER` functions: `acf.resolve_user`, `acf.resolve_api_key`, `acf.find_invitation`.

## Phase 1 tables

| Table | Key columns | RLS policy | Lifecycle |
|---|---|---|---|
| organizations | id, name, slug (unique), settings, deleted_at | read: current org or a membership of current user; write: current org | soft delete; purge by retention job (Phase 13) |
| users | id, external_subject (unique), email (unique), display_name, is_platform_admin, mfa_enabled | read: self or co-member of current org; update: self | global; erasure workflow Phase 13 |
| memberships | (organization_id, user_id) unique, role_key | read: current org or own; write: current org | deleted on removal |
| roles | (organization_id, key) unique, permissions[] | tenant | custom roles only; built-ins in code |
| role_assignments | org, user, scope_type (workspace/project), scope_id, role_key | tenant | deleted with scope or by admin |
| invitations | email, role_key, token_hash (unique), expires_at, accepted_at, revoked_at | tenant | 7-day expiry; single use |
| api_keys | prefix (unique), secret_hash (sha256), role_key, expires_at, revoked_at | tenant | revocable; default 90-day expiry |
| workspaces | (org, slug) unique, archived_at | tenant | archive or delete (cascades) |
| projects | (workspace_id, slug) unique, composite FK to workspaces | tenant | archive or delete (cascades) |
| environments | (project_id, key) unique, tier, composite FK to projects | tenant | created with project (dev/staging/production) |
| audit_events | bigint id, actor, on_behalf_of, action, resource, details, prev_hash, hash | read + insert only, current org; no UPDATE/DELETE grant | append-only, hash-chained per org |
| idempotency_records | (org, principal, key) unique, request_hash, response | own principal | TTL cleanup job (Phase 6 outbox/cron) |
