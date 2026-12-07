"""Durabilidad por claim: trayectoria leida, fuentes con fecha o fecha declarada ausente."""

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
    MoatAssessment,
    Tenant,
)
from app.services.moat_durability_service import (
    DURABILITY_METHOD,
    NO_CLAIMS_NOTE,
    NO_DATE_LABEL,
    MoatDurabilityService,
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


def _company(db: Session, ticker: str = "DURA") -> Company:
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


def _claim(db: Session, company_id: int, statement: str = "La renovación cuesta mucho") -> Claim:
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
    db: Session, claim_id: int, *, kind: str = "supports", document_id: int | None = None
) -> ClaimEvidence:
    row = ClaimEvidence(
        tenant_id=db.info.get("tenant_id"),
        claim_id=claim_id,
        document_id=document_id,
        source_url="https://sec.gov/example" if document_id else None,
        evidence_type=kind,
        summary="El 10-K detalla el coste de migración.",
        source_tier="primary",
    )
    db.add(row)
    db.commit()
    return row


def _assessment(
    db: Session, company_id: int, supporting: list[int], contradicting: list[int] | None = None
) -> MoatAssessment:
    row = MoatAssessment(
        tenant_id=db.info.get("tenant_id"),
        company_id=company_id,
        moat_type="switching_costs",
        strength=70,
        trend="stable",
        persistence="high",
        confidence=0.8,
        status="evidence_backed",
        supporting_claim_ids=supporting,
        contradicting_claim_ids=contradicting or [],
        assessment_trace={"method": "MOAT_EVIDENCE_V2"},
    )
    db.add(row)
    db.commit()
    return row


def test_durability_card_reads_persisted_trajectory_and_dated_sources(db):
    company = _company(db)
    claim = _claim(db, company.id)
    doc = _document(db)
    _evidence(db, claim.id, document_id=doc.id)
    _assessment(db, company.id, [claim.id])
    payload = MoatDurabilityService().durability(db, company)
    assert payload["method"] == DURABILITY_METHOD
    category = payload["categories"][0]
    assert category["moat_type"] == "switching_costs"
    assert category["trend"] == "stable"
    assert category["persistence"] == "high"
    card = category["claims"][0]
    assert card["statement"] == "La renovación cuesta mucho"
    assert card["role"] == "supporting"
    hold = card["why_it_holds"][0]
    assert hold["source_type"] == "10-K"
    # SQLite devuelve el datetime naive en el round-trip; Postgres conserva tz.
    assert hold["as_of"].startswith("2025-02-14T00:00:00")
    assert "as_of_note" not in hold
    assert card["risks"] == []


def test_missing_publication_date_is_declared_not_hidden(db):
    # Mutante: omitir as_of_note cuando falta la fecha -> rojo.
    company = _company(db)
    claim = _claim(db, company.id)
    doc = _document(db, published=False)
    _evidence(db, claim.id, document_id=doc.id)
    _evidence(db, claim.id)  # sin documento
    _assessment(db, company.id, [claim.id])
    payload = MoatDurabilityService().durability(db, company)
    holds = payload["categories"][0]["claims"][0]["why_it_holds"]
    assert len(holds) == 2
    for hold in holds:
        assert hold["as_of"] is None
        assert hold["as_of_note"] == NO_DATE_LABEL


def test_risks_supports_and_neutral_follow_the_relation_sets(db):
    # CONTRADICTING_RELATIONS = contradicts + supersedes; SUPPORTING = supports.
    # Lo que no es ni una cosa ni otra va a neutral_evidence, declarado.
    # Mutante: meter supersedes o neutral en why_it_holds -> rojo.
    company = _company(db)
    claim = _claim(db, company.id)
    _evidence(db, claim.id, kind="supports")
    _evidence(db, claim.id, kind="contradicts")
    _evidence(db, claim.id, kind="supersedes")
    _evidence(db, claim.id, kind="review")  # neutral
    _assessment(db, company.id, [claim.id], [claim.id])
    payload = MoatDurabilityService().durability(db, company)
    card = payload["categories"][0]["claims"][0]
    assert len(card["why_it_holds"]) == 1
    assert len(card["risks"]) == 2  # contradicts Y supersedes
    assert len(card["neutral_evidence"]) == 1


