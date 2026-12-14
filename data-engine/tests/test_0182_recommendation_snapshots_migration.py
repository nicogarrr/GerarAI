"""0182: foto diaria de recomendaciones, con downgrade que protege el historico.

La tabla es evidencia permanente («que dijimos»): revertir la aplicacion no
debe borrarla si ya hay filas. Sin filas, el downgrade limpia la tabla.
"""
import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = (
    Path(__file__).parents[1]
    / "alembic/versions/0182_recommendation_snapshots.py"
)
spec = importlib.util.spec_from_file_location("migration_0182", PATH)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def _run(conn, action):
    context = MigrationContext.configure(conn)
    with context.begin_transaction():
        with Operations.context(context):
            action()


def _engine_with_parents():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE tenants (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("CREATE TABLE companies (id INTEGER PRIMARY KEY)"))
    return engine


def test_upgrade_crea_tabla_y_downgrade_vacio_la_retira():
    engine = _engine_with_parents()
    with engine.connect() as conn:
        _run(conn, migration.upgrade)
        conn.commit()
        assert "recommendation_snapshots" in sa.inspect(conn).get_table_names()
        # Idempotente si init_db ya la creo en una BD local.
        _run(conn, migration.upgrade)
        conn.commit()
        _run(conn, migration.downgrade)
        conn.commit()
        assert "recommendation_snapshots" not in sa.inspect(conn).get_table_names()
    engine.dispose()


def test_downgrade_se_niega_con_historico():
    engine = _engine_with_parents()
    with engine.connect() as conn:
        _run(conn, migration.upgrade)
        conn.commit()
        conn.execute(
            sa.text(
                "INSERT INTO recommendation_snapshots "
                "(tenant_id, created_at, updated_at, company_id, ticker, "
                "snapshot_date, origin, verdict, confidence, score_components, "
                "confidence_blocks_present, engine_version, horizons, outcome, "
                "counts_toward_hit_rate, revision, revisions, price_fingerprint) "
                "VALUES (1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1, 'ACME', "
                "'2026-12-14', 'watchlist', 'vigilar', 0.5, '{}', '[]', 'v1', "
                "'[]', 'too_early', 0, 1, '[]', 'huella')"
            )
        )
        conn.commit()
        with pytest.raises(RuntimeError, match="histórico"):
            _run(conn, migration.downgrade)
        conn.rollback()
        assert "recommendation_snapshots" in sa.inspect(conn).get_table_names()
    engine.dispose()
