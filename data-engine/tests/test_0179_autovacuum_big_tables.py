"""0179: autovacuum por tabla en tablas grandes (A24-6).

No-op declarado en sqlite; en Postgres emite ALTER TABLE SET/RESET de
reloptions para las cuatro tablas medidas con bloat en produccion.
"""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = (
    Path(__file__).parents[1]
    / "alembic/versions/0179_autovacuum_big_tables.py"
)
spec = importlib.util.spec_from_file_location("migration_0179", PATH)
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
        _run(conn, migration.upgrade)
        _run(conn, migration.downgrade)
        conn.commit()
    engine.dispose()


def test_pg_upgrade_sets_reloptions_per_table(monkeypatch):
    executed = []
    bind = SimpleNamespace(
        dialect=SimpleNamespace(name="postgresql"),
        execute=lambda stmt: executed.append(str(stmt)),
    )
    monkeypatch.setattr(migration.op, "get_bind", lambda: bind)
    migration.upgrade()
    assert len(executed) == len(migration.TABLES)
    for table, sql in zip(migration.TABLES, executed):
        assert sql.startswith(f"ALTER TABLE {table} SET (")
        assert "autovacuum_vacuum_scale_factor = 0.02" in sql
        assert "autovacuum_analyze_scale_factor = 0.01" in sql
    executed.clear()
    migration.downgrade()
    assert len(executed) == len(migration.TABLES)
    for table, sql in zip(migration.TABLES, executed):
        assert sql.startswith(f"ALTER TABLE {table} RESET (")
