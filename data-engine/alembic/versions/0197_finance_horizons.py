"""Record unpaid expenses and explicit review of cash before estimating capacity."""

import sqlalchemy as sa

from alembic import op

revision = "0197_finance_horizons"
down_revision = "0196_personal_finance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "personal_finance_settings",
        sa.Column(
            "pending_reviewed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "personal_finance_entries",
        sa.Column(
            "pending",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    # Pending rows did not exist in the previous contract. Retain their data
    # by refusing to erase their status rather than turning them into paid bills.
    table = sa.table("personal_finance_entries", sa.column("pending", sa.Boolean()))
    if (
        op.get_bind()
        .execute(sa.select(sa.literal(1)).select_from(table).where(table.c.pending).limit(1))
        .scalar()
    ):
        raise RuntimeError("Resolve unpaid finance entries before removing their status")
    op.drop_column("personal_finance_entries", "pending")
    op.drop_column("personal_finance_settings", "pending_reviewed")
