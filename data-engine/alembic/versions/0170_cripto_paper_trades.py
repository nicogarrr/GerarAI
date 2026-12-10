"""Crea ``crypto_paper_trades`` (paper trading de senales cripto por tenant).

Patron 0165: CREATE TABLE IF NOT EXISTS (adopcion en dev), downgrade no destructivo.

Revision ID: 0170_cripto_paper_trades
Revises: 0169_cripto_senales
Create Date: 2026-12-10
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0170_cripto_paper_trades"
down_revision: str | None = "0169_cripto_senales"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS crypto_paper_trades (
            id SERIAL PRIMARY KEY,
            tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            signal_id INTEGER NOT NULL REFERENCES crypto_signals(id) ON DELETE CASCADE,
            simbolo VARCHAR(10) NOT NULL,
            direccion VARCHAR(8) NOT NULL,
            entrada_precio NUMERIC(28, 8) NOT NULL,
            entrada_ts_utc TIMESTAMP WITHOUT TIME ZONE NOT NULL,
            entrada_leido_utc TIMESTAMP WITHOUT TIME ZONE NOT NULL,
            fee_entrada NUMERIC(28, 8) NOT NULL,
            status VARCHAR(8) NOT NULL DEFAULT 'open',
            salida_precio NUMERIC(28, 8),
            salida_ts_utc TIMESTAMP WITHOUT TIME ZONE,
            salida_motivo VARCHAR(24),
            fee_salida NUMERIC(28, 8),
            pnl_pct_neto NUMERIC(12, 6),
            cantidad NUMERIC(28, 8) NOT NULL DEFAULT 1,
            version_coste VARCHAR(80) NOT NULL,
            created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
            updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT uq_crypto_paper_signal UNIQUE (tenant_id, signal_id)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_crypto_paper_trades_tenant_id ON crypto_paper_trades (tenant_id)")


def downgrade() -> None:
    # No destructivo: la tabla puede tener resultados de simulacion.
    pass
