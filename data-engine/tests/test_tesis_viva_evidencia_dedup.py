"""Tesis viva: el aviso de invalidacion lleva su prueba y no se duplica.

El mismo hecho anual seguia cumpliendo el criterio tras el cooldown de un
dia y generaba un aviso nuevo cada dia con la misma prueba, sin enlace a la
fuente. La huella se ancla a la evidencia y metadata.source_url lleva al
documento del que salio la cifra.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import (
    AlertRule,
    Base,
    Document,
    FinancialFact,
    ResearchAlert,
)
from app.services.alert_rule_service import AlertRuleService
from app.services.thesis_invalidation_rules import evidence_identity, sync_thesis_rules
from tests.test_thesis_invalidation_rules import _company, _thesis


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _fact(db, company, *, year=2025, value="0.06"):
    document = Document(
        company_id=company.id,
        title="10-K 2025",
        source_type="sec",
        source_url="https://www.sec.gov/Archives/edgar/data/1/0001/pool-20251231.htm",
    )
    db.add(document)
    db.flush()
    fact = FinancialFact(
        company_id=company.id,
        metric="roic",
        value=Decimal(value),
        unit="decimal",
        period=f"FY{year}",
        fiscal_year=year,
        source_id=document.id,
        source_type="sec",
        is_reported=True,
        accession_number="0000000001-26-000001",
        filed=date(2026, 2, 20),
    )
    db.add(fact)
    db.commit()
    return fact


def test_evidence_identity_anchors_to_the_proof():
    assert evidence_identity({"financial_fact_id": 7}) == "financial_fact_id:7"
    assert evidence_identity({"market_price_id": 3}) == "market_price_id:3"
    assert evidence_identity({"date": "2026-12-11"}) == "close:2026-12-11"
    assert evidence_identity({"status": "missing"}) is None


def test_same_fact_does_not_realert_after_cooldown(db):
    company = _company(db)
    _fact(db, company)
    _thesis(
        db,
        company,
        rules=[{"metric": "metrica:roic", "operator": "<", "threshold": 0.08}],
    )
    sync_thesis_rules(db, company)
    db.commit()

    results = AlertRuleService().evaluate_all(db)
    assert results[0]["status"] == "triggered"
    alerts = db.scalars(select(ResearchAlert)).all()
    assert len(alerts) == 1
    # La prueba exacta viaja con el aviso.
    assert alerts[0].metadata_["source_url"].startswith("https://www.sec.gov/")
    observation = alerts[0].metadata_["observation"]
    assert observation["period"] == "FY2025"
    assert observation["accession_number"] == "0000000001-26-000001"
    assert "periodo FY2025" in alerts[0].message

    # Pasado el cooldown, el mismo hecho no es un suceso nuevo.
    rule = db.scalar(select(AlertRule))
    rule.last_triggered_at = datetime.now(UTC) - timedelta(
        seconds=rule.cooldown_seconds + 5
    )
    db.commit()
    AlertRuleService().evaluate_all(db)
    assert db.query(ResearchAlert).count() == 1

    # La decision del usuario sobre esa prueba es terminal: cerrada la
    # alerta, el mismo hecho no la reabre ni la re-entrega al dia siguiente.
    alert = db.scalar(select(ResearchAlert))
    alert.status = "resolved"
    rule.last_triggered_at = datetime.now(UTC) - timedelta(
        seconds=rule.cooldown_seconds + 5
    )
    db.commit()
    AlertRuleService().evaluate_all(db)
    assert db.query(ResearchAlert).count() == 1
    assert db.scalar(select(ResearchAlert)).status == "resolved"

    # Una prueba nueva (otro ejercicio) si genera aviso nuevo.
    _fact(db, company, year=2026, value="0.05")
    rule.last_triggered_at = datetime.now(UTC) - timedelta(
        seconds=rule.cooldown_seconds + 5
    )
    db.commit()
    AlertRuleService().evaluate_all(db)
    assert db.query(ResearchAlert).count() == 2
