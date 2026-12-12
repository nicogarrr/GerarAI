"""Indice trigram GIN sobre lower(news_events.url) para la dedup por URL
normalizada (news_identity.prefetch_news_dedup / equivalent_news_event).

Revision ID: 0175_news_url_trgm_idx
Revises: 0174_product_events

Renumerada en la ronda 13 de fusion contra main vivo: 0173 ya era
calc_metrics y 0174 product_events (#8356 renumero el choque de los
dos 0173). Esta cuelga de 0174_product_events: cadena lineal, un head.

Causa (diagnostico de carga 2026-12-12 16:30-16:32 CET, load 5,41 ->
7,91 en la VM de 4 nucleos, informe en
workspace/fixwork/carga-postgres-16dic/INFORME.md): la precarga de
deduplicacion busca candidatos con ``lower(url) LIKE '%<host/path>%'``
(join contra hasta 100 patrones por tanda) y el camino sin precarga usa
``url ILIKE '%<host/path>%'``. El comodin inicial impide usar
ix_news_events_url (btree): el plan medido en prod es Parallel Index
Scan Backward sobre la PK con Filter, coste ~298k, 2 workers paralelos
por consulta, sobre 1,01 M filas / 2,5 GB. Con dos hilos de
refresh_ticker_news en paralelo eran ~6 procesos de Postgres quemando
~2 nucleos (cavaai-postgres 196-215 % CPU) encima del fondo estructural
(worker-sec y worker-alerts en su cap ~50 % cada uno).

La alternativa por igualdad sobre dedup_key (0172, ``u:<host/path>``)
todavia no cubre: medido en prod el 2026-12-12, solo 1.209 de
1.009.424 filas tienen dedup_key (sin backfill). Cuando el backfill de
scripts/dedup_news_events.py complete, la busqueda puede pasar a
igualdad y este indice sobraria; hasta entonces el trigram sirve a la
consulta tal cual, sin cambiar semantica ni resultados: mismos
candidatos, mismo orden, mismo tope.

pg_trgm es extension trusted (Postgres >= 13): la crea el propietario
de la base sin superusuario. Indice CONCURRENTLY en autocommit_block
como 0140/0171/0172, con recuperacion de indice INVALID. En sqlite la
migracion es no-op declarado: no hay pg_trgm y la dedup de tests corre
sobre tablas pequenas (el indice ORM lleva postgresql_using/ops, que
sqlite ignora).

Deploy: el carril de ensayo Alembic (reh-rapido.sh) es fail-closed
ante migraciones nuevas; este deploy necesita ensayo manual/marcador
reh-approved como el de 0171/0172. La creacion CONCURRENTLY sobre
1 M filas no bloquea escrituras.
"""

import sqlalchemy as sa

from alembic import op

revision = "0175_news_url_trgm_idx"
down_revision = "0174_product_events"
branch_labels = None
depends_on = None

INDEX = "ix_news_events_url_trgm"
TABLE = "news_events"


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


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        # sqlite: sin pg_trgm; no-op declarado (ver docstring).
        return
    # PostgreSQL disallows CONCURRENTLY inside a transaction. Alembic's
    # block commits prior work, then runs each DDL in autocommit mode.
    with op.get_context().autocommit_block():
        schema = _schema(bind)
        bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        if _invalid(bind):
            op.drop_index(INDEX, table_name=TABLE, schema=schema,
                          postgresql_concurrently=True, if_exists=True)
        quote = bind.dialect.identifier_preparer.quote_schema
        bind.execute(sa.text(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS " + quote(INDEX)
            + " ON " + quote(schema) + "." + quote(TABLE)
            + " USING gin (lower(url) gin_trgm_ops)"
        ))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name=TABLE, schema=_schema(bind),
                      postgresql_concurrently=True, if_exists=True)
    # La extension pg_trgm se deja: puede servir a otros indices y
    # borrarla no es reversible sin saber quien la usa.
