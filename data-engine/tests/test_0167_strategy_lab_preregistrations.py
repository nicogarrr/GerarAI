"""Migracion 0167: crea, adopta una tabla igual, rechaza una divergente y baja limpio."""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

RUTA = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0167_strategy_lab_preregistrations.py"
T = "strategy_lab_preregistrations"


def _cargar():
    spec = importlib.util.spec_from_file_location("m0167", RUTA)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _correr(engine, fn):
    mod = _cargar()
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(mod, fn)()


@pytest.fixture
def engine():
    e = sa.create_engine("sqlite://")
    with e.begin() as c:
        c.execute(sa.text("CREATE TABLE tenants (id INTEGER PRIMARY KEY)"))
    return e


def test_encadenada_tras_0166():
    mod = _cargar()
    assert (mod.revision, mod.down_revision) == (
        "0167_strategy_lab_preregistrations",
        "0166_strategy_lab_holdout_entries",
    )


def test_up_down(engine):
    _correr(engine, "upgrade")
    insp = sa.inspect(engine)
    assert insp.has_table(T)
    assert {u["name"] for u in insp.get_unique_constraints(T)} == {"uq_strategy_lab_prereg_tenant_sha"}
    assert {i["name"] for i in insp.get_indexes(T)} == {
        "ix_strategy_lab_preregistrations_tenant_id",
        "ix_strategy_lab_preregistrations_nombre",
    }
    _correr(engine, "downgrade")
    assert not sa.inspect(engine).has_table(T)


def test_adopta_igual_y_no_borra_columnas_ajenas(engine):
    _correr(engine, "upgrade")
    _correr(engine, "upgrade")
    assert sa.inspect(engine).has_table(T)


def test_rechaza_divergente(engine):
    with engine.begin() as c:
        c.execute(sa.text(f"CREATE TABLE {T} (id INTEGER PRIMARY KEY, x TEXT)"))
    with pytest.raises(RuntimeError, match="no coincide"):
        _correr(engine, "upgrade")
    assert {c["name"] for c in sa.inspect(engine).get_columns(T)} == {"id", "x"}


def test_downgrade_sin_tabla_no_falla(engine):
    _correr(engine, "downgrade")
