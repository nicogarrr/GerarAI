"""Shadow projection of Mongo-backed community aliases (BCT-05)."""

import sqlalchemy as sa

from alembic import op

revision = "0195_community_alias_projection"
down_revision = "0194_community_comment_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "community_alias_projections",
        sa.Column("profile_id", sa.Integer(), sa.ForeignKey("community_profiles.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("alias", sa.String(20), nullable=True),
        sa.Column("owner_revision", sa.BigInteger(), nullable=False),
        sa.Column("slot_version", sa.BigInteger(), nullable=True),
        sa.CheckConstraint("owner_revision >= 1", name="ck_community_alias_owner_revision"),
        sa.CheckConstraint("(alias IS NULL AND slot_version IS NULL) OR "
                           "(alias IS NOT NULL AND slot_version IS NOT NULL AND slot_version >= 1)",
                           name="ck_community_alias_slot_version"),
    )


def downgrade() -> None:
    op.drop_table("community_alias_projections")
