"""0151: el indice parcial coincide con el predicado real del NOT IN del donante."""
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex

from app.models.entities import Document
from app.services.shared_public_fundamentals import (
    PRIVATE_DOCUMENT_SOURCE_TYPES,
    _private_document_ids_subquery,
)

PATH = Path(__file__).parents[1] / "alembic/versions/0151_documents_private_idx.py"
spec = importlib.util.spec_from_file_location("migration_0151", PATH)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def _norm(sql: str) -> str:
    return sql.replace("documents.", "").replace("(", "").replace(")", "").replace(" ", "")


def _compiled():
    return str(_private_document_ids_subquery().compile(
        dialect=postgresql.dialect(), compile_kwargs={"render_postcompile": True}))


def _model_index():
    return next(i for i in Document.__table__.indexes if i.name == migration.INDEX)


def test_private_types_match_the_code_set():
    assert set(migration.PRIVATE_TYPES) == set(PRIVATE_DOCUMENT_SOURCE_TYPES)
    assert list(migration.PRIVATE_TYPES) == sorted(migration.PRIVATE_TYPES)


def test_query_uses_literals_not_bind_params():
    sql = _compiled()
    assert "%(" not in sql and "POSTCOMPILE" not in sql
    for t in PRIVATE_DOCUMENT_SOURCE_TYPES:
        assert f"'{t}'" in sql
    # literales en el SQL con el estado por defecto (psycopg3 envia $n si no)
    plain = str(_private_document_ids_subquery().compile(dialect=postgresql.dialect()))
    assert "POSTCOMPILE" in plain  # expanding: se expande al ejecutar, con literal_execute


def test_query_predicate_implies_index_predicate():
    sql = _compiled()
    arm_tombstone = "retention_tombstoned_at IS NOT NULL"
    arm_types = migration.WHERE.split(" OR ", 1)[1]
    assert arm_tombstone in sql and arm_tombstone in migration.WHERE
    assert _norm(arm_types) in _norm(sql)


def test_model_index_matches_migration():
    index = _model_index()
    assert [c.name for c in index.columns] == migration.COLUMNS == ["id"]
    where = str(index.dialect_options["postgresql"]["where"])
    assert where == migration.WHERE
    assert "WHERE" in str(CreateIndex(index).compile(dialect=postgresql.dialect()))


class _Op:
    def __init__(self):
        self.calls = []

    def get_bind(self):
        return self.bind

    def get_context(self):
        from contextlib import contextmanager

        @contextmanager
        def block():
            self.calls.append(("begin",))
            yield
            self.calls.append(("end",))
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


def test_postgres_creates_concurrently(fake_op):
    fake_op.bind = _bind("postgresql")
    migration.upgrade()
    assert [c[0] for c in fake_op.calls] == ["begin", "create", "end"]
    _, args, kwargs = fake_op.calls[1]
    assert args == (migration.INDEX, "documents", ["id"])
    assert kwargs["postgresql_concurrently"] is True and kwargs["if_not_exists"] is True
    assert str(kwargs["postgresql_where"]) == migration.WHERE


def test_postgres_drops_invalid_leftover_first(fake_op):
    fake_op.bind = _bind("postgresql", invalid=True)
    migration.upgrade()
    assert [c[0] for c in fake_op.calls] == ["begin", "drop", "create", "end"]


def test_postgres_downgrade(fake_op):
    fake_op.bind = _bind("postgresql")
    migration.downgrade()
    assert [c[0] for c in fake_op.calls] == ["begin", "drop", "end"]
    assert fake_op.calls[1][2]["if_exists"] is True


def test_revision_chain_and_id_length():
    assert migration.revision == "0151_documents_private_idx" and len(migration.revision) <= 32
    assert migration.down_revision == "0150_documents_kpi_deferred_idx"


@pytest.mark.skipif(not os.environ.get("PRIV_IDX_TEST_PG_URL"), reason="needs a disposable PostgreSQL")
def test_postgres_plan_uses_the_partial_index_and_keeps_results():
    engine = sa.create_engine(os.environ["PRIV_IDX_TEST_PG_URL"])
    schema = "priv_idx_" + uuid4().hex
    sub = _private_document_ids_subquery()
    ff = sa.table("ff", sa.column("id"), sa.column("source_id"))
    stmt = sa.select(ff.c.id).where(~ff.c.source_id.in_(sub)).order_by(ff.c.id)
    with engine.connect() as conn:
        conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
        conn.execute(sa.text(f'SET search_path TO "{schema}"'))
        conn.execute(sa.text(
            "CREATE TABLE documents (id serial primary key, source_type varchar(80), "
            "retention_tombstoned_at timestamptz)"))
        conn.execute(sa.text("CREATE TABLE ff (id serial primary key, source_id int)"))
        conn.execute(sa.text(
            "INSERT INTO documents (source_type, retention_tombstoned_at) SELECT "
            "CASE WHEN g % 500 = 0 THEN 'Manual' ELSE 'SEC' END, "
            "CASE WHEN g % 777 = 0 THEN now() END FROM generate_series(1, 30000) g"))
        conn.execute(sa.text("INSERT INTO ff (source_id) SELECT g FROM generate_series(1, 2000) g"))
        before = [r[0] for r in conn.execute(stmt)]
        conn.execute(sa.text(f"CREATE INDEX {migration.INDEX} ON documents (id) WHERE {migration.WHERE}"))
        conn.execute(sa.text("ANALYZE documents"))
        after = [r[0] for r in conn.execute(stmt)]
        sql = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"render_postcompile": True,
                                                                              "literal_binds": True}))
        plan = "\n".join(r[0] for r in conn.execute(sa.text("EXPLAIN " + sql)))
        conn.rollback()
    assert before == after and len(before) < 2000
    assert migration.INDEX in plan, plan
