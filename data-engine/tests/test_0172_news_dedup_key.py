"""0172: columna dedup_key + unico parcial (tenant_id, dedup_key).

Round-trip SQLite real: upgrade idempotente, el unico frena la misma
clave en el mismo tenant, NULL y otro tenant no colisionan, y el
downgrade retira indice y columna sin perder filas.
"""
import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = Path(__file__).parents[1] / "alembic/versions/0172_news_dedup_key.py"
spec = importlib.util.spec_from_file_location("migration_0172", PATH)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def run(conn, action):
    context = MigrationContext.configure(conn)
    with context.begin_transaction():
        with Operations.context(context):
            action()


@pytest.fixture
def connection():
    engine = sa.create_engine("sqlite:///:memory:")
    conn = engine.connect()
    metadata = sa.MetaData()
    table = sa.Table(
        "news_events", metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer),
        sa.Column("url", sa.String(1000)),
    )
    metadata.create_all(conn)
    conn.execute(table.insert(), [
        {"id": 1, "tenant_id": 1, "url": "https://x.test/a"},
        {"id": 2, "tenant_id": 1, "url": "https://x.test/a?utm=1"},
    ])
    conn.commit()
    try:
        yield conn, table
    finally:
        conn.close()
        engine.dispose()


def test_upgrade_reentrada_unico_parcial_y_downgrade(connection):
    conn, table = connection
    run(conn, migration.upgrade)
    run(conn, migration.upgrade)  # reentrada sin error
    indexes = {row["name"]: row for row in sa.inspect(conn).get_indexes("news_events")}
    assert indexes[migration.INDEX]["column_names"] == ["tenant_id", "dedup_key"]
    assert indexes[migration.INDEX]["unique"]

    conn.exec_driver_sql("UPDATE news_events SET dedup_key=? WHERE id=1", ("u:x.test/a",))
    conn.commit()
    # Misma clave, mismo tenant: frenado por el indice.
    with pytest.raises(sa.exc.IntegrityError):
        conn.exec_driver_sql("UPDATE news_events SET dedup_key=? WHERE id=2", ("u:x.test/a",))
    conn.rollback()
    # Otro tenant con la misma clave y filas NULL: sin colision.
    conn.execute(table.insert(), [
        {"id": 3, "tenant_id": 2, "url": "https://x.test/a"},
        {"id": 4, "tenant_id": 1, "url": None},
    ])
    conn.exec_driver_sql("UPDATE news_events SET dedup_key=? WHERE id=3", ("u:x.test/a",))
    conn.commit()
    assert conn.execute(sa.select(sa.func.count()).select_from(table)).scalar() == 4

    run(conn, migration.downgrade)
    assert migration.INDEX not in {i["name"] for i in sa.inspect(conn).get_indexes("news_events")}
    assert "dedup_key" not in {c["name"] for c in sa.inspect(conn).get_columns("news_events")}
    assert conn.execute(sa.select(sa.func.count()).select_from(table)).scalar() == 4
