"""Tesis viva: confirmar un supuesto tambien deja rastro en el recorrido.

Antes solo contradicha/sustituida/desactualizada/incierta creaban
ThesisChange; una afirmacion respaldada por el resultado no aparecia en
«que ha cambiado» y la evidencia guardaba source_url None.
"""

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
    EvidenceSuggestion,
    ResearchAlert,
    ThesisChange,
)
from app.services.claim_intelligence_service import ClaimIntelligenceService
from app.services.thesis_change_types import claim_change_type


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def test_supported_maps_to_canonical_event():
    assert claim_change_type("supported") == "claim_supported"


def test_supported_claim_creates_visible_change_without_alert(db):
    company = Company(
        ticker="POOL", name="Pool", exchange="NASDAQ", currency="USD",
        sector="Industrials", industry="Distribution", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    claim = Claim(
        company_id=company.id,
        statement="Services revenue will grow double digits next year",
        confidence=Decimal("0.6"),
        materiality_score=7,
    )
    document = Document(
        company_id=company.id,
        title="10-K 2025",
        source_type="sec",
        source_url="https://www.sec.gov/Archives/edgar/data/1/0001/pool-20251231.htm",
    )
    db.add_all([claim, document])
    db.flush()
    chunk = DocumentChunk(
        document_id=document.id,
        chunk_index=0,
        text="Services revenue will grow double digits next year.",
    )
    db.add(chunk)
    db.flush()
    suggestion = EvidenceSuggestion(
        company_id=company.id,
        document_id=document.id,
        document_chunk_id=chunk.id,
        suggested_claim_id=claim.id,
        suggestion_type="support_existing_claim",
        statement=claim.statement,
        relation="supported",
        rationale="The new statement closely matches the historical claim.",
        quote="Services revenue will grow double digits next year.",
        confidence=Decimal("0.9"),
        status="pending",
        metadata_={
            "source_tier": "official_filing",
            "source_url": document.source_url,
        },
    )
    db.add(suggestion)
    db.commit()

    applied = ClaimIntelligenceService().apply_suggestion(
        db, suggestion, claim=claim, automatic=True
    )
    db.commit()

    assert applied.status == "supported"
    change = db.scalar(select(ThesisChange))
    assert change is not None
    assert change.change_type == "claim_supported"
    assert change.impact_direction == "positive"
    assert change.requires_review is False
    assert change.affected_claim_ids == [claim.id]
    # Confirmar no interrumpe: sin aviso ni revision.
    assert db.query(ResearchAlert).count() == 0
    evidence = db.scalar(select(ClaimEvidence))
    assert evidence is not None
    assert evidence.source_url == document.source_url
    assert evidence.quote.startswith("Services revenue")

    # Reaplicar la misma evidencia no duplica ni la prueba ni la tarjeta.
    ClaimIntelligenceService().apply_suggestion(
        db, suggestion, claim=claim, automatic=True
    )
    db.commit()
    assert db.query(ThesisChange).count() == 1
    assert db.query(ClaimEvidence).count() == 1
