"""Reports on comments on uploaded theses (CT-12)."""

import sqlalchemy as sa

from alembic import op

revision = "0194_community_comment_reports"
down_revision = "0193_community_comment_status"
branch_labels = None
depends_on = None

_TABLE = "community_thesis_comment_reports"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("comment_id", sa.Integer(), sa.ForeignKey("community_thesis_comments.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("comment_id", "tenant_id", name="uq_community_comment_report_tenant"),
    )
    op.create_index("ix_community_comment_report_actor", _TABLE, ["tenant_id", "user_id", "created_at"])
    op.create_index("ix_community_comment_report_review", _TABLE, ["reviewed_at", "comment_id"])


def downgrade() -> None:
    reports = sa.table(_TABLE, sa.column("id", sa.Integer))
    if op.get_bind().scalar(sa.select(reports.c.id).limit(1)) is not None:
        raise RuntimeError("Removing the reports table would discard moderation history")
    op.drop_table(_TABLE)
