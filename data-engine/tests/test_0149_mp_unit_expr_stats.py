"""0149: estadisticas extendidas de la unidad de cotizacion (solo PG; sqlite no-op)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0149_mp_unit_expr_stats.py"


@pytest.fixture()
def mig():
    spec = importlib.util.spec_from_file_location("mig0149", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Bind:
    def __init__(self, name):
        self.dialect = type("D", (), {"name": name})()


def _run(mig, monkeypatch, dialect, fn):
    executed = []
    monkeypatch.setattr(mig.op, "get_bind", lambda: _Bind(dialect))
    monkeypatch.setattr(mig.op, "execute", lambda stmt: executed.append(str(stmt)))
    getattr(mig, fn)()
    return executed


def test_revision_chain(mig):
    assert mig.revision == "0149_mp_unit_expr_stats"
    assert mig.down_revision == "0148_thesis_investor_follows"


def test_upgrade_postgres_creates_expression_stats_then_analyzes(mig, monkeypatch):
    executed = _run(mig, monkeypatch, "postgresql", "upgrade")
    assert executed == [
        "CREATE STATISTICS IF NOT EXISTS st_market_prices_unit_company "
        "ON (upper(trim(coalesce(quote_currency, '')))), company_id FROM market_prices",
        "ANALYZE market_prices",
    ]


def test_downgrade_postgres_drops_stats(mig, monkeypatch):
    executed = _run(mig, monkeypatch, "postgresql", "downgrade")
    assert executed == ["DROP STATISTICS IF EXISTS st_market_prices_unit_company", "ANALYZE market_prices"]


@pytest.mark.parametrize("fn", ["upgrade", "downgrade"])
def test_sqlite_is_noop(mig, monkeypatch, fn):
    assert _run(mig, monkeypatch, "sqlite", fn) == []
