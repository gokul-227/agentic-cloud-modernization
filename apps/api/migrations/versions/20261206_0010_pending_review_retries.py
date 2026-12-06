"""extend the startup-resume lookup to reviews with a pending summary/findings (review) retry

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_FN = """
CREATE OR REPLACE FUNCTION acf.pending_cloud_retries()
RETURNS TABLE (id uuid, organization_id uuid)
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  SELECT r.id, r.organization_id FROM reviews r
  WHERE r.status = 'completed'
    AND ((r.coverage -> 'ai' -> 'cloud_retry' ->> 'pending') = 'true'
         OR (r.coverage -> 'ai' -> 'narrative_retry' ->> 'pending') = 'true'{extra}) $$
"""


def upgrade() -> None:
    # Same narrow (review id, org id) lookup, now also covering coverage.ai.review_retry, so the
    # summary retry no longer needs a cloud_retry "waiting_for" marker to be found after a restart.
    op.execute(_FN.format(extra="\n         OR (r.coverage -> 'ai' -> 'review_retry' ->> 'pending') = 'true'"))
    op.execute("GRANT EXECUTE ON FUNCTION acf.pending_cloud_retries() TO acf_app")


def downgrade() -> None:
    op.execute(_FN.format(extra=""))
    op.execute("GRANT EXECUTE ON FUNCTION acf.pending_cloud_retries() TO acf_app")
