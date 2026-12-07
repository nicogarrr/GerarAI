"""Estado y prueba medible por argumento bull/bear (tabla nueva)."""

import sqlalchemy as sa

from alembic import op

revision = "0160_thesis_argument_checks"
down_revision = "0159_analyst_consensus_nullable"
branch_labels = None
depends_on = None

TABLE = "thesis_argument_checks"


def upgrade() -> None:
    if TABLE in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("argument", sa.Text(), nullable=False),
        sa.Column("test_metric", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="no_evaluable"),
        sa.Column("source_url", sa.String(500), nullable=True),
        sa.Column("source_date", sa.Date(), nullable=True),
        sa.Column("what_to_watch", sa.Text(), nullable=True),
        sa.Column("next_check_date", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_thesis_argument_checks_tenant_id", TABLE, ["tenant_id"])
    op.create_index("ix_thesis_argument_checks_company_id", TABLE, ["company_id"])
    op.create_index("ix_thesis_argument_checks_company_side", TABLE, ["company_id", "side"])


def downgrade() -> None:
    if TABLE in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table(TABLE)
