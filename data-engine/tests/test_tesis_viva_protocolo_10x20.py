"""Protocolo tesis viva 10 empresas x 20 eventos: ensayo determinista.

Avance sin cuota LLM del protocolo de A21 (tesis-viva.md §4): el
clasificador de relacion es determinista salvo la rama uncertain (Jev
best-effort; sin clave cae a uncertain y nunca fabrica confirmacion), asi
que el recorrido documento -> afirmacion -> cambio -> cita exacta se puede
ensayar de extremo a extremo en codigo.

Esto es un ENSAYO con documentos sinteticos etiquetados como tal, no el
protocolo real: el universo con tesis publicada real, documentos SEC/IR
por accession/URL exacta, peso cotejado contra Cartera, comprension 4/5
en <1 min y entrega externa exigen sesion y cuota (domingo 13). Criterios
que si se verifican aqui, por evento: cita exacta = frase del documento,
source_url presente, cero duplicados al reescanear el mismo documento, y
veredicto correcto (confirmado / debilitado / sin conclusion explicita).
"""
import re
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Claim,
    ClaimEvidence,
    Company,
    Document,
    DocumentChunk,
    ResearchAlert,
    ThesisChange,
)
from app.services.claim_intelligence_service import ClaimIntelligenceService

# 10 empresas de ensayo x 2 eventos historicos sinteticos: el primero
# confirma el supuesto (misma frase), el segundo lo debilita (cifra
# incompatible) en 8 y deja sin conclusion en 2 (frase relacionada sin
# similitud suficiente: nunca confirmacion inferida).
COMPANIES = [
    ("POOL", "Services revenue growth will reach 12 percent next year"),
    ("MSFT", "Cloud revenue growth will reach 20 percent next year"),
    ("AAPL", "Services margin will stay above 70 percent next year"),
    ("AMZN", "Advertising revenue growth will reach 18 percent next year"),
    ("GOOG", "Search revenue growth will reach 10 percent next year"),
    ("META", "Advertising margin will stay above 35 percent next year"),
    ("NVDA", "Data center revenue growth will reach 40 percent next year"),
    ("COST", "Membership revenue growth will reach 8 percent next year"),
    ("HD", "Contractor revenue growth will reach 6 percent next year"),
    ("V", "Payments revenue growth will reach 11 percent next year"),
]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _document(db, company, *, title, url, sentence):
    document = Document(
        company_id=company.id, title=title, source_type="sec_filing",
        source_url=url,
    )
    db.add(document)
    db.flush()
    db.add(DocumentChunk(document_id=document.id, chunk_index=0, text=sentence))
    db.commit()
    return document


def test_protocolo_10x20_cita_exacta_y_cero_duplicados(db):
    service = ClaimIntelligenceService()
    events = 0
    for index, (ticker, statement) in enumerate(COMPANIES):
        company = Company(
            ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
            sector="Test", industry="Test", company_type="holding",
            valuation_model="unassigned", special_sources=[], special_risks=[],
            factor_tags=[],
        )
        db.add(company)
        db.flush()
        claim = Claim(
            company_id=company.id, statement=statement,
            confidence=Decimal("0.6"), materiality_score=7,
        )
        db.add(claim)
        db.commit()

        # Evento 1 (resultado): la frase exacta del supuesto.
        confirm_sentence = statement + "."
        doc1 = _document(
            db, company, title=f"{ticker} 10-K ensayo",
            url=f"https://www.sec.gov/Archives/edgar/data/{index}/0001/{ticker.lower()}-10k.htm",
            sentence=confirm_sentence,
        )
        result = service.scan_document(db, doc1)
        events += 1
        assert result["applied"] == 1, (ticker, result)
        db.refresh(claim)
        assert claim.status == "supported", ticker
        evidence = db.scalars(
            select(ClaimEvidence).where(ClaimEvidence.claim_id == claim.id)
        ).all()
        assert len(evidence) == 1
        assert evidence[0].quote == confirm_sentence  # cita exacta
        assert evidence[0].source_url == doc1.source_url
        changes = db.scalars(
            select(ThesisChange).where(ThesisChange.company_id == company.id)
        ).all()
        assert [c.change_type for c in changes] == ["claim_supported"]
        # Confirmar no interrumpe: sin aviso.
        assert db.query(ResearchAlert).filter_by(company_id=company.id).count() == 0

        # Reescanear el mismo documento: cero duplicados.
        service.scan_document(db, doc1)
        assert db.query(ClaimEvidence).filter_by(claim_id=claim.id).count() == 1
        assert db.query(ThesisChange).filter_by(company_id=company.id).count() == 1

        # Evento 2 (comunicado): cifra incompatible (debilita) o frase
        # relacionada sin conclusion suficiente en las 2 ultimas.
        if index < 8:
            weak_sentence = re.sub(r"\d+", "2", statement, count=1) + "."
            expected_status = "contradicted"
            expected_change = "claim_contradiction"
        else:
            weak_sentence = (
                "Management discussed revenue and margin trends with "
                "customers during the quarter."
            )
            expected_status = None  # sin conclusion: no se aplica nada
            expected_change = None
        doc2 = _document(
            db, company, title=f"{ticker} 8-K ensayo",
            url=f"https://www.sec.gov/Archives/edgar/data/{index}/0002/{ticker.lower()}-8k.htm",
            sentence=weak_sentence,
        )
        service.scan_document(db, doc2)
        events += 1
        db.refresh(claim)
        if expected_status is not None:
            assert claim.status == expected_status, (ticker, weak_sentence)
            types = [
                c.change_type for c in db.scalars(
                    select(ThesisChange).where(ThesisChange.company_id == company.id)
                ).all()
            ]
            assert expected_change in types, (ticker, types)
            weak_evidence = db.scalars(
                select(ClaimEvidence).where(
                    ClaimEvidence.claim_id == claim.id,
                    ClaimEvidence.evidence_type == "contradicts",
                )
            ).all()
            assert len(weak_evidence) == 1
            assert weak_evidence[0].quote == weak_sentence
            assert weak_evidence[0].source_url == doc2.source_url
            # Reescaneo: cero duplicados tambien al debilitar.
            service.scan_document(db, doc2)
            assert db.query(ClaimEvidence).filter_by(claim_id=claim.id).count() == 2
        else:
            # Sin conclusion explicita: el supuesto no se confirma ni se
            # debilita por inferencia; sigue como estaba.
            assert claim.status == "supported", ticker
            assert db.query(ClaimEvidence).filter_by(claim_id=claim.id).count() == 1

    assert events == 20
