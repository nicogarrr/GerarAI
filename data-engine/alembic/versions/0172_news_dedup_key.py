"""Clave natural de dedup en news_events: columna dedup_key + unico parcial.

Revision ID: 0172_news_dedup_key
Revises: 0171_facts_latest_window_idx

Causa (auditoria VM 2026-12-12, fixwork/a14-paralela/vm-ops.md A3):
news_events volvio a ~1,08 M filas / 2,5 GB en ~21 h tras borrar
1.749.028 duplicados el 11-dic. La ingesta deduplicaba solo en memoria
(news_identity: URL normalizada o titular por empresa) con
check-then-insert y sin restriccion en base de datos: workers en
paralelo (carriles tracked/universo/macro/RSS por tenant) pasan el
chequeo a la vez e insertan la misma noticia.

Esta migracion persiste la clave natural que la ingesta ya calculaba
(app.services.news_identity.dedup_key: ``u:<host/path>`` sin
query/fragmento, o ``t:<company_id>:<titular normalizado>`` sin URL) y
la protege con un indice unico parcial (tenant_id, dedup_key) WHERE
dedup_key IS NOT NULL. Filas sin clave (NULL) quedan fuera: analisis
manual/privado del usuario y escritores con identidad propia
(sec_filing_identity de Form 144 / 13D-G, SUBTEL). tenant_id NULL
(legacy) no colisiona en Postgres; esas filas las sigue cubriendo el
chequeo en memoria.

Sin backfill en la migracion a proposito: la columna nace NULL, el
indice parcial no puede fallar por duplicados historicos y no hay
escritura masiva sobre 1 M filas en el deploy. El backfill + borrado
de duplicados existentes va por lotes con
scripts/dedup_news_events.py (dry-run por defecto). El indice se crea
CONCURRENTLY (autocommit_block, como 0140/0171): sin bloqueo de
escrituras; la columna nullable sin default es solo metadatos en
Postgres >= 11.

Deploy: el carril de ensayo Alembic (reh-rapido.sh) es fail-closed
ante migraciones nuevas; este deploy necesita ensayo manual/marcador
reh-approved como el de 0171.
"""

import sqlalchemy as sa

from alembic import op

revision = "0172_news_dedup_key"
down_revision = "0171_facts_latest_window_idx"
branch_labels = None
depends_on = None

INDEX = "uq_news_events_tenant_dedup_key"
TABLE = "news_events"
COLUMN = "dedup_key"
WHERE = "dedup_key IS NOT NULL"


def _schema(bind) -> str:
    # Bind DDL to the namespace of the table resolved by regclass, not to
    # the first same-named index found along search_path.
    return bind.execute(sa.text(
        "SELECT n.nspname FROM pg_class t "
        "JOIN pg_namespace n ON n.oid=t.relnamespace "
        "WHERE t.oid=cast(:table_name AS regclass)"
    ), {"table_name": TABLE}).scalar_one()


def _invalid(bind) -> bool:
    # Resolve the table through the migration connection's search_path, never
    # drop a same-named index belonging to another table/schema.
    return bool(bind.execute(sa.text(
        "SELECT 1 FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid "
        "WHERE i.indrelid=cast(:table_name AS regclass) "
        "AND idx.relname=:index_name AND NOT i.indisvalid"
    ), {"table_name": TABLE, "index_name": INDEX}).first())


def _has_column(bind) -> bool:
    return COLUMN in {c["name"] for c in sa.inspect(bind).get_columns(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind):
        op.add_column(TABLE, sa.Column(COLUMN, sa.String(1100), nullable=True))
    if bind.dialect.name == "postgresql":
        # PostgreSQL disallows CONCURRENTLY inside a transaction. Alembic's
        # block commits prior work (the column), then runs DDL in autocommit.
        with op.get_context().autocommit_block():
            schema = _schema(bind)
            if _invalid(bind):
                op.drop_index(INDEX, table_name=TABLE, schema=schema,
                              postgresql_concurrently=True, if_exists=True)
            op.create_index(INDEX, TABLE, ["tenant_id", COLUMN], schema=schema,
                            unique=True, postgresql_where=sa.text(WHERE),
                            postgresql_concurrently=True, if_not_exists=True)
        return
    existing = {index["name"] for index in sa.inspect(bind).get_indexes(TABLE)}
    if INDEX not in existing:
        op.create_index(INDEX, TABLE, ["tenant_id", COLUMN], unique=True,
                        sqlite_where=sa.text(WHERE))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.drop_index(INDEX, table_name=TABLE, schema=_schema(bind),
                          postgresql_concurrently=True, if_exists=True)
    else:
        op.drop_index(INDEX, table_name=TABLE, if_exists=True)
    if _has_column(bind):
        op.drop_column(TABLE, COLUMN)
