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
    import json

    payload = json.loads(out)
    # Contrato plano de #6430: sin anidar tras anadir --universe
    assert set(payload) == {
        "holdings_total",
        "holdings_with_published_thesis",
        "holdings_with_decision_fields",
    }


# ------------------------- universe_metrics -------------------------


def test_universe_counts_global_theses_and_companies(engine):
    with _db(engine) as db:
        _thesis(db, 1, 1, status="published")
        _thesis(db, 2, 1, status="published", version=2)  # global: misma empresa, otra tenant
        _thesis(db, 1, 2, status="final")
        _thesis(db, 1, 3, status="draft")
        db.flush()
        u = vm.universe_metrics(db)
        assert u.companies == 4
        assert u.published_theses == 2
        assert u.companies_with_published_thesis == 1
        assert u.final_theses_pending == 1
        assert u.companies_with_final_thesis_pending == 1


def test_universe_decision_real_uses_latest_published_per_company(engine):
    with _db(engine) as db:
        _thesis(db, 1, 1, version=1)  # completa
        _thesis(db, 1, 1, version=2, catalysts=[])  # reciente incompleta
        _thesis(db, 1, 2)  # completa
        _thesis(db, 1, 3, status="final")  # final no entra
        db.flush()
        assert vm.universe_metrics(db).companies_with_decision_fields_real == 1


def test_universe_claims_and_source_quality(engine):
    from app.models.entities import Claim

    with _db(engine) as db:
        db.add(Claim(tenant_id=1, company_id=1, statement="a", source_quality="primary"))
        db.add(Claim(tenant_id=1, company_id=1, statement="b", source_quality="filing"))
        db.add(Claim(tenant_id=1, company_id=1, statement="c", source_quality="unknown"))
        db.flush()
        u = vm.universe_metrics(db)
        assert u.claims == 3
        assert u.claims_with_source_quality_known == 2


def test_universe_claims_with_evidence_counts_distinct_claims(engine):
    from app.models.entities import Claim, ClaimEvidence

    with _db(engine) as db:
        c1 = Claim(tenant_id=1, company_id=1, statement="a")
        c2 = Claim(tenant_id=1, company_id=1, statement="b")
        db.add_all([c1, c2])
        db.flush()
        # Dos evidencias del MISMO claim: cuenta una vez (distinct)
        db.add(ClaimEvidence(tenant_id=1, claim_id=c1.id, summary="e1", source_url="https://sec.gov/1"))
        db.add(ClaimEvidence(tenant_id=1, claim_id=c1.id, summary="e2", source_url="https://sec.gov/2"))
        db.flush()
        # Evidencia en OTRO tenant: el universo es GLOBAL, tambien cuenta
        c3 = Claim(tenant_id=2, company_id=2, statement="c")
        db.add(c3)
        db.flush()
        db.add(ClaimEvidence(tenant_id=2, claim_id=c3.id, summary="e3", source_url="https://sec.gov/3"))
        db.flush()
        u = vm.universe_metrics(db)
        assert u.claims == 3
        assert u.claims_with_evidence == 2


def test_universe_alerts_delivered_in_window_only(engine):
    from datetime import UTC, datetime, timedelta

    from app.models.entities import AlertDelivery

    now = datetime(2026, 12, 3, tzinfo=UTC)
    with _db(engine) as db:
        for i, (status, days) in enumerate(
            [
                ("delivered", 1),
                ("delivered", 2),
                ("delivered", 40),
                ("failed", 1),
                ("delivered", 29),  # borde interior
                ("delivered", 30),  # borde exacto: la ventana es inclusiva (>=)
                ("delivered", 31),  # borde exterior
            ]
        ):
            db.add(
                AlertDelivery(
                    tenant_id=1,
                    alert_id=100 + i,
                    channel="email",
                    status=status,
                    created_at=now - timedelta(days=days),
                    updated_at=now - timedelta(days=days),
                )
            )
        db.flush()
        u = vm.universe_metrics(db, now=now)
        # 1, 2, 29 y 30 (borde inclusivo) dentro; 31 y 40 fuera; failed no cuenta
        assert u.alerts_delivered_30d == 4


def test_universe_positions_watch_and_track_record(engine):
    from datetime import UTC, datetime

    from app.models.thesis_realized_return import ThesisRealizedReturn

    with _db(engine) as db:
        p = _portfolio(db, 1)
        _position(db, 1, p.id, 1, 3)
        _position(db, 1, p.id, 2, 0)
        _position(db, 1, p.id, 3, -5)  # corto: quantity <> 0 cuenta
        db.add(WatchItem(tenant_id=1, symbol="AAPL"))
        db.add(WatchItem(tenant_id=2, symbol="MSFT"))
        t1 = _thesis(db, 1, 1, status="published")
        _thesis(db, 1, 2, status="published")
        t3 = _thesis(db, 1, 3, status="final")
        db.add(
            ThesisRealizedReturn(
                tenant_id=1,
                company_id=1,
                ticker="AAPL",
                thesis_version_id=t1.id,
                thesis_published_at=datetime(2026, 11, 1, tzinfo=UTC),
            )
        )
        # Fila de track record sobre una FINAL: no cuenta (mutante sin filtro published)
        db.add(
            ThesisRealizedReturn(
                tenant_id=1,
                company_id=3,
                ticker="PLTR",
                thesis_version_id=t3.id,
                thesis_published_at=datetime(2026, 11, 1, tzinfo=UTC),
            )
        )
        # La MISMA tesis published con fila en dos tenants cuenta una vez (distinct)
        db.add(
            ThesisRealizedReturn(
                tenant_id=2,
                company_id=1,
                ticker="AAPL",
                thesis_version_id=t1.id,
                thesis_published_at=datetime(2026, 11, 1, tzinfo=UTC),
            )
        )
        db.flush()
        u = vm.universe_metrics(db)
        assert u.open_positions == 2  # larga + corta; la cerrada no
        assert u.watch_items == 2
        # track record solo de la published con fila (la final no cuenta)
        assert u.published_theses_with_track_record == 1


def test_cli_universe_flag_prints_both_blocks(engine, monkeypatch, capsys):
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
    assert vm.main(["prog", "1", "--universe"]) == 0
    out = capsys.readouterr().out
    assert '"tenant"' in out and '"universe"' in out
    assert '"companies_with_decision_fields_real": 1' in out
