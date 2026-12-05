"""0155: indice (tenant_id, company_id, updated_at DESC) de financial_facts, creado CONCURRENTLY y solo en PostgreSQL."""

import importlib.util
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex

from app.models.entities import FinancialFact

PATH = Path(__file__).parents[1] / "alembic/versions/0155_facts_tenant_co_upd_idx.py"
spec = importlib.util.spec_from_file_location("migration_0155", PATH)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


class _Op:
    def __init__(self):
        self.calls = []

    def get_bind(self):
        return self.bind

    def get_context(self):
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


def test_model_index_matches_migration():
    index = next(i for i in FinancialFact.__table__.indexes if i.name == migration.INDEX)
    assert [c.name for c in index.columns] == ["tenant_id", "company_id"] and len(index.expressions) == 3
    assert index.dialect_options["postgresql"]["where"] is None
    ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))
    assert "WHERE" not in ddl and "updated_at DESC" in ddl
    assert [str(c) for c in migration.COLUMNS] == ["tenant_id", "company_id", "updated_at DESC"]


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
    assert args == (migration.INDEX, "financial_facts", migration.COLUMNS)
    assert kwargs["postgresql_concurrently"] is True and kwargs["if_not_exists"] is True


def test_postgres_drops_invalid_leftover_first(fake_op):
    fake_op.bind = _bind("postgresql", invalid=True)
    migration.upgrade()
    assert [c[0] for c in fake_op.calls] == ["begin", "drop", "create", "end"]
    assert fake_op.calls[1][2]["postgresql_concurrently"] is True


def test_postgres_downgrade(fake_op):
    fake_op.bind = _bind("postgresql")
    migration.downgrade()
    assert [c[0] for c in fake_op.calls] == ["begin", "drop", "end"]
    assert fake_op.calls[1][2]["if_exists"] is True
    assert fake_op.calls[1][2]["postgresql_concurrently"] is True


def test_invalid_probe_targets_this_index_on_facts():
    seen = {}

    def execute(stmt, params):
        seen.update(params)
        return SimpleNamespace(first=lambda: None)

    assert migration._invalid(SimpleNamespace(execute=execute)) is False
    assert seen == {"tabla": "financial_facts", "nombre": "ix_facts_tenant_company_upd"}


def test_revision_chain_and_id_length():
    assert migration.revision == "0155_facts_tenant_co_upd_idx" and len(migration.revision) <= 32
    assert migration.down_revision == "0154_analyst_consensus_snapshots"
