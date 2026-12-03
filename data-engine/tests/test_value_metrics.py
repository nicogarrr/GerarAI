"""Cobertura propia del scorecard (app/services/value_metrics.py).

Cada caso apunta a una regla del README 3.1: union cartera+watchlist sin
duplicar, quantity <> 0 (cortos cuentan), match de ticker sin distincion de
mayusculas, solo tesis published del MISMO tenant, y decision completa =
valor esperado + margen + catalizadores + invalidacion (texto o reglas).
"""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Portfolio,
    Position,
    Tenant,
    ThesisVersion,
    WatchItem,
)
from app.services import value_metrics as vm

_CO = (
    "INSERT INTO companies (ticker, name, exchange, currency, sector, industry, company_type,"
    " valuation_model, special_sources, special_risks, factor_tags, created_at, updated_at)"
    " VALUES ('{t}','{t}','NASDAQ','USD','Tech','Software','operating','standard_dcf',"
    "'[]','[]','[]','2026-11-09 00:00:00','2026-11-09 00:00:00')"
)


@pytest.fixture
def engine():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with eng.connect() as conn:
        for t in ("AAPL", "MSFT", "PLTR", "NVDA"):
            conn.execute(text(_CO.format(t=t)))
        conn.commit()
    with Session(eng) as db:
        db.add_all([Tenant(external_id=f"t{i}", name=f"t{i}") for i in range(1, 4)])
        db.commit()
    yield eng
    eng.dispose()


def _db(engine):
    return Session(engine)


def _portfolio(db, tenant_id, name="Main"):
    p = Portfolio(tenant_id=tenant_id, name=name)
    db.add(p)
    db.flush()
    return p


def _position(db, tenant_id, portfolio_id, company_id, quantity):
    pos = Position(
        tenant_id=tenant_id,
        portfolio_id=portfolio_id,
        company_id=company_id,
        quantity=quantity,
    )
    db.add(pos)
    db.flush()
    return pos


def _thesis(db, tenant_id, company_id, status="published", version=1, **kw):
    defaults = dict(
        thesis_markdown="md",
        executive_summary="sum",
        expected_value=120,
        margin_of_safety=0.2,
        catalysts=[{"event": "q4"}],
        invalidation_criteria=["cae la tesis si..."],
    )
    defaults.update(kw)
    t = ThesisVersion(tenant_id=tenant_id, company_id=company_id, status=status, version=version, **defaults)
    db.add(t)
    db.flush()
    return t


def test_empty_holdings_reports_zeros(engine):
    with _db(engine) as db:
        assert vm.tenant_coverage(db, 1) == vm.TenantCoverage(0, 0, 0)


def test_portfolio_and_watchlist_union_counts_company_once(engine):
    with _db(engine) as db:
        p = _portfolio(db, 1)
        _position(db, 1, p.id, 1, 3)  # AAPL en cartera...
        db.add(WatchItem(tenant_id=1, symbol="AAPL"))  # ...y en watchlist: cuenta una vez
        db.add(WatchItem(tenant_id=1, symbol="msft"))  # match sin mayusculas
        db.flush()
        assert vm.tenant_coverage(db, 1).holdings_total == 2


def test_zero_quantity_excluded_but_short_counts(engine):
    with _db(engine) as db:
        p = _portfolio(db, 1)
        _position(db, 1, p.id, 1, 0)  # cerrada: no cuenta
        _position(db, 1, p.id, 2, -5)  # corto: si cuenta (README: quantity <> 0)
        db.flush()
        cov = vm.tenant_coverage(db, 1)
        assert cov.holdings_total == 1


def test_only_published_thesis_of_same_tenant_counts(engine):
    with _db(engine) as db:
        p = _portfolio(db, 1)
        _position(db, 1, p.id, 1, 1)
        _position(db, 1, p.id, 2, 1)
        _position(db, 1, p.id, 3, 1)
        _thesis(db, 1, 1, status="published")
        _thesis(db, 1, 2, status="final")  # pendiente de aprobacion: no cuenta
        _thesis(db, 2, 3, status="published")  # de OTRO tenant: no cuenta
        db.flush()
        cov = vm.tenant_coverage(db, 1)
        assert (cov.holdings_total, cov.holdings_with_published_thesis) == (3, 1)


