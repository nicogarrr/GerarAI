"""Persist whether a sale credited its net proceeds to cash.

Revision ID: 0141_transaction_credit_cash
Revises: 0140_news_url_idx

A manual sale can add its net proceeds to the currency's cash balance. Without
a persisted flag, deleting or editing the sale left that money in the portfolio
with no transaction backing it. Existing rows default to false: imports and
batch paths never credited cash.
"""
import sqlalchemy as sa

from alembic import op

revision = "0141_transaction_credit_cash"
down_revision = "0140_news_url_idx"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column(
            "credit_cash",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("transactions", "credit_cash")
