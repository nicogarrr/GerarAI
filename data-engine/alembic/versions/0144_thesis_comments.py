"""Comentarios cortos de titulares sobre tesis publicadas y sus reportes.

Revision ID: 0144_thesis_comments
Revises: 0143_thesis_votes
"""

import sqlalchemy as sa

from alembic import op

revision = "0144_thesis_comments"
down_revision = "0143_thesis_votes"
branch_labels = None
depends_on = None


def _ts():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def upgrade() -> None:
    op.create_table(
        "thesis_comments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("thesis_version_id", sa.Integer(), sa.ForeignKey("thesis_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("body", sa.String(280), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="visible"),
        sa.Column("hidden_reason", sa.String(40), nullable=True),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
        sa.UniqueConstraint("thesis_version_id", "tenant_id", "user_id", name="uq_thesis_comment_author"),
    )
    for col in ("tenant_id", "thesis_version_id", "company_id", "status"):
        op.create_index(f"ix_thesis_comments_{col}", "thesis_comments", [col])
    op.create_table(
        "thesis_comment_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("comment_id", sa.Integer(), sa.ForeignKey("thesis_comments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("reporter_is_holder", sa.Boolean(), nullable=False, server_default=sa.false()),
        *_ts(),
        sa.UniqueConstraint("comment_id", "tenant_id", name="uq_thesis_comment_report_tenant"),
    )
    op.create_index("ix_thesis_comment_reports_tenant_id", "thesis_comment_reports", ["tenant_id"])
    op.create_index("ix_thesis_comment_reports_comment_id", "thesis_comment_reports", ["comment_id"])


def downgrade() -> None:
    op.drop_table("thesis_comment_reports")
    op.drop_table("thesis_comments")
