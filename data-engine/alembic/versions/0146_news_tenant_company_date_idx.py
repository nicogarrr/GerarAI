"""Indice del feed de noticias por empresa y fecha.

Revision ID: 0146_news_tenant_company_date_idx
Revises: 0145_thesis_share_links

La ficha y /api/news filtran por tenant + company y ordenan por
(date DESC, id DESC). El indice existente ix_news_events_company_date no
cubre tenant_id ni el id de desempate, asi que NVDA/AAPL leian 7k-14k filas
y hacian top-N sort por peticion. Se construye CONCURRENTLY para no bloquear
la ingesta.
"""

import sqlalchemy as sa

from alembic import op

revision = "0146_news_tenant_company_date_idx"
down_revision = "0145_thesis_share_links"
branch_labels = None
depends_on = None

INDEX = "ix_news_events_tenant_company_date_id"
TABLE = "news_events"
COLUMNS = ["tenant_id", "company_id", sa.text("date DESC"), sa.text("id DESC")]


def _invalid(bind) -> bool:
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
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            if _invalid(bind):
                op.drop_index(
                    INDEX,
                    table_name=TABLE,
                    postgresql_concurrently=True,
                    if_exists=True,
                )
            op.create_index(
                INDEX,
                TABLE,
                COLUMNS,
                postgresql_concurrently=True,
                if_not_exists=True,
            )
        return
    existing = {index["name"] for index in sa.inspect(bind).get_indexes(TABLE)}
    if INDEX not in existing:
        op.create_index(INDEX, TABLE, COLUMNS)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.drop_index(
                INDEX,
                table_name=TABLE,
                postgresql_concurrently=True,
                if_exists=True,
            )
        return
    op.drop_index(INDEX, table_name=TABLE, if_exists=True)
