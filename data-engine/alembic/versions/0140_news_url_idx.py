"""Index news_events.url for the dedup lookups.

Revision ID: 0140_news_url_idx
Revises: 0139_market_price_volume_bigint

news_identity.preload_dedup_batch and news_service._is_duplicate filter
news_events by exact url. Production has no index on url: the planner ran a
Parallel Seq Scan over 1.43M rows / 1.7 GB per lookup, and
persist_ticker_news_universe took 5 to 36 minutes per run on 29 Nov 2026.
Built CONCURRENTLY, non-unique (duplicate urls exist across tenants).
"""
import sqlalchemy as sa

from alembic import op

revision = "0140_news_url_idx"
down_revision = "0139_market_price_volume_bigint"
branch_labels = None
depends_on = None

INDEX = "ix_news_events_url"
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
    if bind.dialect.name == "postgresql":
        # PostgreSQL disallows CONCURRENTLY inside a transaction. Alembic's
        # block commits prior work, then runs each DDL in autocommit mode.
        with op.get_context().autocommit_block():
            schema = _schema(bind)
            if _invalid(bind):
                op.drop_index(INDEX, table_name=TABLE, schema=schema,
                              postgresql_concurrently=True, if_exists=True)
            op.create_index(INDEX, TABLE, ["url"], schema=schema,
                            postgresql_concurrently=True, if_not_exists=True)
        return
    existing = {index["name"] for index in sa.inspect(bind).get_indexes(TABLE)}
    if INDEX not in existing:
        op.create_index(INDEX, TABLE, ["url"])


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.drop_index(INDEX, table_name=TABLE, schema=_schema(bind),
                          postgresql_concurrently=True, if_exists=True)
        return
    op.drop_index(INDEX, table_name=TABLE, if_exists=True)
