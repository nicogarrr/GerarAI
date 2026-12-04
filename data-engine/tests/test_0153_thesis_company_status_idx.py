"""0153: indice (company_id, status) de thesis_versions, creado CONCURRENTLY y solo en PostgreSQL."""
import importlib.util
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex

from app.models.entities import ThesisVersion

PATH = Path(__file__).parents[1] / "alembic/versions/0153_thesis_company_status_idx.py"
spec = importlib.util.spec_from_file_location("migration_0153", PATH)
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
    index = next(i for i in ThesisVersion.__table__.indexes if i.name == migration.INDEX)
    assert [c.name for c in index.columns] == migration.COLUMNS == ["company_id", "status"]
    assert index.dialect_options["postgresql"]["where"] is None
    assert "WHERE" not in str(CreateIndex(index).compile(dialect=postgresql.dialect()))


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
    assert args == (migration.INDEX, "thesis_versions", ["company_id", "status"])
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


def test_invalid_probe_targets_this_index_on_documents():
    seen = {}

    def execute(stmt, params):
        seen.update(params)
        return SimpleNamespace(first=lambda: None)

    assert migration._invalid(SimpleNamespace(execute=execute)) is False
    assert seen == {"tabla": "thesis_versions", "nombre": "ix_thesis_versions_company_status"}


def test_revision_chain_and_id_length():
    assert migration.revision == "0153_thesis_company_status_idx" and len(migration.revision) <= 32
    assert migration.down_revision == "0152_docs_tenant_company_idx"
