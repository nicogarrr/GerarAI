"""Indice parcial de documentos privados/tombstoned para el donante de hechos.

Revision ID: 0151_documents_private_idx
Revises: 0150_documents_kpi_deferred_idx

Causa MEDIDA por el piloto en prod (3 dic 2026, PG 17.11, EXPLAIN ANALYZE GOOGL
cid 801 tenant 34): select_donor_tenants_for_facts_batch tarda 2881 ms en frio y
2105 ms son el Seq Scan de documents (319.628 filas leidas y descartadas, 14.381
buffers, 0 filas devueltas) del SubPlan `NOT IN (select documents.id where
retention_tombstoned_at is not null or lower(source_type) in (privados))`. Ese
agregado alimenta peers/comparison, valuation y fair-value (90-140 s con
contencion en el log lento).

Cambio: indice parcial (id) WHERE <mismo predicado> CONCURRENTLY. Indexa solo los
documentos privados o tombstoned (pocos), asi el SubPlan pasa a Index Only Scan.
Sin cambios de datos ni de resultados. En sqlite no hace nada.
"""

import sqlalchemy as sa

from alembic import op

revision = "0151_documents_private_idx"
down_revision = "0150_documents_kpi_deferred_idx"
branch_labels = None
depends_on = None

INDEX = "ix_documents_private"
TABLE = "documents"
COLUMNS = ["id"]
PRIVATE_TYPES = (
    "chat", "dummy", "external_thesis", "inferred", "manual", "manual_transcript",
    "manual_upload", "own_thesis", "personal_note", "placeholder", "seed", "test", "user",
)
WHERE = (
    "retention_tombstoned_at IS NOT NULL OR lower(source_type) IN ("
    + ", ".join(f"'{t}'" for t in PRIVATE_TYPES)
    + ")"
)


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
