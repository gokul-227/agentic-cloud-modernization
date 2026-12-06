"""lookup of reviews with a pending cloud-options retry (startup resume)

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # On startup the API has no tenant context; this narrow lookup returns only (review id, org id)
    # for reviews whose rate-limited cloud-options retry was interrupted, so the engine can bind
    # each tenant and resume under normal RLS.
    op.execute("""
    CREATE OR REPLACE FUNCTION acf.pending_cloud_retries()
    RETURNS TABLE (id uuid, organization_id uuid)
    LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
      SELECT r.id, r.organization_id FROM reviews r
      WHERE r.status = 'completed'
        AND (r.coverage -> 'ai' -> 'cloud_retry' ->> 'pending') = 'true' $$
    """)
    op.execute("GRANT EXECUTE ON FUNCTION acf.pending_cloud_retries() TO acf_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS acf.pending_cloud_retries()")
