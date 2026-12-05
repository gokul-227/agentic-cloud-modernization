"""finding tickets (Jira / Linear) and sealed connector credentials

Revision ID: 0007
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Sealed OAuth token bundles (enc:v1:...) exceed the old 300-character reference column.
    op.alter_column("integrations", "credential_ref", type_=sa.Text(), existing_type=sa.String(300))
    op.create_table(
        "finding_tickets",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("finding_id", sa.UUID(), nullable=False),
        sa.Column("integration_id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("target", sa.String(length=100), nullable=False),
        sa.Column("external_key", sa.String(length=100), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_finding_tickets_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "finding_id"],
            ["review_findings.organization_id", "review_findings.id"],
            name="fk_finding_tickets_finding",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "integration_id"],
            ["integrations.organization_id", "integrations.id"],
            name="fk_finding_tickets_integration",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_finding_tickets")),
        sa.UniqueConstraint(
            "organization_id", "finding_id", "integration_id", name="uq_finding_tickets_finding_integ"
        ),
    )
    op.create_index(op.f("ix_finding_tickets_organization_id"), "finding_tickets", ["organization_id"])
    op.create_index(op.f("ix_finding_tickets_finding_id"), "finding_tickets", ["finding_id"])
    op.execute("ALTER TABLE finding_tickets ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE finding_tickets FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_isolation ON finding_tickets FOR ALL
        USING (organization_id = acf.current_org()) WITH CHECK (organization_id = acf.current_org())""")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON finding_tickets TO acf_app")


def downgrade() -> None:
    op.drop_table("finding_tickets")
    op.alter_column("integrations", "credential_ref", type_=sa.String(300), existing_type=sa.Text())
