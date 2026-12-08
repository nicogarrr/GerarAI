"""valuation_level_states: ultimo nivel por valoracion por ticker seguido.

Revision ID: 0161_valuation_level_states
Revises: 0160_thesis_argument_checks

Tabla de estado del proveedor de niveles por valoracion (margen de seguridad
sobre el valor justo canonico): una fila por (tenant, simbolo) con el ultimo
nivel 1..4 leido, el margen y el valor justo que lo produjo. Es la memoria
que el esqueleto ``entry_level_alerts`` necesita para avisar solo al subir de
nivel: sin ella cada pasada avisaria del mismo nivel. Espejo minimo de
``dca_signal_states`` (0083), sin hit rates ni precios live: el nivel por
valoracion sale solo del ultimo cierre asentado y el valor justo.

Aditiva y reversible: solo crea la tabla.
"""

import sqlalchemy as sa

from alembic import op

revision = "0161_valuation_level_states"
down_revision = "0160_thesis_argument_checks"
branch_labels = None
depends_on = None

TABLE = "valuation_level_states"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True, index=True),
        sa.Column("symbol", sa.String(20), nullable=False, index=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=True, index=True),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("previous_level", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("signal_date", sa.Date(), nullable=False),
        sa.Column("close", sa.Numeric(20, 6), nullable=True),
        sa.Column("fair_value", sa.Numeric(20, 6), nullable=True),
        sa.Column("margin", sa.Numeric(12, 6), nullable=True),
        sa.Column("fair_value_source", sa.String(20), nullable=True),
        sa.Column("params_version", sa.String(40), nullable=False),
        sa.Column("last_alerted_level", sa.Integer(), nullable=True),
        sa.Column("last_alerted_period", sa.String(7), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data_source", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "symbol", name="uq_valuation_level_state_tenant_symbol"),
    )


def downgrade() -> None:
    op.drop_table(TABLE)
