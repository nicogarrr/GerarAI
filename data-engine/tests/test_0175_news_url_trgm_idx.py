"""0175: indice trigram GIN sobre lower(news_events.url).

La dedup por URL normalizada (news_identity) busca
``lower(url) LIKE '%host/path%'``: sin trigram el plan es escaneo
paralelo de toda la tabla por tanda (carga 2026-12-12). La migracion
es no-op en sqlite (sin pg_trgm) y en Postgres crea extension +
indice CONCURRENTLY con recuperacion de INVALID, como 0140/0171.
"""
import importlib.util
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex

PATH = Path(__file__).parents[1] / "alembic/versions/0175_news_url_trgm_idx.py"
spec = importlib.util.spec_from_file_location("migration_0175", PATH)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def _run(conn, action):
    context = MigrationContext.configure(conn)
    with context.begin_transaction():
        with Operations.context(context):
            action()


def test_sqlite_upgrade_downgrade_are_declared_noop():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        metadata = sa.MetaData()
        table = sa.Table(
            "news_events", metadata,
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("url", sa.String(1000)),
        )
        metadata.create_all(conn)
        conn.execute(table.insert(), [{"id": 1, "url": "https://x.test/a"}])
        conn.commit()
        _run(conn, migration.upgrade)
        _run(conn, migration.upgrade)
        assert migration.INDEX not in {
            i["name"] for i in sa.inspect(conn).get_indexes("news_events")
        }
        _run(conn, migration.downgrade)
        assert conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one() == 1
        conn.commit()
    engine.dispose()


def test_pg_upgrade_creates_extension_and_concurrent_trgm_index(monkeypatch):
    bind = SimpleNamespace(
        dialect=SimpleNamespace(
            name="postgresql",
            identifier_preparer=SimpleNamespace(quote_schema=lambda s: f'"{s}"'),
        ),
        execute=Mock(),
    )
    entered = []

    @contextmanager
    def block():
        entered.append("enter")
        yield
        entered.append("exit")

    operations = SimpleNamespace(
        get_bind=lambda: bind,
        get_context=lambda: SimpleNamespace(autocommit_block=block),
        drop_index=Mock(),
    )
    monkeypatch.setattr(migration, "op", operations)
    monkeypatch.setattr(migration, "_invalid", lambda bind: True)
    monkeypatch.setattr(migration, "_schema", lambda bind: "public")
    migration.upgrade()
    sql = [str(call.args[0]) for call in bind.execute.call_args_list]
    assert any("CREATE EXTENSION IF NOT EXISTS pg_trgm" in s for s in sql)
    assert any(
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS" in s
        and "USING gin (lower(url) gin_trgm_ops)" in s
        for s in sql
    )
    operations.drop_index.assert_called_once_with(
        migration.INDEX, table_name="news_events", schema="public",
        postgresql_concurrently=True, if_exists=True,
    )
    assert entered == ["enter", "exit"]


def test_orm_index_matches_migration_ddl():
    from app.models import NewsEvent

    index = next(i for i in NewsEvent.__table__.indexes if i.name == migration.INDEX)
    assert not index.unique
    ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))
    assert "USING gin (lower(url) gin_trgm_ops)" in ddl
