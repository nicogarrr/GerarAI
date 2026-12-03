"""Guarda de identidad SEC en el atajo de la tesis (review_theses).

Prod 3-dic-2026: review_theses generó tesis de AI (Airtificial, BME) con hechos
de C3.ai (CIK 1577526) porque thesis_evidence_service resolvía el CIK solo por
ticker y escribía hechos y filings sin contrastar la razón social. La guarda es
la MISMA regla que la ingesta completa (#4528, sec_identity_mismatch): sin
identidad probada no se escribe ni hecho ni documento ni filing.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Document, FinancialFact
from app.services.thesis_evidence_service import ThesisEvidenceService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, ticker: str, name: str, *, exchange: str, currency: str = "EUR", cik=None) -> Company:
    company = Company(
        ticker=ticker, name=name, exchange=exchange, currency=currency,
        sector="S", industry="I", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
        cik=cik,
    )
    db.add(company)
    db.commit()
    return company


def _gaap_payload(cik: int, entity: str) -> dict:
    return {
        "cik": cik,
        "entityName": entity,
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {"form": "10-K", "val": 250268000, "start": "2025-05-01",
                             "end": "2026-04-30", "fy": "2026", "fp": "FY", "filed": "2026-06-15"},
                        ]
                    }
                }
            }
        },
    }


def _sec_rows(db: Session, company: Company):
    facts = db.scalar(select(func.count()).select_from(FinancialFact).where(
        FinancialFact.company_id == company.id, FinancialFact.source_type == "SEC"))
    docs = db.scalar(select(func.count()).select_from(Document).where(
        Document.company_id == company.id, Document.source_type == "SEC"))
    return facts, docs


@pytest.mark.parametrize(("ticker", "name", "cik", "entity"), [
    ("AI", "AIRTIFICIAL INTELLIGENCE STRUCTURES SA", 1577526, "C3.ai, Inc."),
    ("PRM", "PRIM, S.A.", 1880319, "Perimeter Solutions, Inc."),
])
def test_foreign_homonym_writes_nothing(db, monkeypatch, ticker, name, cik, entity):
    """El CIK resuelto solo por ticker es de OTRO emisor: ni hecho ni documento."""
    company = _company(db, ticker, name, exchange="BME")
    service = ThesisEvidenceService()
    monkeypatch.setattr(service, "_fetch_company_facts", lambda _cik: _gaap_payload(cik, entity))

    block = service._ingest_fundamentals(db, company, str(cik).zfill(10))

    assert block["status"] == "pending"
    assert block["identity_rejected"] is True
    assert _sec_rows(db, company) == (0, 0)


def test_us_listing_without_cik_ingests_by_ticker(db, monkeypatch):
    """Legítimo: bolsa US, sin cik en ficha; el ticker de EDGAR identifica al emisor."""
    company = _company(db, "ACME", "Acme Corp", exchange="NASDAQ NMS", currency="USD")
    service = ThesisEvidenceService()
    monkeypatch.setattr(service, "_fetch_company_facts", lambda _cik: _gaap_payload(777, "ACME CORP"))

    block = service._ingest_fundamentals(db, company, "0000000777")

    assert block["status"] == "ok"
    assert block["identity_verified"] is True
    facts, docs = _sec_rows(db, company)
    assert facts == 1 and docs == 1
    revenue = db.scalar(select(FinancialFact).where(
        FinancialFact.company_id == company.id, FinancialFact.source_type == "SEC"))
    assert revenue.value == Decimal("250268000")


def test_foreign_listing_with_compatible_name_ingests(db, monkeypatch):
    """Legítimo 20-F: listado no US pero la razón social SEC casa con la ficha."""
    company = _company(db, "BFA", "Banco Alfa, S.A.", exchange="BME")
    service = ThesisEvidenceService()
    monkeypatch.setattr(service, "_fetch_company_facts", lambda _cik: _gaap_payload(888, "BANCO ALFA SA"))

    block = service._ingest_fundamentals(db, company, "0000000888")

    assert block["status"] == "ok"
    assert block["identity_verified"] is True
    assert _sec_rows(db, company) == (1, 1)


def test_fallback_keeps_identity_verdict(db, monkeypatch):
    """El veredicto SEC sobrevive al fallback de fuentes (lo lee collect para filings)."""
    company = _company(db, "AI", "AIRTIFICIAL INTELLIGENCE STRUCTURES SA", exchange="BME")
    monkeypatch.setattr(
        ThesisEvidenceService, "_ingest_fundamentals",
        lambda self, db, c, cik: {"status": "pending", "source": "SEC EDGAR companyfacts",
                                  "detail": "homónimo", "identity_rejected": True},
    )
    monkeypatch.setattr(
        "app.services.fundamentals_fallback.ingest_with_fallback",
        lambda db, c, sec_block: {"status": "ok", "source": "ESEF/CNMV guardado"},
    )
    monkeypatch.setattr(
        "app.services.fundamentals_fallback.fill_bridge_gaps", lambda db, c: []
    )

    block = ThesisEvidenceService()._ingest_fundamentals_with_fallback(db, company, "0001577526")

    assert block["status"] == "ok"  # el fallback oficial sí aporta
    assert block["identity_rejected"] is True  # pero el CIK homónimo queda marcado


def _isolate_collect(service, monkeypatch):
    monkeypatch.setattr(service, "_ingest_market", lambda db, c: {"status": "pending"})
    monkeypatch.setattr(service, "_collect_news", lambda db, c: {"status": "pending"})
    monkeypatch.setattr(service, "_collect_earnings", lambda db, c: {"status": "pending"})
    monkeypatch.setattr(service, "_collect_transcript", lambda db, c: {"status": "pending"})
    monkeypatch.setattr(service, "_ingest_ir", lambda db, c: {"status": "pending"})
    monkeypatch.setattr(service, "_collect_recent_events", lambda db, c, ir: {"status": "pending"})
    monkeypatch.setattr(service, "_collect_external_theses", lambda db, c: {"status": "pending"})
    monkeypatch.setattr(service, "_collect_ownership", lambda db, c: {})


def test_collect_rejects_homonym_for_facts_and_filings(db, monkeypatch):
    """collect: homónimo -> cik pending, filings sin CIK, y nada escrito."""
    company = _company(db, "AI", "AIRTIFICIAL INTELLIGENCE STRUCTURES SA", exchange="BME")
    service = ThesisEvidenceService()
    _isolate_collect(service, monkeypatch)
    monkeypatch.setattr(service, "_fetch_cik", lambda ticker: "0001577526")
    monkeypatch.setattr(service, "_fetch_company_facts", lambda _cik: _gaap_payload(1577526, "C3.ai, Inc."))
    monkeypatch.setattr(
        "app.services.fundamentals_fallback.ingest_with_fallback",
        lambda db, c, sec_block: sec_block,
    )
    monkeypatch.setattr("app.services.fundamentals_fallback.fill_bridge_gaps", lambda db, c: [])
    filings_seen: list[str | None] = []
    monkeypatch.setattr(
        service, "_ingest_filings",
        lambda db, c, cik: filings_seen.append(cik) or {"status": "pending"},
    )

    bundle = service.collect(db, company)

    assert filings_seen == [None]
    assert bundle["sources"]["cik"]["status"] == "pending"
    assert bundle["sources"]["fundamentals"]["identity_rejected"] is True
    assert _sec_rows(db, company) == (0, 0)


def test_collect_without_identity_proof_gates_filings(db, monkeypatch):
    """CIK resuelto por ticker pero companyfacts caído: identidad NO probada,
    fail closed: tampoco entran filings."""
    company = _company(db, "ACME", "Acme Corp", exchange="NASDAQ NMS", currency="USD")
    service = ThesisEvidenceService()
    _isolate_collect(service, monkeypatch)
    monkeypatch.setattr(service, "_fetch_cik", lambda ticker: "0000000777")
    monkeypatch.setattr(
        ThesisEvidenceService, "_ingest_fundamentals",
        lambda self, db, c, cik: {"status": "pending", "source": "SEC EDGAR companyfacts",
                                  "detail": "EDGAR inaccesible ahora mismo."},
    )
    monkeypatch.setattr(
        "app.services.fundamentals_fallback.ingest_with_fallback",
        lambda db, c, sec_block: sec_block,
    )
    monkeypatch.setattr("app.services.fundamentals_fallback.fill_bridge_gaps", lambda db, c: [])
    filings_seen: list[str | None] = []
    monkeypatch.setattr(
        service, "_ingest_filings",
        lambda db, c, cik: filings_seen.append(cik) or {"status": "pending"},
    )

    service.collect(db, company)

    assert filings_seen == [None]


def test_collect_with_card_cik_keeps_filings(db, monkeypatch):
    """El CIK de la ficha ya probó su identidad al escribirse: filings normales."""
    company = _company(db, "ACME", "Acme Corp", exchange="NASDAQ NMS", currency="USD", cik="0000000777")
    service = ThesisEvidenceService()
    _isolate_collect(service, monkeypatch)
    monkeypatch.setattr(
        ThesisEvidenceService, "_ingest_fundamentals",
        lambda self, db, c, cik: {"status": "ok", "source": "SEC EDGAR companyfacts",
                                  "identity_verified": True},
    )
    monkeypatch.setattr(
        "app.services.fundamentals_fallback.ingest_with_fallback",
        lambda db, c, sec_block: sec_block,
    )
    monkeypatch.setattr("app.services.fundamentals_fallback.fill_bridge_gaps", lambda db, c: [])
    filings_seen: list[str | None] = []
    monkeypatch.setattr(
        service, "_ingest_filings",
        lambda db, c, cik: filings_seen.append(cik) or {"status": "ok"},
    )

    service.collect(db, company)

    assert filings_seen == ["0000000777"]


def test_collect_with_verified_ticker_cik_keeps_filings(db, monkeypatch):
    """CIK resuelto por ticker con identidad VERIFICADA: los filings sí entran."""
    company = _company(db, "ACME", "Acme Corp", exchange="NASDAQ NMS", currency="USD")
    service = ThesisEvidenceService()
    _isolate_collect(service, monkeypatch)
    monkeypatch.setattr(service, "_fetch_cik", lambda ticker: "0000000777")
    monkeypatch.setattr(
        ThesisEvidenceService, "_ingest_fundamentals",
        lambda self, db, c, cik: {"status": "ok", "source": "SEC EDGAR companyfacts",
                                  "identity_verified": True},
    )
    monkeypatch.setattr(
        "app.services.fundamentals_fallback.ingest_with_fallback",
        lambda db, c, sec_block: sec_block,
    )
    monkeypatch.setattr("app.services.fundamentals_fallback.fill_bridge_gaps", lambda db, c: [])
    filings_seen: list[str | None] = []
    monkeypatch.setattr(
        service, "_ingest_filings",
        lambda db, c, cik: filings_seen.append(cik) or {"status": "ok"},
    )

    service.collect(db, company)

    assert filings_seen == ["0000000777"]


def test_companyfacts_doc_title_uses_uppercase_ticker(db, monkeypatch):
    """Reserva auditor 3 (#6472): el modelo no normaliza el ticker; el
    documento del camino tesis se titula con el ticker en MAYÚSCULAS para que
    la retirada lo encuentre siempre."""
    company = _company(db, "acme", "Acme Corp", exchange="NASDAQ NMS", currency="USD")
    service = ThesisEvidenceService()
    monkeypatch.setattr(service, "_fetch_company_facts", lambda _cik: _gaap_payload(777, "ACME CORP"))

    block = service._ingest_fundamentals(db, company, "0000000777")

    assert block["status"] == "ok"
    doc = db.scalar(select(Document).where(
        Document.company_id == company.id, Document.source_type == "SEC"))
    assert doc.title == "SEC XBRL companyfacts - ACME"



def test_card_cik_nombre_acortado_mismo_emisor_ingests(db, monkeypatch):
    """El arreglo real (reserva auditor 3, #6442): «BBVA» con su CIK correcto
    y entityName «Banco Bilbao Vizcaya Argentaria, S.A.» es el MISMO emisor;
    sin el atajo la guarda de nombre lo rechazaba y la tesis se quedaba sin
    hechos. La sigla cubre EXACTAMENTE las iniciales de contenido."""
    company = _company(db, "BBVA", "BBVA", exchange="BME", cik="0000842180")
    service = ThesisEvidenceService()
    monkeypatch.setattr(
        service, "_fetch_company_facts",
        lambda _cik: _gaap_payload(842180, "Banco Bilbao Vizcaya Argentaria, S.A."),
    )

    block = service._ingest_fundamentals(db, company, "0000842180")

    assert block["status"] == "ok"
    assert block["identity_verified"] is True
    assert not block.get("identity_rejected")
    assert _sec_rows(db, company) == (1, 1)


def test_card_cik_contaminado_homonimo_rechazado(db, monkeypatch):
    """Fallo reproducido por el auditor sobre la v1 del atajo: ficha PRM/PRIM
    (BME) con cik=0001880319 (el de Perimeter, contaminación previa) y
    entityName «Perimeter Solutions, Inc.». La razón social de la SEC es
    COMPLETAMENTE DISTINTA (ni nombre acortado ni sigla): el atajo no se
    aplica y no se escribe ni hecho ni documento."""
    company = _company(db, "PRM", "PRIM, S.A.", exchange="BME", cik="0001880319")
    service = ThesisEvidenceService()
    monkeypatch.setattr(
        service, "_fetch_company_facts",
        lambda _cik: _gaap_payload(1880319, "Perimeter Solutions, Inc."),
    )

    block = service._ingest_fundamentals(db, company, "0001880319")

    assert block["status"] == "pending"
    assert block["identity_rejected"] is True
    assert _sec_rows(db, company) == (0, 0)


@pytest.mark.parametrize(("ticker", "cik", "entity"), [
    ("AI", "0001577526", "C3.ai, Inc."),  # «ai» es un token de «C3.ai», no su sigla
    ("IT", "0000540826", "Illinois Tool Works Inc."),  # sigla de 2 letras, sobra la W
])
def test_card_cik_sigla_ambigua_rechazada(db, monkeypatch, ticker, cik, entity):
    """Falsos aceptados del NO-FAV del auditor 3: ficha name==ticker con el
    CIK de un homónimo US y una «sigla» que es un token de la razón social
    SEC o una subsecuencia de 2 letras. Un falso aceptado es peor que un
    falso rechazo: el atajo NO se aplica aunque el CIK venga en la ficha."""
    company = _company(db, ticker, ticker, exchange="BME", cik=cik)
    service = ThesisEvidenceService()
    monkeypatch.setattr(
        service, "_fetch_company_facts",
        lambda _cik, e=entity, c=int(cik): _gaap_payload(c, e),
    )

    block = service._ingest_fundamentals(db, company, cik)

    assert block["status"] == "pending"
    assert block["identity_rejected"] is True
    assert _sec_rows(db, company) == (0, 0)


def test_sin_cik_en_ficha_no_hay_atajo_mutante_q2(db, monkeypatch):
    """Fija el mutante Q2 del auditor: quitar la condición company_cik del
    atajo lo dejaba pasar. Ficha «BBVA» SIN cik (el CIK llega resuelto solo
    por ticker, identidad NO probada): la sigla casa perfectamente, pero sin
    CIK contrastado en la ficha NO hay atajo: fail closed.
    """
    company = _company(db, "BBVA", "BBVA", exchange="BME")  # cik=None
    service = ThesisEvidenceService()
    monkeypatch.setattr(
        service, "_fetch_company_facts",
        lambda _cik: _gaap_payload(842180, "Banco Bilbao Vizcaya Argentaria, S.A."),
    )

    block = service._ingest_fundamentals(db, company, "0000842180")

    assert block["status"] == "pending"
    assert block["identity_rejected"] is True
    assert _sec_rows(db, company) == (0, 0)


def test_sigla_por_subsecuencia_ya_no_basta_iag(db, monkeypatch):
    """Regla del NO-FAV: la sigla debe cubrir TODAS las iniciales de
    contenido. «IAG» se salta la C de «International Consolidated Airlines
    Group»: con una ficha name==ticker ya no hay atajo (falso rechazo
    aceptado; la ficha necesita su nombre completo para el contraste)."""
    company = _company(db, "IAG", "IAG", exchange="BME", cik="0001222222")
    service = ThesisEvidenceService()
    monkeypatch.setattr(
        service, "_fetch_company_facts",
        lambda _cik: _gaap_payload(1222222, "International Consolidated Airlines Group, S.A."),
    )

    block = service._ingest_fundamentals(db, company, "0001222222")

    assert block["status"] == "pending"
    assert block["identity_rejected"] is True
    assert _sec_rows(db, company) == (0, 0)


@pytest.mark.parametrize(("ticker", "name", "exchange", "cik", "entity"), [
    ("META", "Meta", "BME", "0001326801", "Meta Platforms, Inc."),
    ("F", "Ford", "XETRA", "0000037996", "Ford Motor Co"),
])
def test_nombre_real_corto_mismo_emisor_ingests(db, monkeypatch, ticker, name, exchange, cik, entity):
    """Reserva medida del auditor 2 sobre v3: una ficha de UNA palabra corta
    cuyo nombre es el PRIMER token de la razón social SEC sí es el mismo
    emisor (Meta/Ford). Rechazarlo dejaba la ficha sin refresco SEC."""
    company = _company(db, ticker, name, exchange=exchange, cik=cik)
    service = ThesisEvidenceService()
    monkeypatch.setattr(
        service, "_fetch_company_facts",
        lambda _cik, e=entity, c=int(cik): _gaap_payload(c, e),
    )

    block = service._ingest_fundamentals(db, company, cik)

    assert block["status"] == "ok"
    assert block["identity_verified"] is True
    assert _sec_rows(db, company) == (1, 1)
