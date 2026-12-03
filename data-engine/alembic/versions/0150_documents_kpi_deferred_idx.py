"""Indice parcial de los documentos con extraccion KPI diferida.

Revision ID: 0150_documents_kpi_deferred_idx
Revises: 0149_mp_unit_expr_stats

Causa MEDIDA por el piloto en prod (3 dic 2026, PG 17.11): backfill_document_kpis
(scheduler kpi_backfill, cada 5 min por tenant) busca los documentos con
metadata->'kpi_deferred' (columna JSON, no jsonb) sin indice sobre esa
expresion. Con tenant 2: Index Scan ix_documents_tenant_id + Filter, 42.305
filas leidas y descartadas para 0 resultados (8 diferidos en el tenant, 103 en
total), 2,77 s frio / 0,70 s caliente, y cada fila descartada detostea su
metadata (toast de documents: 860 MB, 55,5 % de shared_buffers con avg usage
0,56). Ese barrido expulsa market_prices de la cache.

Cambio: indice parcial (tenant_id, created_at) WHERE
CAST(metadata ->> 'kpi_deferred' AS VARCHAR) IS NOT NULL, CONCURRENTLY. Es
EXACTAMENTE la expresion que compila SQLAlchemy para
Document.metadata_["kpi_deferred"].as_string().isnot(None) en PG (un test lo
compara con el compilador). OJO: las lecturas de ruta (attempts, queued_at,
not_before) usan `#>> '{kpi_deferred,...}'`, pero la de existencia es
`->> 'kpi_deferred'` con CAST a VARCHAR. Cubre el ORDER BY created_at del job.
Indexa ~100 filas. Sin cambios de datos
ni de consultas. En sqlite no hace nada (no admite `#>>`; el indice es una
optimizacion solo de PG).
"""

import sqlalchemy as sa

from alembic import op

revision = "0150_documents_kpi_deferred_idx"
down_revision = "0149_mp_unit_expr_stats"
branch_labels = None
depends_on = None

INDEX = "ix_documents_kpi_deferred"
TABLE = "documents"
COLUMNS = ["tenant_id", "created_at"]
WHERE = "CAST(metadata ->> 'kpi_deferred' AS VARCHAR) IS NOT NULL"


def _invalid(bind) -> bool:
    """True si existe el indice INVALID (CONCURRENTLY interrumpido) sobre esta tabla."""
    return bool(
        bind.execute(
            sa.text(
                "select 1 from pg_index i "
                "join pg_class idx on idx.oid = i.indexrelid "
                "where i.indrelid = cast(:tabla as regclass) "
                "and idx.relname = :nombre and not i.indisvalid"
            ),
            {"tabla": TABLE, "nombre": INDEX},
        ).first()
    )


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        if _invalid(bind):
            op.drop_index(INDEX, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
        op.create_index(
            INDEX,
            TABLE,
            COLUMNS,
            postgresql_where=sa.text(WHERE),
            postgresql_concurrently=True,
            if_not_exists=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
