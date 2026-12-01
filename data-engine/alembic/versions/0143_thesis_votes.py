"""Votos «me sirve» sobre tesis publicadas.

Revision ID: 0143_thesis_votes
Revises: 0142_tax_report_data_fingerprint
"""

import sqlalchemy as sa

from alembic import op

revision = "0143_thesis_votes"
down_revision = "0142_tax_report_data_fingerprint"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "thesis_votes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("thesis_version_id", sa.Integer(), sa.ForeignKey("thesis_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("holds_position", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("thesis_version_id", "tenant_id", "user_id", name="uq_thesis_vote_voter"),
    )
    op.create_index("ix_thesis_votes_tenant_id", "thesis_votes", ["tenant_id"])
    op.create_index("ix_thesis_votes_thesis_version_id", "thesis_votes", ["thesis_version_id"])
    op.create_index("ix_thesis_votes_company_id", "thesis_votes", ["company_id"])


def downgrade() -> None:
    op.drop_table("thesis_votes")