def test_trend_and_persistence_are_read_not_invented(db):
    # Segundo fixture con valores distintos: si el servicio fijara
    # persistence/trend (mutante persistence="high" constante), muere aqui.
    company = _company(db)
    claim = _claim(db, company.id)
    row = _assessment(db, company.id, [claim.id])
    row.trend = "declining"
    row.persistence = "low"
    db.commit()
    payload = MoatDurabilityService().durability(db, company)
    category = payload["categories"][0]
    assert category["trend"] == "declining"
    assert category["persistence"] == "low"


def test_fixed_query_cap_with_six_claims(db):
    # Anti N+1: 1 (valoraciones) + 1 (claims IN) + 1 (evidencia IN) +
    # 1 (documentos IN), independientemente del numero de claims.
    from sqlalchemy import event

    company = _company(db)
    claim_ids = [_claim(db, company.id, f"Claim {i}").id for i in range(6)]
    doc = _document(db)
    for claim_id in claim_ids:
        _evidence(db, claim_id, document_id=doc.id)
    _assessment(db, company.id, claim_ids[:3], claim_ids[3:])
    statements = []
    engine = db.get_bind()

    def _count(_conn, _cursor, sql, _params, _ctx, _many, /):
        statements.append(sql)

    event.listen(engine, "before_cursor_execute", _count)
    try:
        payload = MoatDurabilityService().durability(db, company)
    finally:
        event.remove(engine, "before_cursor_execute", _count)
    selects = [sql for sql in statements if sql.lstrip().upper().startswith("SELECT")]
    assert len(payload["categories"][0]["claims"]) == 6
    # 4 del servicio + 1 de refresco del company (expire_on_commit). Tope fijo:
    # no crece con el numero de claims (6 aqui).
    assert len(selects) <= 5


def test_freshness_field_of_other_lane_is_not_exposed(db):
    # claims.last_reviewed_at es el carril de frescura de otro exec: NO sale.
    company = _company(db)
    claim = _claim(db, company.id)
    _evidence(db, claim.id)
    _assessment(db, company.id, [claim.id])
    payload = MoatDurabilityService().durability(db, company)

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                assert key != "last_reviewed_at"
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)


def test_tenant_isolation_other_tenant_assessments_invisible(db):
    company = _company(db)
    claim = _claim(db, company.id)
    _assessment(db, company.id, [claim.id])
    db.info["tenant_id"] = T2
    other_claim = _claim(db, company.id, "Claim de otro tenant")
    _assessment(db, company.id, [other_claim.id])
    payload_t2 = MoatDurabilityService().durability(db, company)
    statements = [card["statement"] for category in payload_t2["categories"] for card in category["claims"]]
    assert statements == ["Claim de otro tenant"]
    db.info["tenant_id"] = T1
    payload_t1 = MoatDurabilityService().durability(db, company)
    statements_t1 = [
        card["statement"] for category in payload_t1["categories"] for card in category["claims"]
    ]
    assert statements_t1 == ["La renovación cuesta mucho"]


def test_category_without_linked_claims_declares_it(db):
    company = _company(db)
    _assessment(db, company.id, [])
    payload = MoatDurabilityService().durability(db, company)
    category = payload["categories"][0]
    assert category["claims"] == []
    assert category["claims_note"] == NO_CLAIMS_NOTE


def test_no_assessments_returns_empty_categories_not_invented_trajectory(db):
    company = _company(db)
    payload = MoatDurabilityService().durability(db, company)
    assert payload["categories"] == []
    assert payload["ticker"] == "DURA"


def test_tenant_predicate_is_explicit_in_all_durability_statements(db):
    # Cableado: el criteria global salvaria la integration, pero el predicado
    # explicito es la barrera si el criteria se pierde. Mutante: quitar
    # tenant_filters de cualquiera de las tres consultas -> rojo.
    from app.services.moat_durability_service import (
        assessments_statement,
        claims_statement,
        documents_statement,
        evidence_statement,
    )

    company = _company(db)
    compiled = str(assessments_statement(db, company).compile(compile_kwargs={"literal_binds": True})).lower()
    assert "moat_assessments.tenant_id = 1" in compiled
    compiled_claims = str(claims_statement(db, [1]).compile(compile_kwargs={"literal_binds": True})).lower()
    assert "claims.tenant_id = 1" in compiled_claims
    compiled_ev = str(evidence_statement(db, [1]).compile(compile_kwargs={"literal_binds": True})).lower()
    assert "claim_evidence.tenant_id = 1" in compiled_ev
    compiled_docs = str(documents_statement(db, [1]).compile(compile_kwargs={"literal_binds": True})).lower()
    assert "documents.tenant_id = 1" in compiled_docs
