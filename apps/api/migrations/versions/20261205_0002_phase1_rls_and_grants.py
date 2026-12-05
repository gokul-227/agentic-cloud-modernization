"""phase1 rls and grants

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-05 22:27:31.570356

"""

from typing import Sequence, Union

import os

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TENANT_TABLES = ["api_keys", "roles", "role_assignments", "invitations", "workspaces", "projects", "environments"]
CRUD_TABLES = [*TENANT_TABLES, "organizations", "memberships", "users", "idempotency_records"]


def _run(sql: str) -> None:
    """Execute a script one statement at a time (asyncpg rejects multi-statement strings).

    Splits on semicolons that are outside dollar-quoted ($$) bodies.
    """
    buf: list[str] = []
    inside = False
    i = 0
    while i < len(sql):
        if sql.startswith("$$", i):
            inside = not inside
            buf.append("$$")
            i += 2
            continue
        ch = sql[i]
        if ch == ";" and not inside:
            stmt = "".join(buf).strip()
            if stmt:
                op.execute(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        op.execute(tail)


def _app_password() -> str:
    pwd = os.environ.get("ACF_APP_DB_PASSWORD")
    env = os.environ.get("ACF_ENVIRONMENT", "development")
    if not pwd:
        if env in ("staging", "production"):
            raise RuntimeError("ACF_APP_DB_PASSWORD must be set outside development")
        pwd = "acf_app_dev"
    return pwd.replace("'", "''")


def upgrade() -> None:
    _run(f"""
    DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'acf_app') THEN
        CREATE ROLE acf_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD '{_app_password()}';
      END IF;
    END $$;
    """)
    _run("CREATE SCHEMA IF NOT EXISTS acf")
    # Tenant context helpers. NULL (unset) never equals anything, so unset context matches no rows.
    _run("""
    CREATE OR REPLACE FUNCTION acf.current_org() RETURNS uuid LANGUAGE sql STABLE AS
      $$ SELECT NULLIF(current_setting('app.org_id', true), '')::uuid $$;
    CREATE OR REPLACE FUNCTION acf.current_user_id() RETURNS uuid LANGUAGE sql STABLE AS
      $$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$;
    CREATE OR REPLACE FUNCTION acf.current_principal() RETURNS text LANGUAGE sql STABLE AS
      $$ SELECT NULLIF(current_setting('app.principal', true), '') $$;
    """)

    for t in CRUD_TABLES + ["audit_events"]:
        _run(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        _run(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")

    for t in TENANT_TABLES:
        _run(f"""CREATE POLICY tenant_isolation ON {t} FOR ALL
            USING (organization_id = acf.current_org()) WITH CHECK (organization_id = acf.current_org())""")

    _run("""
    CREATE POLICY org_member_read ON organizations FOR SELECT USING (
      id = acf.current_org()
      OR id IN (SELECT organization_id FROM memberships WHERE user_id = acf.current_user_id()));
    CREATE POLICY org_current_write ON organizations FOR ALL
      USING (id = acf.current_org()) WITH CHECK (id = acf.current_org());

    CREATE POLICY membership_own_read ON memberships FOR SELECT
      USING (organization_id = acf.current_org() OR user_id = acf.current_user_id());
    CREATE POLICY membership_org_write ON memberships FOR ALL
      USING (organization_id = acf.current_org()) WITH CHECK (organization_id = acf.current_org());

    CREATE POLICY user_visible ON users FOR SELECT USING (
      id = acf.current_user_id()
      OR EXISTS (SELECT 1 FROM memberships m WHERE m.user_id = users.id AND m.organization_id = acf.current_org()));
    CREATE POLICY user_self_update ON users FOR UPDATE
      USING (id = acf.current_user_id()) WITH CHECK (id = acf.current_user_id());

    CREATE POLICY audit_read ON audit_events FOR SELECT USING (organization_id = acf.current_org());
    CREATE POLICY audit_append ON audit_events FOR INSERT WITH CHECK (organization_id = acf.current_org());

    CREATE POLICY idempotency_own ON idempotency_records FOR ALL
      USING (principal = acf.current_principal()) WITH CHECK (principal = acf.current_principal());
    """)

    # Narrow, audited entry points that must work before a tenant context exists.
    _run("""
    CREATE OR REPLACE FUNCTION acf.resolve_user(p_subject text, p_email text, p_name text)
    RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    DECLARE v_id uuid;
    BEGIN
      SELECT id INTO v_id FROM users WHERE external_subject = p_subject;
      IF v_id IS NULL THEN
        INSERT INTO users (id, external_subject, email, display_name, is_platform_admin, mfa_enabled)
        VALUES (gen_random_uuid(), p_subject, lower(p_email), p_name, false, false)
        RETURNING id INTO v_id;
      END IF;
      UPDATE users SET last_login_at = now() WHERE id = v_id;
      RETURN v_id;
    END $$;

    CREATE OR REPLACE FUNCTION acf.resolve_api_key(p_prefix text)
    RETURNS TABLE (id uuid, organization_id uuid, secret_hash text, role_key text,
                   expires_at timestamptz, revoked_at timestamptz)
    LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
      SELECT k.id, k.organization_id, k.secret_hash, k.role_key, k.expires_at, k.revoked_at
      FROM api_keys k WHERE k.prefix = p_prefix $$;

    CREATE OR REPLACE FUNCTION acf.find_invitation(p_token_hash text)
    RETURNS TABLE (id uuid, organization_id uuid, email text, role_key text,
                   expires_at timestamptz, accepted_at timestamptz, revoked_at timestamptz)
    LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
      SELECT i.id, i.organization_id, i.email, i.role_key, i.expires_at, i.accepted_at, i.revoked_at
      FROM invitations i WHERE i.token_hash = p_token_hash $$;
    """)

    _run("GRANT USAGE ON SCHEMA public, acf TO acf_app")
    _run(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(CRUD_TABLES)} TO acf_app")
    _run("GRANT SELECT, INSERT ON audit_events TO acf_app")  # append-only
    _run("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO acf_app")
    _run("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA acf FROM PUBLIC")
    _run("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA acf TO acf_app")


def downgrade() -> None:
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM acf_app")
    op.execute("REVOKE ALL ON SCHEMA public, acf FROM acf_app")
    for t in CRUD_TABLES + ["audit_events"]:
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
    for pol, t in [
        ("org_member_read", "organizations"),
        ("org_current_write", "organizations"),
        ("membership_own_read", "memberships"),
        ("membership_org_write", "memberships"),
        ("user_visible", "users"),
        ("user_self_update", "users"),
        ("audit_read", "audit_events"),
        ("audit_append", "audit_events"),
        ("idempotency_own", "idempotency_records"),
    ]:
        op.execute(f"DROP POLICY IF EXISTS {pol} ON {t}")
    op.execute("DROP SCHEMA acf CASCADE")
