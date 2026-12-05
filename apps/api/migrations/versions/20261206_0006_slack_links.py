"""slack user links

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

TABLES = ("slack_user_links", "slack_link_nonces")


def upgrade() -> None:
    op.create_table(
        "slack_user_links",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("integration_id", sa.UUID(), nullable=False),
        sa.Column("slack_user_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_slack_user_links"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_slack_user_links_organization_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "integration_id"],
            ["integrations.organization_id", "integrations.id"],
            name="fk_slack_user_links_integration",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_slack_user_links_user_id_users", ondelete="CASCADE"),
        sa.UniqueConstraint("integration_id", "slack_user_id", name="uq_slack_user_links_slack_user"),
    )
    op.create_index("ix_slack_user_links_organization_id", "slack_user_links", ["organization_id"])
    op.create_index("ix_slack_user_links_user_id", "slack_user_links", ["user_id"])
    op.create_table(
        "slack_link_nonces",
        sa.Column("nonce", sa.String(length=64), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("nonce", name="pk_slack_link_nonces"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_slack_link_nonces_organization_id_organizations",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_slack_link_nonces_organization_id", "slack_link_nonces", ["organization_id"])
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""CREATE POLICY tenant_isolation ON {t} FOR ALL
            USING (organization_id = acf.current_org()) WITH CHECK (organization_id = acf.current_org())"""
        )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON slack_user_links TO acf_app")
    op.execute("GRANT SELECT, INSERT ON slack_link_nonces TO acf_app")


def downgrade() -> None:
    op.drop_table("slack_link_nonces")
    op.drop_table("slack_user_links")
