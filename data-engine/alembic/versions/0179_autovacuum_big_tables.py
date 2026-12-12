"""Autovacuum por tabla en las tablas grandes de ingesta (A24-6).

Revision ID: 0179_autovacuum_big_tables
Revises: 0178_thesis_watch

Medido en produccion 2026-12-12 (deploy main-267d3090, solo lectura):
financial_facts 27,8 M filas vivas / 2,40 M muertas, ultimo autovacuum
2026-12-10; market_prices 8,58 M / 1,20 M muertas, ultimo autovacuum
2026-12-09; calculated_metrics 2,69 M / 170 k; document_chunks
1,33 M / 64 k, ultimo autovacuum 2026-12-06. Con el factor por defecto
(autovacuum_vacuum_scale_factor=0.2) el umbral de financial_facts es
~5,5 M tuplas muertas: la tabla acumula bloat y seq scans caros
(6.807 seq scans / 17,4 mil M tuplas leidas acumuladas; market_prices
26.159 / 3,0 mil M) mucho antes de que autovacuum actue.

Se baja el factor por tabla a 0.02 (vacuum) y 0.01 (analyze): umbrales
~550 k / ~170 k tuplas en financial_facts, proporcionados a su ritmo de
ingesta, sin tocar el ajuste global ni el resto de tablas. ALTER TABLE
SET de reloptions no reescribe la tabla ni bloquea escrituras mas alla
del lock breve de catalogo. En sqlite es no-op declarado (sin
autovacuum). Downgrade: RESET a los valores por defecto.

Deploy: migracion nueva => ensayo Alembic fail-closed (reh) como
0171/0172/0175; sin CONCURRENTLY ni DDL pesado.
"""

import sqlalchemy as sa

from alembic import op

revision = "0179_autovacuum_big_tables"
down_revision = "0178_thesis_watch"
branch_labels = None
depends_on = None

TABLES = (
    "financial_facts",
    "market_prices",
    "calculated_metrics",
    "document_chunks",
)
OPTIONS = (
    "autovacuum_vacuum_scale_factor = 0.02, "
    "autovacuum_analyze_scale_factor = 0.01"
)
RESET = "autovacuum_vacuum_scale_factor, autovacuum_analyze_scale_factor"


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table in TABLES:
        bind.execute(sa.text(f"ALTER TABLE {table} SET ({OPTIONS})"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table in TABLES:
        bind.execute(sa.text(f"ALTER TABLE {table} RESET ({RESET})"))
