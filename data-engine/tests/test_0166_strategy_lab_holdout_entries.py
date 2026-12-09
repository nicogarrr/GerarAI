"""Migracion 0166: crea la tabla, adopta una igual, rechaza una divergente y no borra lo adoptado."""
import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.models.entities import Base

RUTA = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0166_strategy_lab_holdout_entries.py"


def _cargar():
    spec = importlib.util.spec_from_file_location("m0166", RUTA)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _correr(engine, fn):
    mod = _cargar()
    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mod, fn)()


@pytest.fixture
def engine():
    e = sa.create_engine("sqlite://")
    with e.begin() as c:
        c.execute(sa.text("CREATE TABLE tenants (id INTEGER PRIMARY KEY)"))
    return e


def test_encadenada_tras_0165():
    mod = _cargar()
    assert (mod.revision, mod.down_revision) == ("0166_strategy_lab_holdout_entries", "0165_market_bars")


def test_up_down(engine):
    _correr(engine, "upgrade")
    insp = sa.inspect(engine)
    assert insp.has_table("strategy_lab_holdout_entries")
    assert {u["name"] for u in insp.get_unique_constraints("strategy_lab_holdout_entries")} == {
        "uq_strategy_lab_holdout_tenant_huella", "uq_strategy_lab_holdout_tenant_orden"}
    _correr(engine, "downgrade")
    assert not sa.inspect(engine).has_table("strategy_lab_holdout_entries")
    _correr(engine, "downgrade")  # idempotente


def test_coincide_con_el_modelo(engine):
    _correr(engine, "upgrade")
    modelo = Base.metadata.tables["strategy_lab_holdout_entries"]
    assert {c["name"] for c in sa.inspect(engine).get_columns("strategy_lab_holdout_entries")} == {
        c.name for c in modelo.columns}


def test_adopta_tabla_igual(engine):
    Base.metadata.tables["strategy_lab_holdout_entries"].create(engine)
    _correr(engine, "upgrade")
    assert sa.inspect(engine).has_table("strategy_lab_holdout_entries")


def test_rechaza_tabla_divergente(engine):
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE strategy_lab_holdout_entries (id INTEGER PRIMARY KEY, x TEXT)"))
    with pytest.raises(RuntimeError, match="no coincide"):
        _correr(engine, "upgrade")
