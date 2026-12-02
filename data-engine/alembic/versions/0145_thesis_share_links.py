"""Enlaces publicos revocables a tesis publicadas.

Revision ID: 0145_thesis_share_links
Revises: 0144_thesis_comments
"""

import sqlalchemy as sa

from alembic import op

revision = "0145_thesis_share_links"
down_revision = "0144_thesis_comments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "thesis_share_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column(
            "thesis_version_id",
            sa.Integer(),
            sa.ForeignKey("thesis_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_thesis_share_links_tenant_id", "thesis_share_links", ["tenant_id"])
    op.create_index(
        "ix_thesis_share_links_thesis_version_id", "thesis_share_links", ["thesis_version_id"]
    )
    op.create_index("ix_thesis_share_links_token_hash", "thesis_share_links", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_table("thesis_share_links")
