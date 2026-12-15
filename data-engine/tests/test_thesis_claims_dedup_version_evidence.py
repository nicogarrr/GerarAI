"""ASTS v52-v75: mismo resumen, 100 afirmaciones = 5 datos x 20 versiones,
evidencia sin cita ni fecha.

Tres reglas:
1. La huella de versionado es por contenido (sin ids ni updated_at):
   re-ingerir lo mismo no versiona; y sin force, contenido visible
   idéntico no crea versión aunque la huella cambie.
2. ``GET /api/memory/claims?ticker=`` devuelve las afirmaciones vivas
   (última versión + manuales) deduplicadas, no las de todas las versiones.
3. Evidencia núcleo solo con cita exacta + fecha del documento; el resto
   sale marcado sin verificar y fuera del núcleo, con la fecha real.
"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.api.routes.memory import list_claims
from app.models.entities import (
    Base,
    Claim,
    ClaimEvidence,
    Company,
    Document,
    FinancialFact,
    Tenant,
    ThesisVersion,
)
from app.services import research_cache as rc
from app.services.thesis_service import ThesisService
from tests.test_thesis_generate_branch_gaps import VALUATION_OK, _company, _service


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.add(Tenant(id=1, external_id="t1", name="T1", status="active", metadata_={}))
        session.commit()
        yield session


def test_huella_por_contenido_reingerir_lo_mismo_no_cambia(db):
    company = _company(db, "ASTS")
    db.add_all(
        [
            Document(
                tenant_id=1, company_id=company.id, title="10-K ASTS",
                source_type="sec_filing", source_url="https://example.test/10k",
                checksum="abc123",
                published_at=datetime(2026, 2, 1, tzinfo=UTC),
            ),
            FinancialFact(
                tenant_id=1, company_id=company.id, metric="revenue",
                value=Decimal("100"), unit="USD", period="FY2025",
                source_type="sec_filing",
            ),
        ]
    )
    db.commit()
    first = rc.material_fingerprint(db, company, prompt_version="p", language="es")
    # Re-ingesta: filas nuevas, mismo contenido (otro id, otro updated_at).
    db.add_all(
        [
            Document(
                tenant_id=1, company_id=company.id, title="10-K ASTS",
                source_type="sec_filing", source_url="https://example.test/10k",
                checksum="abc123",
                published_at=datetime(2026, 2, 1, tzinfo=UTC),
            ),
            FinancialFact(
                tenant_id=1, company_id=company.id, metric="revenue",
                value=Decimal("100"), unit="USD", period="FY2025",
                source_type="sec_filing",
            ),
        ]
    )
    db.commit()
    assert rc.material_fingerprint(db, company, prompt_version="p", language="es") == first
    # Contenido distinto sí cambia la huella.
    db.add(
        FinancialFact(
            tenant_id=1, company_id=company.id, metric="revenue",
            value=Decimal("120"), unit="USD", period="FY2025",
            source_type="sec_filing",
        )
    )
    db.commit()
    assert rc.material_fingerprint(db, company, prompt_version="p", language="es") != first


def test_sin_cambio_de_contenido_no_se_crea_version(db, monkeypatch):
    company = _company(db, "POOL")
    service = _service(monkeypatch, VALUATION_OK)
    first = service._generate_atomic(
        db, "POOL", force_new_version=True, stored_evidence_only=True
    )
    # Evidencia nueva que no cambia resumen/valores/afirmaciones: la huella
    # cambia, pero el contenido visible es el mismo y no se versiona.
    db.add(
        Document(
            tenant_id=1, company_id=company.id, title="Nota sin impacto",
            source_type="news", checksum="nueva-nota",
        )
    )
    db.commit()
    again = service._generate_atomic(db, "POOL", stored_evidence_only=True)
    assert again.id == first.id
    assert db.scalar(select(func.count()).select_from(ThesisVersion)) == 1
    # El force explícito sigue versionando (decisión humana).
    forced = service._generate_atomic(
        db, "POOL", force_new_version=True, stored_evidence_only=True
    )
    assert forced.version == first.version + 1


def _thesis(db, company, version):
    thesis = ThesisVersion(
        tenant_id=1, company_id=company.id, version=version, status="final",
        thesis_markdown="# tesis", executive_summary="resumen",
    )
    db.add(thesis)
    db.commit()
    return thesis


def _claim(db, company, thesis, statement):
    claim = Claim(
        tenant_id=1, company_id=company.id,
        thesis_version_id=thesis.id if thesis else None,
        statement=statement, claim_type="revenue", status="supported",
        confidence=Decimal("0.90"), materiality_score=8,
        source_quality="official", created_by="thesis_generation",
    )
    db.add(claim)
    db.commit()
    return claim


def test_claims_de_la_ficha_solo_vivas_y_deduplicadas(db):
    company = _company(db, "ASTS")
    statements = [f"Dato {i} de ASTS." for i in range(5)]
    for version in (52, 75):
        thesis = _thesis(db, company, version)
        for statement in statements:
            _claim(db, company, thesis, statement)
    # Manual duplicada de una viva: tampoco cuenta dos veces.
    _claim(db, company, None, statements[0])

    claims = list_claims(ticker="ASTS", page=1, limit=100, db=db)
    assert len(claims) == 5
    assert {claim.statement for claim in claims} == set(statements)


def test_evidencia_sin_cita_sale_sin_verificar_fuera_del_nucleo(db):
    company = _company(db, "ASTS")
    thesis = _thesis(db, company, 75)
    document = Document(
        tenant_id=1, company_id=company.id, title="10-K ASTS",
        source_type="sec_filing", source_url="https://example.test/10k",
        published_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    db.add(document)
    db.commit()

    sin_cita = _claim(db, company, thesis, "Ingresos de ASTS: 100 USD.")
    db.add(
        ClaimEvidence(
            tenant_id=1, claim_id=sin_cita.id, document_id=document.id,
            evidence_type="supports", summary="Generado desde la fuente sec_filing.",
            quote=None, confidence=Decimal("0.90"), source_tier="official",
            metadata_={"period": "FY2025", "currency": "USD"},
        )
    )
    con_cita = _claim(db, company, thesis, "Caja de ASTS: 50 USD.")
    db.add(
        ClaimEvidence(
            tenant_id=1, claim_id=con_cita.id, document_id=document.id,
            evidence_type="supports", summary="Cita del filing.",
            quote="Cash and equivalents were $50 million.",
            confidence=Decimal("0.90"), source_tier="official", metadata_={},
        )
    )
    db.commit()

    claims = {claim.statement: claim for claim in list_claims(ticker="ASTS", page=1, limit=100, db=db)}
    evidencia = claims["Ingresos de ASTS: 100 USD."].evidence[0]
    assert evidencia.verification == "sin_verificar"
    assert evidencia.core is False
    assert evidencia.missing == ["cita_exacta"]
    assert evidencia.document_title == "10-K ASTS"
    assert evidencia.document_published_at == datetime(2026, 2, 1, tzinfo=UTC)
    assert evidencia.period == "FY2025"
    assert evidencia.currency == "USD"

    nucleo = claims["Caja de ASTS: 50 USD."].evidence[0]
    assert nucleo.verification == "verificada"
    assert nucleo.core is True
    assert nucleo.missing == []


def test_persist_claims_deduplica_y_marca_evidencia(db):
    company = _company(db, "ASTS")
    thesis = _thesis(db, company, 75)
    document = Document(
        tenant_id=1, company_id=company.id, title="10-K ASTS",
        source_type="sec_filing", source_url="https://example.test/10k",
    )
    db.add(document)
    db.commit()
    payload = {
        "material": True,
        "claim": "Ingresos de ASTS: 100 USD (FY2025).",
        "predicate": "revenue",
        "object": 100,
        "unit": "USD",
        "period": "FY2025",
        "source_id": document.id,
        "source_type": "sec_filing",
        "confidence": 0.9,
        "claim_id": "ASTS:revenue:FY2025",
        "verification_state": "reported",
        "filed": "2026-02-01",
        "accession_number": "0000000000-26-000001",
    }
    ThesisService()._persist_claims(db, company, thesis, [payload, dict(payload)])
    db.commit()

    claims = db.scalars(select(Claim).where(Claim.company_id == company.id)).all()
    assert len(claims) == 1
    assert claims[0].metadata_["evidence_verification"] == "sin_verificar"
    assert claims[0].metadata_["evidence_core"] is False
    evidence = db.scalars(select(ClaimEvidence)).all()
    assert len(evidence) == 1
    assert evidence[0].quote is None
    assert evidence[0].metadata_["verification"] == "sin_verificar"
    assert evidence[0].metadata_["core"] is False
    assert evidence[0].metadata_["missing"] == ["cita_exacta"]
    # Fecha real: el filed del hecho, no la de generación.
    assert evidence[0].metadata_["document_published_at"] == "2026-02-01"
    assert evidence[0].metadata_["period"] == "FY2025"
    assert evidence[0].metadata_["currency"] == "USD"
