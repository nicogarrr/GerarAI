"""Snapshots del consenso de recomendaciones de analistas (Finnhub, por tenant).

Revision ID: 0154_analyst_consensus_snapshots
Revises: 0153_thesis_company_status_idx

Tabla nueva, sin tocar datos existentes. Acotada por tenant_id: la licencia
FREE de Finnhub es de uso personal, asi que el dato solo se sirve al tenant
autorizado (guarda en app.services.consensus_snapshots).
"""

import sqlalchemy as sa

from alembic import op

revision = "0154_analyst_consensus_snapshots"
down_revision = "0153_thesis_company_status_idx"
branch_labels = None
depends_on = None

TABLE = "analyst_consensus_snapshots"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("strong_buy", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("buy", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hold", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sell", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("strong_sell", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source", sa.String(40), nullable=False, server_default="finnhub"),
        sa.Column("attribution", sa.String(255), nullable=False,
                  server_default="Fuente: Finnhub (finnhub.io) - uso personal"),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "company_id", "period", "source",
                            name="uq_analyst_consensus_snapshot"),
    )
    op.create_index(f"ix_{TABLE}_tenant_id", TABLE, ["tenant_id"])
    op.create_index(f"ix_{TABLE}_company_id", TABLE, ["company_id"])


def downgrade() -> None:
    op.drop_table(TABLE)
