"""Estadisticas extendidas de la unidad de cotizacion en market_prices.

Revision ID: 0149_mp_unit_expr_stats
Revises: 0148_thesis_investor_follows

Causa MEDIDA por el piloto en prod (3 dic 2026, PG 17.11, 7,2 M filas): la
LATERAL de liquidez de propicks (_LIQUIDITY_LATERAL_PG) filtra por
upper(trim(coalesce(quote_currency,''))) = 'USD'. Sin estadisticas de esa
expresion el estimador asume selectividad por defecto: estima rows=37 donde hay
4.551 por empresa, cree que ordenar es barato y elige un Index Scan por
ix_market_prices_company_id + Sort (793 ms caliente, 2,3 s frio, 29.790
buffers). Con CREATE STATISTICS sobre la expresion + company_id y ANALYZE (en
transaccion con ROLLBACK, prod intacta) el planner estima rows=4157 y elige
Index Scan Backward por uq_market_price_company_date sin Sort: 16,5 / 15,7 ms,
2.586 buffers.

Cambio: solo CREATE STATISTICS IF NOT EXISTS + ANALYZE market_prices. Sin
indices nuevos, sin cambios de datos ni de consultas. En PG ANALYZE toma
ShareUpdateExclusiveLock (no bloquea lecturas ni escrituras); medido 4,35 s en
reposo, puede tardar mas con carga. Reversible con DROP STATISTICS. En sqlite
no hace nada (no hay estadisticas extendidas).
Pendiente de aplicar en produccion (sin despliegue en este commit); el
despliegue sigue la regla de backup previo de AGENTS.md.
"""

import sqlalchemy as sa

from alembic import op

revision = "0149_mp_unit_expr_stats"
down_revision = "0148_thesis_investor_follows"
branch_labels = None
depends_on = None

STATS_NAME = "st_market_prices_unit_company"
_CREATE = (
    f"CREATE STATISTICS IF NOT EXISTS {STATS_NAME} "
    "ON (upper(trim(coalesce(quote_currency, '')))), company_id FROM market_prices"
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute(sa.text(_CREATE))
    op.execute(sa.text("ANALYZE market_prices"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute(sa.text(f"DROP STATISTICS IF EXISTS {STATS_NAME}"))
    op.execute(sa.text("ANALYZE market_prices"))
