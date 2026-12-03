"""La query REAL de backfill_document_kpis debe casar con el indice parcial 0150."""
import importlib.util
import re
from pathlib import Path

import pytest
from sqlalchemy.dialects import postgresql

import app.workers.dramatiq_app as worker

PATH = Path(__file__).parents[1] / "alembic/versions/0150_documents_kpi_deferred_idx.py"
spec = importlib.util.spec_from_file_location("migration_0150_b", PATH)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def _norm(sql: str) -> str:
    return re.sub(r"[\s()]+", "", sql.replace("documents.", ""))


class _Result:
    def all(self):
        return []


class _CapturingDB:
    def __init__(self, sink):
        self.sink = sink

    def scalars(self, stmt):
        self.sink.append(stmt)
        return _Result()

    def close(self):
        pass


@pytest.fixture
def captured(monkeypatch):
    """Ejecuta el job real con una BD falsa y devuelve el SELECT que emite."""
    def run(depth: int):
        sink: list = []
        monkeypatch.setattr(worker, "kpi_queue_depth", lambda client: depth)
        monkeypatch.setattr(worker, "kpi_queue_max_pending", lambda: 100)
        monkeypatch.setattr(worker, "_redis_client", lambda: object())
        monkeypatch.setattr(worker, "tenant_contexts", lambda: [(2, 1)])
        monkeypatch.setattr(worker, "_session", lambda tenant_id, user_id: _CapturingDB(sink))
        result = worker.backfill_document_kpis.fn()
        assert result["status"] == "ok"
        assert len(sink) == 1
        return sink[0]
    return run


def _driver_sql(stmt) -> str:
    """SQL tal como lo manda psycopg: postcompile renderizado, el resto $n."""
    return str(stmt.compile(dialect=postgresql.psycopg.dialect(), compile_kwargs={"render_postcompile": True}))


@pytest.mark.parametrize("depth", [0, 1])
def test_real_job_query_carries_the_index_predicate_with_a_literal_key(captured, depth):
    sql = _driver_sql(captured(depth))
    assert _norm(migration.WHERE) in _norm(sql)
    # La clave existe como literal, nunca como parametro del driver.
    assert "->> 'kpi_deferred'" in sql
    assert not re.search(r"->>\s*%\(", sql)


def test_flag_expression_renders_literal_key_in_sqlite_too():
    from sqlalchemy.dialects import sqlite

    sql = str(worker._kpi_deferred_flag_text().compile(
        dialect=sqlite.dialect(), compile_kwargs={"render_postcompile": True}))
    assert "kpi_deferred" in sql and "POSTCOMPILE" not in sql
