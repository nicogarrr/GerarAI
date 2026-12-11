"""Indice (tenant_id, metric, company_id, fiscal_year DESC, created_at DESC)
en financial_facts para las ventanas ultimo-hecho del funnel y de Joyas.

Revision ID: 0171_facts_latest_window_idx
Revises: 0170_cripto_paper_trades

Causa (incidente 2026-12-11 16:12-16:22 CET, 92x 503; diagnostico en
workspace/fixwork/a11-ronda-vivo/motor/DIAGNOSTICO.md §2 y §5): dos
ejecuciones identicas de la ventana ultimo-hecho por (empresa, metrica)
tardaron 43,1 s y 39,4 s barriendo financial_facts (27,5 M filas). La
consulta es _latest_fcf_and_shares (propicks_gems_service.py, Joyas
ocultas): row_number() OVER (PARTITION BY company_id, metric ORDER BY
fiscal_year DESC, created_at DESC) con metric IN ('free_cash_flow',
'shares_diluted') + tenant. Ningun indice cubre ese orden:
ix_facts_tenant_metric es solo (tenant_id, metric) e
ix_financial_facts_company_metric_year es (company_id, metric,
fiscal_year) sin tenant ni created_at, asi que Postgres ordena el slice
entero de cada metrica en cada corrida.

El mismo indice sirve a _annual_fact_rows (propicks_funnel_service.py:
PARTITION BY (company_id, fiscal_year) ORDER BY created_at DESC con una
sola metrica) y acota el sort de _facts_by_company (screener_service.py:
PARTITION BY (company_id, metric) ORDER BY fiscal_year DESC, id DESC;
el desempate por id, no por created_at, puede dejar un sort pequeno
dentro de cada grupo (empresa, metrica, ejercicio)).

Sin cambios de datos ni de resultados: solo un indice, ninguna consulta
cambia de texto; la semantica PIT (fiscal_year / created_at) la siguen
decidiendo las consultas. Los empates exactos en (fiscal_year,
created_at) ya no tenian desempate declarado: el planificador puede
resolverlos en orden de indice, igual de valido que el orden arbitrario
anterior.

Tamano estimado en prod: ~60 B/fila x 27,5 M filas ~= 1,5-2 GB (estimado,
no medido). CREATE INDEX CONCURRENTLY dentro de autocommit_block, como
0138/0155: no bloquea escrituras; en sqlite se crea con el mismo orden
(guard por inspector).
"""

import sqlalchemy as sa

from alembic import op

revision = "0171_facts_latest_window_idx"
down_revision = "0170_cripto_paper_trades"
branch_labels = None
depends_on = None

INDEX = "ix_facts_tenant_metric_company_fy_created"
TABLE = "financial_facts"
COLUMNS = ["tenant_id", "metric", "company_id", sa.text("fiscal_year DESC"), sa.text("created_at DESC")]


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
    if bind.dialect.name == "postgresql":
        # PostgreSQL disallows CONCURRENTLY inside a transaction. Alembic's
        # block commits prior work, then runs each DDL in autocommit mode.
        with op.get_context().autocommit_block():
            schema = _schema(bind)
            if _invalid(bind):
                op.drop_index(INDEX, table_name=TABLE, schema=schema,
                              postgresql_concurrently=True, if_exists=True)
            op.create_index(INDEX, TABLE, COLUMNS, schema=schema,
                            postgresql_concurrently=True, if_not_exists=True)
        return
    existing = {index["name"] for index in sa.inspect(bind).get_indexes(TABLE)}
    if INDEX not in existing:
        op.create_index(INDEX, TABLE, COLUMNS)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.drop_index(INDEX, table_name=TABLE, schema=_schema(bind),
                          postgresql_concurrently=True, if_exists=True)
        return
    op.drop_index(INDEX, table_name=TABLE, if_exists=True)
