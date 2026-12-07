"""Nota por segmento: solo con extracto literal que la nombre; sin extracto se declara."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Claim,
    ClaimEvidence,
    Company,
    Document,
    FundamentalDriver,
    Tenant,
)
from app.services.moat_segment_notes_service import (
    NO_DATE_LABEL,
    SEGMENT_NOTES_METHOD,
    MoatSegmentNotesService,
)

T1 = 1
T2 = 2


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([Tenant(id=T1, external_id="t1"), Tenant(id=T2, external_id="t2")])
        session.flush()
        session.info["tenant_id"] = T1
        yield session


def _company(db: Session, ticker: str = "SEGA") -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="NASDAQ",
        currency="USD",
        sector="Tech",
        industry="Tech",
        company_type="holding",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _segment_fact(db: Session, company_id: int, segment: str) -> FundamentalDriver:
    from app.models.entities import FundamentalModelVersion

    version = FundamentalModelVersion(
        company_id=company_id,
        tenant_id=db.info.get("tenant_id"),
        version=1,
        engine_version="test",
        algorithm_version="test",
        framework_key="dcf",
        horizon_years=10,
        status="ok",
        publishable=True,
        input_fingerprint=f"input-{segment}",
        forecast_fingerprint="forecast",
        market_snapshot_fingerprint="market",
        valuation_snapshot_fingerprint="valuation",
    )
    db.add(version)
    db.flush()
    row = FundamentalDriver(
        tenant_id=db.info.get("tenant_id"),
        model_version_id=version.id,
        company_id=company_id,
        driver_key=f"segment_{segment}_revenue",
        driver_type="revenue",
        status="measured",
        segment=segment,
    )
    db.add(row)
    db.commit()
    return row


def _claim(db: Session, company_id: int, statement: str) -> Claim:
    claim = Claim(
        tenant_id=db.info.get("tenant_id"),
        company_id=company_id,
        statement=statement,
        status="verified",
    )
    db.add(claim)
    db.commit()
    return claim


def _document(db: Session, published: bool = True) -> Document:
    doc = Document(
        company_id=None,
        title="10-K 2025",
        source_type="10-K",
        source_url="https://sec.gov/example",
        published_at=datetime(2025, 2, 14, tzinfo=UTC) if published else None,
    )
    db.add(doc)
    db.commit()
    return doc


def _evidence(
    db: Session,
    claim_id: int,
    *,
    quote: str | None,
    document_id: int | None = None,
) -> ClaimEvidence:
    row = ClaimEvidence(
        tenant_id=db.info.get("tenant_id"),
        claim_id=claim_id,
        document_id=document_id,
        evidence_type="supports",
        summary="Extracto del 10-K.",
        quote=quote,
        source_tier="primary",
    )
    db.add(row)
    db.commit()
    return row


def test_segment_with_literal_quote_gets_a_dated_note(db):
    company = _company(db)
    _segment_fact(db, company.id, "launch")
    claim = _claim(db, company.id, "El negocio de lanzamientos retiene clientes")
    doc = _document(db)
    _evidence(db, claim.id, quote="Our launch services segment renewed 9 of 10 contracts", document_id=doc.id)
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["method"] == SEGMENT_NOTES_METHOD
    assert payload["segments_without_note"] == []
    note = payload["segments"][0]
    assert note["segment"] == "launch"
    mention = note["mentions"][0]
    assert mention["quote"] == "Our launch services segment renewed 9 of 10 contracts"
    assert mention["source_type"] == "10-K"
    assert mention["as_of"].startswith("2025-02-14")
    assert "as_of_note" not in mention


def test_statement_mention_without_literal_quote_produces_no_note(db):
    # Mutante: casar tambien el statement de la claim -> rojo. La nota cuelga
    # del extracto literal (quote), que es lo verificable.
    company = _company(db)
    _segment_fact(db, company.id, "launch")
    claim = _claim(db, company.id, "El segmento launch es muy defensable")
    _evidence(db, claim.id, quote="Total revenue grew 32% year over year")
    _evidence(db, claim.id, quote=None)
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == ["launch"]


def test_matching_is_case_insensitive_but_literal(db):
    company = _company(db)
    _segment_fact(db, company.id, "Launch")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="LAUNCH cadence doubled")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert len(payload["segments"]) == 1
    assert payload["segments"][0]["segment"] == "Launch"


def test_quote_with_like_wildcards_is_escaped(db):
    company = _company(db)
    _segment_fact(db, company.id, "50%_share")
    claim = _claim(db, company.id, "x")
    # El extracto habla de otro numero: los comodines del nombre NO casan.
    _evidence(db, claim.id, quote="We hold 5095 share of the market")
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == ["50%_share"]


def test_missing_publication_date_is_declared_not_hidden(db):
    company = _company(db)
    _segment_fact(db, company.id, "launch")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="launch moat", document_id=_document(db, published=False).id)
    payload = MoatSegmentNotesService().segment_notes(db, company)
    mention = payload["segments"][0]["mentions"][0]
    assert mention["as_of"] is None
    assert mention["as_of_note"] == NO_DATE_LABEL


def test_tenant_isolation_and_explicit_predicates(db):
    company = _company(db)
    _segment_fact(db, company.id, "launch")
    claim = _claim(db, company.id, "x")
    _evidence(db, claim.id, quote="launch moat")
    db.info["tenant_id"] = T2
    other = _claim(db, company.id, "Claim de otro tenant")
    _evidence(db, other.id, quote="launch evidence from tenant 2")
    payload_t2 = MoatSegmentNotesService().segment_notes(db, company)
    # El segmento es del tenant 1: para T2 no hay ni segmento ni nota.
    assert payload_t2["segments"] == []
    assert payload_t2["segments_without_note"] == []
    db.info["tenant_id"] = T1
    payload_t1 = MoatSegmentNotesService().segment_notes(db, company)
    assert len(payload_t1["segments"]) == 1
    # Cableado: predicados de tenant explicitos compilados en ambas consultas.
    from app.services.moat_segment_notes_service import mentions_statement, segments_statement

    seg_sql = str(segments_statement(db, company).compile(compile_kwargs={"literal_binds": True})).lower()
    assert "fundamental_drivers.tenant_id = 1" in seg_sql
    men_sql = str(
        mentions_statement(db, company, "launch").compile(compile_kwargs={"literal_binds": True})
    ).lower()
    assert "claim_evidence.tenant_id = 1" in men_sql
    assert "claims.tenant_id = 1" in men_sql


def test_company_without_segment_facts_declares_empty(db):
    company = _company(db)
    payload = MoatSegmentNotesService().segment_notes(db, company)
    assert payload["segments"] == []
    assert payload["segments_without_note"] == []
    assert payload["ticker"] == "SEGA"
