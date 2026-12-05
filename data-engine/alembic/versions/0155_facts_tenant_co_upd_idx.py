"""Indice (tenant_id, company_id, updated_at DESC) en financial_facts para max(updated_at) por empresa.

Revision ID: 0155_facts_tenant_co_upd_idx
Revises: 0154_analyst_consensus_snapshots

Causa [inferencia por lectura de codigo; EXPLAIN de prod PENDIENTE]:
fair_value_service._thesis_input_freshness hace
`select company_id, max(updated_at) from financial_facts where company_id in (...)
and tenant_id = :t group by company_id`. Ningun indice cubre (company_id, updated_at):
PG lee del heap todas las filas de esas empresas. Es el camino frio de
context_read del screener margen_seguridad (42,3 s en calma, medido por el piloto).

Medido en LAB SINTETICO (PG 16.2 local, 1 tenant, 3,06M facts, 1.500 empresas, tras
VACUUM ANALYZE; NO es prod): Seq Scan 715-786 ms -> Index Only Scan sin acceso a heap,
325 ms (7.335 hits + 1.343 reads vs 50.000 buffers). Tamano del indice en lab 21 MB
(updated_at identico en toda la carga sintetica, deduplicacion de btree: NO extrapolable).
[estimado] en prod con timestamps reales: ~40 B/fila, ~3,1M filas => ~120-150 MB; margen
de disco recomendado >= 300 MB libres (CONCURRENTLY hace dos pasadas y mantiene el
indice parcial hasta terminar). Hay que verificar con EXPLAIN que el planner lo usa; el
index-only scan necesita visibility map al dia (autovacuum/VACUUM).

CONCURRENTLY dentro de autocommit_block, como 0153. Sin cambios de datos ni de
resultados. En sqlite no hace nada. Pendiente de aplicar en prod (sin despliegue aqui).
"""

import sqlalchemy as sa

from alembic import op

revision = "0155_facts_tenant_co_upd_idx"
down_revision = "0154_analyst_consensus_snapshots"
branch_labels = None
depends_on = None

INDEX = "ix_facts_tenant_company_upd"
TABLE = "financial_facts"
COLUMNS = ["tenant_id", "company_id", sa.text("updated_at DESC")]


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
            postgresql_concurrently=True,
            if_not_exists=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
