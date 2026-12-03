"""La retirada de homónimos cubre también los documentos del camino de tesis.

Prod 3-dic-2026: review_theses escribió «SEC XBRL companyfacts - AI» (C3.ai,
CIK 0001577526) en 16 tenants sobre la ficha AI homónima. La retirada
(_retire_foreign_sec_data, a la que delega también la auditoría de
tracked_financial_refresh) solo tocaba «SEC XBRL facts - T» (camino
refresh/sec) y esos 336 hechos sobrevivían. Ambos documentos nacen de
resolver el ticker pelado contra EDGAR: se retiran los dos, siempre por
delete_financial_facts (las correcciones humanas aprobadas sobreviven).
Tests sintéticos.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, Document, FinancialFact
from app.services.financial_ingestion_service import FinancialIngestionService

FOREIGN_CIK = "0001577526"


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, *, cik=FOREIGN_CIK):
    row = Company(
        ticker="XYZ", name="Alfa Industrias, S.A.", exchange="BME", currency="EUR",
        sector="S", industry="I", company_type="general", valuation_model="unassigned",
        special_sources=[], special_risks=[], factor_tags=[], cik=cik,
    )
    db.add(row)
    db.commit()
    return row


def _doc_with_facts(db, company, title, *, source_type="SEC", n_facts=1):
    doc = Document(company_id=company.id, title=title, source_type=source_type)
    db.add(doc)
    db.commit()
    for i in range(n_facts):
        db.add(FinancialFact(
            company_id=company.id, source_id=doc.id, metric=f"m{i}", period="2025:FY",
            value=Decimal("1"), unit="USD", source_type=source_type,
        ))
    db.commit()
    return doc


def _facts(db, company, source_type):
    return list(db.scalars(select(FinancialFact).where(
        FinancialFact.company_id == company.id, FinancialFact.source_type == source_type)))


def _retire(db, company):
    FinancialIngestionService()._retire_foreign_sec_data(db, company, "XYZ", FOREIGN_CIK)


def test_retire_cubre_documento_companyfacts_del_camino_tesis(db):
    company = _company(db)
    _doc_with_facts(db, company, "SEC XBRL companyfacts - XYZ", n_facts=3)
    _retire(db, company)
    assert _facts(db, company, "SEC") == []
    # El CIK de la ficha era el del homónimo: se limpia.
    assert company.cik is None


def test_retire_cubre_ambos_documentos_sec(db):
    company = _company(db)
    _doc_with_facts(db, company, "SEC XBRL facts - XYZ")
    _doc_with_facts(db, company, "SEC XBRL companyfacts - XYZ", n_facts=2)
    _retire(db, company)
    assert _facts(db, company, "SEC") == []


def test_retire_no_toca_otras_fuentes_ni_otros_documentos_sec(db):
    company = _company(db)
    _doc_with_facts(db, company, "SEC XBRL companyfacts - XYZ")
    _doc_with_facts(db, company, "10-K anual 2025 - XYZ", n_facts=2)
    _doc_with_facts(db, company, "ESEF XBRL facts - XYZ", source_type="ESEF")
    _retire(db, company)
    restantes = _facts(db, company, "SEC")
    assert len(restantes) == 2  # solo los del 10-K
    assert _facts(db, company, "ESEF") != []


def test_retire_sin_cik_de_homonimo_no_toca_el_cik(db):
    company = _company(db, cik="0000000001")  # CIK propio, no el del homónimo
    _doc_with_facts(db, company, "SEC XBRL companyfacts - XYZ")
    _retire(db, company)
    assert company.cik == "0000000001"
    assert _facts(db, company, "SEC") == []
