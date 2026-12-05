"""integration lookup for webhooks

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # An external installation (e.g. a GitHub App installation) belongs to exactly one organization.
    op.drop_constraint("uq_integrations_external", "integrations", type_="unique")
    op.create_unique_constraint("uq_integrations_provider_external", "integrations", ["provider", "external_id"])
    # Webhooks arrive without tenant context; this narrow lookup maps (provider, external id) to
    # the owning integration so the handler can then bind that tenant and use normal RLS.
    op.execute("""
    CREATE OR REPLACE FUNCTION acf.find_integration(p_provider text, p_external_id text)
    RETURNS TABLE (id uuid, organization_id uuid)
    LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
      SELECT i.id, i.organization_id FROM integrations i
      WHERE i.provider = p_provider AND i.external_id = p_external_id $$
    """)
    op.execute("GRANT EXECUTE ON FUNCTION acf.find_integration(text, text) TO acf_app")


def downgrade() -> None:
    op.drop_constraint("uq_integrations_provider_external", "integrations", type_="unique")
    op.create_unique_constraint("uq_integrations_external", "integrations", ["organization_id", "provider", "external_id"])
    op.execute("DROP FUNCTION IF EXISTS acf.find_integration(text, text)")