def test_decision_complete_requires_all_four_pillars(engine):
    with _db(engine) as db:
        p = _portfolio(db, 1)
        for cid in (1, 2, 3, 4):
            _position(db, 1, p.id, cid, 1)
        _thesis(db, 1, 1, expected_value=None)  # sin valor esperado
        _thesis(db, 1, 2, margin_of_safety=None)  # sin margen
        _thesis(db, 1, 3, catalysts=[])  # sin catalizadores
        _thesis(db, 1, 4, invalidation_criteria=None, invalidation_rules=None)  # sin invalidacion
        db.flush()
        cov = vm.tenant_coverage(db, 1)
        assert cov.holdings_with_published_thesis == 4
        assert cov.holdings_with_decision_fields == 0


def test_structured_invalidation_rules_alone_complete_decision(engine):
    with _db(engine) as db:
        p = _portfolio(db, 1)
        _position(db, 1, p.id, 1, 1)
        _thesis(
            db,
            1,
            1,
            invalidation_criteria=None,
            invalidation_rules=[{"metric": "rev", "operator": "<", "threshold": 1}],
        )
        db.flush()
        assert vm.tenant_coverage(db, 1).holdings_with_decision_fields == 1


def test_full_decision_counts(engine):
    with _db(engine) as db:
        p = _portfolio(db, 1)
        _position(db, 1, p.id, 1, 1)
        _thesis(db, 1, 1)
        db.flush()
        cov = vm.tenant_coverage(db, 1)
        assert cov == vm.TenantCoverage(1, 1, 1)


def test_tenant_isolation_on_both_sources(engine):
    """Posicion y watchlist de OTRO tenant no entran: mutante sin filtro tenant."""
    with _db(engine) as db:
        p2 = _portfolio(db, 2)
        _position(db, 2, p2.id, 1, 3)  # AAPL en cartera del tenant 2
        db.add(WatchItem(tenant_id=2, symbol="MSFT"))  # MSFT en watchlist del tenant 2
        db.flush()
        assert vm.tenant_coverage(db, 1) == vm.TenantCoverage(0, 0, 0)


def test_counts_companies_not_versions_and_decision_uses_latest_published(engine):
    """2 published de la misma empresa: contadores <= holdings_total.

    La decision se evalua sobre la published mas reciente (v2 incompleta
    tapa a v1 completa).
    """
    with _db(engine) as db:
        p = _portfolio(db, 1)
        _position(db, 1, p.id, 1, 1)
        _thesis(db, 1, 1, version=1)  # completa
        _thesis(db, 1, 1, version=2, catalysts=[])  # mas reciente, incompleta
        db.flush()
        cov = vm.tenant_coverage(db, 1)
        assert cov == vm.TenantCoverage(1, 1, 0)
        assert cov.holdings_with_published_thesis <= cov.holdings_total
        assert cov.holdings_with_decision_fields <= cov.holdings_with_published_thesis


def test_latest_published_complete_counts_decision(engine):
    with _db(engine) as db:
        p = _portfolio(db, 1)
        _position(db, 1, p.id, 1, 1)
        _thesis(db, 1, 1, version=1, catalysts=[])  # vieja incompleta
        _thesis(db, 1, 1, version=2)  # reciente completa
        db.flush()
        assert vm.tenant_coverage(db, 1).holdings_with_decision_fields == 1


def test_cli_requires_tenant_id(capsys):
    assert vm.main(["prog"]) == 2
    assert "TENANT_ID" in capsys.readouterr().err


def test_cli_happy_path_prints_json(engine, monkeypatch, capsys):
    import sys
    import types

    fake = types.ModuleType("app.core.database")
    fake.SessionLocal = lambda: _db(engine)
    monkeypatch.setitem(sys.modules, "app.core.database", fake)
    with _db(engine) as db:
        p = _portfolio(db, 1)
        _position(db, 1, p.id, 1, 1)
        _thesis(db, 1, 1)
        db.commit()
    assert vm.main(["prog", "1"]) == 0
    out = capsys.readouterr().out
    assert '"holdings_total": 1' in out
    assert '"holdings_with_published_thesis": 1' in out
    assert '"holdings_with_decision_fields": 1' in out
