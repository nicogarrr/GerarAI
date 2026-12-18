"""Coherencia snapshot/indice (auditoria sesion real 14-dic-2026).

- Una tesis publicada propia anterior a un borrador nuevo es la vista
  publicada: el borrador no la tapa («Tesis sin publicar» y margen
  indicativo en casi todo el indice).
- «Capas 100/100» no convive con sector sin dato ni con tesis sin publicar.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    CalculatedMetric,
    Claim,
    Company,
    Document,
    FinancialFact,
    FundamentalModelVersion,
    ThesisVersion,
)
from app.services.company_snapshot_service import CompanySnapshotService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, sector="Tech", industry="Software - Application") -> Company:
    company = Company(
        ticker="TEST", name="Test Co", exchange="NASDAQ", currency="USD",
        sector=sector, industry=industry, company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _complete(db: Session, company: Company, thesis_status: str = "published") -> None:
    db.add(Document(company_id=company.id, title="10-K", source_type="sec"))
    db.add(FinancialFact(company_id=company.id, metric="revenue", value=Decimal("100"), period="FY2025"))
    db.add(ThesisVersion(
        company_id=company.id, version=1, status=thesis_status, tenant_id="tenant-test",
        thesis_markdown="# T", executive_summary="publicada",
    ))
    db.add(FundamentalModelVersion(
        company_id=company.id, version=1, engine_version="e1", algorithm_version="a1",
        framework_key="growth", horizon_years=5, status="ok",
        input_fingerprint="f" + str(company.id), forecast_fingerprint="ff" + str(company.id),
        market_snapshot_fingerprint="mf" + str(company.id), valuation_snapshot_fingerprint="vf" + str(company.id),
    ))
    db.add(CalculatedMetric(company_id=company.id, metric="growth", value=Decimal("0.1"), period="FY2025", formula="x"))
    db.add(Claim(company_id=company.id, statement="crece", status="verified"))
    db.commit()


def test_own_published_thesis_wins_over_newer_draft(db: Session):
    company = _company(db)
    _complete(db, company)
    db.add(ThesisVersion(
        company_id=company.id, version=2, status="draft", tenant_id="tenant-test",
        thesis_markdown="# borrador", executive_summary="borrador nuevo",
    ))
    db.commit()
    snapshot = CompanySnapshotService().build(db, company)
    assert snapshot.latest_thesis.status == "published"
    assert snapshot.latest_thesis.version == 1
    # El lote del indice (build_many) aplica la misma regla.
    batch = CompanySnapshotService().build_many(db, [company])
    assert batch[company.id].latest_thesis.status == "published"
    assert batch[company.id].latest_thesis.version == 1


def test_layers_not_100_without_classification(db: Session):
    company = _company(db, sector=None, industry=None)
    _complete(db, company)
    assert company.sector == company.industry == "Unknown"
    snapshot = CompanySnapshotService().build(db, company)
    assert snapshot.research_health.score <= 89
    assert snapshot.research_health.status == "incomplete"


def test_layers_not_100_with_unpublished_thesis(db: Session):
    company = _company(db)
    _complete(db, company, thesis_status="draft")
    snapshot = CompanySnapshotService().build(db, company)
    assert snapshot.latest_thesis.status == "draft"
    assert snapshot.research_health.score <= 89
    assert snapshot.research_health.status == "incomplete"


def test_layers_remain_complete_with_one_known_classification(db: Session):
    company = _company(db, sector="Tech", industry="Unknown")
    _complete(db, company)
    snapshot = CompanySnapshotService().build(db, company)
    assert snapshot.research_health.score == 100
    assert snapshot.research_health.status == "healthy"
