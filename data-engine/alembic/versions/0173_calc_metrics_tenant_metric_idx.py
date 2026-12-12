"""Indice (tenant_id, metric) sin filtrar en calculated_metrics.

Revision ID: 0173_calc_metrics_tenant_metric_idx
Revises: 0172_news_dedup_key

Causa (A22 rendimiento, produccion main-753d707d 2026-12-12): la
busqueda universal resolvia los nombres de metrica calculada con
``SELECT DISTINCT metric ... WHERE to_tsvector(metric) @@ tsquery``,
evaluando el tsvector fila a fila sobre 2,69 M filas / 2,9 GB:
37,7 s de consulta y 40,5 s de POST /api/search en el log de
latencias agregadas; la repeticion en caliente aun costo 8,9 s.
financial_facts ya evitaba ese barrido con un recorrido perezoso
(una sonda por metrica sobre ix_facts_tenant_metric, 0122), pero
calculated_metrics quedo fuera porque su unico indice
(tenant_id, metric) es parcial (status='ok' AND value IS NOT NULL,
0119) y la busqueda no filtra por status: un nombre presente solo
en filas no-ok sigue siendo candidato.

Este indice completo permite el mismo recorrido sin cambiar el
conjunto de nombres devuelto. Se crea CONCURRENTLY (autocommit,
como 0140/0171/0172): sin bloqueo de escrituras.

Deploy: el carril de ensayo Alembic (reh-rapido.sh) es fail-closed
ante migraciones nuevas; necesita ensayo manual/marcador
reh-approved como el de 0171/0172.
"""

import sqlalchemy as sa

from alembic import op

revision = "0173_calc_metrics_tenant_metric_idx"
down_revision = "0172_news_dedup_key"
branch_labels = None
depends_on = None

INDEX = "ix_calc_metrics_tenant_metric"
TABLE = "calculated_metrics"


def _schema(bind) -> str:
    return bind.execute(sa.text(
        "SELECT n.nspname FROM pg_class t "
        "JOIN pg_namespace n ON n.oid=t.relnamespace "
        "WHERE t.oid=cast(:table_name AS regclass)"
    ), {"table_name": TABLE}).scalar_one()


def _invalid(bind) -> bool:
    return bool(bind.execute(sa.text(
        "SELECT 1 FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid "
        "WHERE i.indrelid=cast(:table_name AS regclass) "
        "AND idx.relname=:index_name AND NOT i.indisvalid"
    ), {"table_name": TABLE, "index_name": INDEX}).first())


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            schema = _schema(bind)
            if _invalid(bind):
                op.drop_index(INDEX, table_name=TABLE, schema=schema,
                              postgresql_concurrently=True, if_exists=True)
            op.create_index(INDEX, TABLE, ["tenant_id", "metric"],
                            schema=schema, postgresql_concurrently=True,
                            if_not_exists=True)
        return
    existing = {index["name"] for index in sa.inspect(bind).get_indexes(TABLE)}
    if INDEX not in existing:
        op.create_index(INDEX, TABLE, ["tenant_id", "metric"])


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.drop_index(INDEX, table_name=TABLE, schema=_schema(bind),
                          postgresql_concurrently=True, if_exists=True)
    else:
        op.drop_index(INDEX, table_name=TABLE, if_exists=True)
