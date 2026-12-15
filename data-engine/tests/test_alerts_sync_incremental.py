"""CPU worker-alerts: la pasada de 5 min no re-escanea la sincronizacion
de reglas de tesis si ninguna entrada (tesis/watchlist/posiciones/reglas)
cambio. Medido en prod 2026-12-15: evaluate_alert_rules 283-4.668 ms por
tenant y pasada (18 tenants), con el re-escaneo completo en cada una.
"""
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import AlertRule, Base, Company, ThesisVersion, WatchItem
from app.services.alert_rule_service import AlertRuleService
from app.services.thesis_invalidation_rules import RULE_TYPE, sync_all_thesis_rules


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker="POOL"):
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        sector="Industrials", industry="Distribution", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _thesis(db, company, version=1):
    thesis = ThesisVersion(
        company_id=company.id, version=version, status="final",
        thesis_markdown="# Tesis", executive_summary="Resumen", rating="watch",
        current_price=Decimal("300"), expected_value=Decimal("400"),
        invalidation_criteria=["texto libre"],
        invalidation_rules=[{"metric": "precio", "operator": "<", "threshold": 250}],
    )
    db.add(thesis)
    db.commit()
    return thesis


def test_incremental_sync_skips_unchanged_inputs(db):
    company = _company(db)
    _thesis(db, company)

    assert sync_all_thesis_rules(db, incremental=True) is True
    db.commit()
    rules = db.scalars(select(AlertRule).where(AlertRule.rule_type == RULE_TYPE)).all()
    assert len(rules) == 1 and rules[0].active

    # Sin cambios de entrada: no hay re-escaneo.
    assert sync_all_thesis_rules(db, incremental=True) is False

    # Una entrada nueva (watchlist) invalida la huella.
    db.add(WatchItem(symbol="POOL"))
    db.commit()
    assert sync_all_thesis_rules(db, incremental=True) is True
    db.commit()
    assert sync_all_thesis_rules(db, incremental=True) is False


def test_incremental_sync_detects_new_thesis_version(db):
    company = _company(db)
    _thesis(db, company, version=1)
    assert sync_all_thesis_rules(db, incremental=True) is True
    db.commit()
    assert sync_all_thesis_rules(db, incremental=True) is False

    _thesis(db, company, version=2)
    assert sync_all_thesis_rules(db, incremental=True) is True


def test_direct_sync_always_runs(db):
    company = _company(db)
    _thesis(db, company)
    assert sync_all_thesis_rules(db) is True
    db.commit()
    assert sync_all_thesis_rules(db) is True


def test_evaluate_all_still_evaluates_when_sync_is_skipped(db):
    company = _company(db)
    _thesis(db, company)
    first = AlertRuleService().evaluate_all(db)
    second = AlertRuleService().evaluate_all(db)
    assert len(first) == len(second) == 1
    assert second[0]["rule_id"] == first[0]["rule_id"]
