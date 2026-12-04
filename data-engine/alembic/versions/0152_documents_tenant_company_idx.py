"""Indice (tenant_id, company_id) en documents para los conteos de snapshots.

Revision ID: 0152_docs_tenant_company_idx
Revises: 0151_documents_private_idx

Causa MEDIDA por el piloto en prod (4 dic 2026, EXPLAIN ANALYZE BUFFERS, tenant 2,
40 ids, tras #6817): el Index Scan ix_documents_company_id de la consulta externa
del conteo de documentos tarda 484 ms en frio (2.398 buffers leidos, 1.327 filas
utiles; descarta ~11.9k de otros tenants por filtro). En caliente 6,7 ms.

Cambio: indice (tenant_id, company_id) CONCURRENTLY, para que ese acceso lea solo
las filas del tenant. Sin cambios de datos ni de resultados. En sqlite no hace
nada. Efecto esperado en frio [estimado, no medido]: ~480 ms -> ~60 ms; hay que
verificar con EXPLAIN que el planner lo usa.
"""

import sqlalchemy as sa

from alembic import op

revision = "0152_docs_tenant_company_idx"
down_revision = "0151_documents_private_idx"
branch_labels = None
depends_on = None

INDEX = "ix_documents_tenant_company"
TABLE = "documents"
COLUMNS = ["tenant_id", "company_id"]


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
