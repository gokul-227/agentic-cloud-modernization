"""review report share links (hashed tokens) and their unauthenticated lookup

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_shares",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("review_id", sa.UUID(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("token_hint", sa.String(length=12), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("last_accessed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("access_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_review_shares_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "review_id"],
            ["reviews.organization_id", "reviews.id"],
            name="fk_review_shares_review",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_shares")),
        sa.UniqueConstraint("token_hash", name="uq_review_shares_token_hash"),
    )
    op.create_index(op.f("ix_review_shares_organization_id"), "review_shares", ["organization_id"])
    op.create_index(op.f("ix_review_shares_review_id"), "review_shares", ["review_id"])
    op.execute("ALTER TABLE review_shares ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE review_shares FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_isolation ON review_shares FOR ALL
        USING (organization_id = acf.current_org()) WITH CHECK (organization_id = acf.current_org())""")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON review_shares TO acf_app")
    # Share links arrive without tenant context: map a token hash to (share, org, review) only while
    # the link is live, so the handler can bind that tenant and read the report under normal RLS.
    op.execute("""
    CREATE OR REPLACE FUNCTION acf.find_review_share(p_token_hash text)
    RETURNS TABLE (id uuid, organization_id uuid, review_id uuid)
    LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
      SELECT s.id, s.organization_id, s.review_id FROM review_shares s
      WHERE s.token_hash = p_token_hash AND s.revoked_at IS NULL AND s.expires_at > now() $$
    """)
    op.execute("REVOKE ALL ON FUNCTION acf.find_review_share(text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION acf.find_review_share(text) TO acf_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS acf.find_review_share(text)")
    op.drop_table("review_shares")
