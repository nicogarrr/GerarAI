"""Indice (company_id, status) en thesis_versions para la tesis publicada compartida.

Revision ID: 0153_thesis_company_status_idx
Revises: 0152_docs_tenant_company_idx

Causa MEDIDA por el piloto en prod (4 dic 2026, EXPLAIN ANALYZE BUFFERS, 40 ids):
_published_theses_by_scope (snapshots) usa ix_thesis_versions_company_id, que
devuelve 1.966 filas (todas las versiones de todos los tenants) y filtra
status = 'published' en el heap: 1.302 buffers para 22 filas utiles. El perfil en
frio de snapshots x40 muestra el par de queries de tesis como primer coste
(0,66-0,91 s); en caliente 1,8 ms.

Cambio: indice (company_id, status) CONCURRENTLY, para leer solo las ~22 filas
publicadas. Compuesto y no parcial: casa con status = <param> aunque llegue como
bind. Sin cambios de datos ni de resultados. En sqlite no hace nada. Efecto
esperado [estimado, no medido]: buffers 1.302 -> ~30; hay que verificar con
EXPLAIN que el planner lo usa.
"""

import sqlalchemy as sa

from alembic import op

revision = "0153_thesis_company_status_idx"
down_revision = "0152_docs_tenant_company_idx"
branch_labels = None
depends_on = None

INDEX = "ix_thesis_versions_company_status"
TABLE = "thesis_versions"
COLUMNS = ["company_id", "status"]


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
