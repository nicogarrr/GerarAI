"""ThesisService.by_version: una versión concreta de la tesis de un ticker."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, ThesisVersion
from app.services.thesis_service import ThesisService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _company(db: Session) -> Company:
    company = Company(
        ticker="KO", name="KO Co", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _thesis(db, company, version, status="draft"):
    t = ThesisVersion(company_id=company.id, version=version, status=status,
                      thesis_markdown="# t", executive_summary="r")
    db.add(t)
    db.commit()
    return t


def test_by_version_devuelve_la_version_pedida(db):
    company = _company(db)
    _thesis(db, company, 1)
    t2 = _thesis(db, company, 2, status="published")
    svc = ThesisService()
    assert svc.by_version(db, "KO", 2).id == t2.id
    assert svc.by_version(db, "KO", 1).version == 1


def test_by_version_version_inexistente_devuelve_none(db):
    company = _company(db)
    _thesis(db, company, 1)
    assert ThesisService().by_version(db, "KO", 99) is None


def test_by_version_ticker_desconocido_devuelve_none(db):
    assert ThesisService().by_version(db, "NOPE", 1) is None


def test_latest_ticker_desconocido_devuelve_none(db):
    assert ThesisService().latest(db, "NOPE") is None
