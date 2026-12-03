"""0150: el indice parcial coincide con el predicado real del job de backfill."""
import importlib.util
import os
import re
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex

from app.models.entities import Document
from app.workers.dramatiq_app import KPI_DEFERRED_KEY

PATH = Path(__file__).parents[1] / "alembic/versions/0150_documents_kpi_deferred_idx.py"
spec = importlib.util.spec_from_file_location("migration_0150", PATH)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def _norm(sql: str) -> str:
    sql = sql.replace("documents.", "")
    return re.sub(r"[\s()]+", "", sql)


def _model_index():
    return next(i for i in Document.__table__.indexes if i.name == migration.INDEX)


def test_job_predicate_compiles_to_the_index_predicate():
    expr = Document.metadata_[KPI_DEFERRED_KEY].as_string().isnot(None)
    compiled = str(expr.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "->>" in compiled and "'kpi_deferred'" in compiled
    assert _norm(compiled) == _norm(migration.WHERE)
    where = _model_index().dialect_options["postgresql"]["where"]
    assert _norm(str(where)) == _norm(migration.WHERE)


def test_model_index_matches_migration():
    index = _model_index()
    assert [c.name for c in index.columns] == migration.COLUMNS == ["tenant_id", "created_at"]
    ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))
    assert "WHERE" in ddl and "kpi_deferred" in ddl


class _Op:
    def __init__(self):
        self.calls = []

    def get_bind(self):
        return self.bind

    def get_context(self):
        @contextmanager
        def block():
            self.calls.append(("autocommit_begin",))
            yield
            self.calls.append(("autocommit_end",))
        return SimpleNamespace(autocommit_block=block)

    def create_index(self, *a, **k):
        self.calls.append(("create", a, k))

    def drop_index(self, *a, **k):
        self.calls.append(("drop", a, k))


def _bind(dialect, invalid=False):
    return SimpleNamespace(
        dialect=SimpleNamespace(name=dialect),
        execute=lambda *a, **k: SimpleNamespace(first=lambda: (1,) if invalid else None),
    )


@pytest.fixture
def fake_op(monkeypatch):
    fake = _Op()
    monkeypatch.setattr(migration, "op", fake)
    return fake


def test_sqlite_is_a_noop(fake_op):
    fake_op.bind = _bind("sqlite")
    migration.upgrade()
    migration.downgrade()
    assert fake_op.calls == []


def test_postgres_creates_concurrently_in_autocommit(fake_op):
    fake_op.bind = _bind("postgresql")
    migration.upgrade()
    kinds = [c[0] for c in fake_op.calls]
    assert kinds == ["autocommit_begin", "create", "autocommit_end"]
    _, args, kwargs = fake_op.calls[1]
    assert args == (migration.INDEX, "documents", ["tenant_id", "created_at"])
    assert kwargs["postgresql_concurrently"] is True and kwargs["if_not_exists"] is True
    assert str(kwargs["postgresql_where"]) == migration.WHERE


def test_postgres_drops_invalid_leftover_first(fake_op):
    fake_op.bind = _bind("postgresql", invalid=True)
    migration.upgrade()
    assert [c[0] for c in fake_op.calls] == ["autocommit_begin", "drop", "create", "autocommit_end"]
    assert fake_op.calls[1][2]["postgresql_concurrently"] is True


def test_postgres_downgrade_drops_concurrently(fake_op):
    fake_op.bind = _bind("postgresql")
    migration.downgrade()
    assert [c[0] for c in fake_op.calls] == ["autocommit_begin", "drop", "autocommit_end"]
    assert fake_op.calls[1][2]["postgresql_concurrently"] is True and fake_op.calls[1][2]["if_exists"] is True


def test_revision_chain_and_id_length():
    assert migration.revision == "0150_documents_kpi_deferred_idx" and len(migration.revision) <= 32
    assert migration.down_revision == "0149_mp_unit_expr_stats"


@pytest.mark.skipif(not os.environ.get("KPI_IDX_TEST_PG_URL"), reason="needs a disposable PostgreSQL")
def test_postgres_plan_uses_the_partial_index_for_the_job_query():
    engine = sa.create_engine(os.environ["KPI_IDX_TEST_PG_URL"])
    schema = "kpi_idx_" + uuid4().hex
    q = Document.metadata_[KPI_DEFERRED_KEY].as_string().isnot(None)
    with engine.connect() as conn:
        conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(sa.text(f'SET search_path TO "{schema}"'))
        conn.execute(sa.text(
            "CREATE TABLE documents (id serial primary key, tenant_id int, created_at timestamptz, metadata json)"))
        conn.execute(sa.text(
            "INSERT INTO documents (tenant_id, created_at, metadata) "
            "SELECT 2, now() - (g || ' s')::interval, CASE WHEN g % 400 = 0 THEN "
            "'{\"kpi_deferred\": {\"attempts\": 0}}'::json ELSE '{\"a\": 1}'::json END "
            "FROM generate_series(1, 20000) g"))
        conn.execute(sa.text(
            f"CREATE INDEX {migration.INDEX} ON documents (tenant_id, created_at) WHERE {migration.WHERE}"))
        conn.execute(sa.text("ANALYZE documents"))
        sql = str(q.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        plan = "\n".join(r[0] for r in conn.execute(sa.text(
            f"EXPLAIN SELECT * FROM documents WHERE tenant_id = 2 AND {sql} ORDER BY created_at LIMIT 50")))
        conn.rollback()
    assert migration.INDEX in plan, plan
