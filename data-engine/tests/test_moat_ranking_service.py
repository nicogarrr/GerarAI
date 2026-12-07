"""Ranking cross-empresa: tenant aislado, 0 prohibido, agregado = politica V2."""

import csv
import io

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, MoatAssessment, Tenant
from app.services.moat_ranking_service import (
    NOT_EVALUABLE_REASON,
    RANKING_METHOD,
    MoatRankingService,
)
from app.valuation.moat_framework import SCORE_VERSION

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


def _company(db: Session, ticker: str, sector: str = "Tech", factor_tags: list | None = None) -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="NASDAQ",
        currency="USD",
        sector=sector,
        industry=sector,
        company_type="holding",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=factor_tags or [],
    )
    db.add(company)
    db.commit()
    return company


def _assessment(
    db: Session,
    company_id: int,
    moat_type: str,
    *,
    status: str = "evidence_backed",
    strength: int = 50,
    confidence: float = 1.0,
    method: str = SCORE_VERSION,
) -> MoatAssessment:
    row = MoatAssessment(
        tenant_id=db.info.get("tenant_id"),
        company_id=company_id,
        moat_type=moat_type,
        strength=strength,
        trend="stable",
        persistence="high",
        confidence=confidence,
        status=status,
        supporting_claim_ids=[],
        contradicting_claim_ids=[],
        assessment_trace={"method": method},
    )
    db.add(row)
    db.commit()
    return row


def _entry(payload: dict, ticker: str, section: str = "evaluated") -> dict:
    return next(item for item in payload[section] if item["ticker"] == ticker)


def test_tenant_isolation_same_company_no_leak(db):
    company = _company(db, "ACME")
    _assessment(db, company.id, "brand", strength=80)
    db.info["tenant_id"] = T2
    _assessment(db, company.id, "brand", strength=10)
    _assessment(db, company.id, "scale", strength=10)
    db.info["tenant_id"] = T1
    payload = MoatRankingService().ranking(db)
    entry = _entry(payload, "ACME")
    # Solo la fila de T1: agregado 80, una categoria. Fuga de T2 bajaria la
    # media y subira el recuento. Mutante: quitar tenant_filters -> rojo.
    assert entry["aggregate"] == 80
    assert entry["evaluated_categories"] == 1
    assert entry["assessed_categories"] == 1
    db.info["tenant_id"] = T2
    payload2 = MoatRankingService().ranking(db)
    entry2 = _entry(payload2, "ACME")
    assert entry2["aggregate"] == 10  # media de 10 y 10, solo T2
    assert entry2["assessed_categories"] == 2


def test_company_without_evaluable_categories_is_never_a_zero(db):
    company = _company(db, "ZERO")
    _assessment(db, company.id, "brand", status="insufficient_evidence", strength=0)
    payload = MoatRankingService().ranking(db)
    # No entra en el ranking evaluado, y en not_evaluable NO lleva agregado.
    assert payload["evaluated"] == []
    entry = _entry(payload, "ZERO", "not_evaluable")
    assert "aggregate" not in entry
    assert entry["reason"] == NOT_EVALUABLE_REASON
    assert entry["assessed_categories"] == 1


def test_aggregate_is_confidence_weighted_over_evaluated_only(db):
    company = _company(db, "WAVG")
    _assessment(db, company.id, "brand", strength=80, confidence=1.0)
    _assessment(db, company.id, "scale", strength=40, confidence=0.5)
    _assessment(db, company.id, "network", status="insufficient_evidence", strength=0)
    payload = MoatRankingService().ranking(db)
    entry = _entry(payload, "WAVG")
    # (80*1.0 + 40*0.5) / 1.5 = 66.67 -> 67. La no evaluable no pesa.
    assert entry["aggregate"] == 67
    assert entry["evaluated_categories"] == 2
    assert entry["assessed_categories"] == 3
    assert entry["score_versions"] == [SCORE_VERSION]
    assert entry["current_policy_only"] is True


def test_order_is_stable_with_declared_tiebreak(db):
    a = _company(db, "AAA")
    b = _company(db, "BBB")
    c = _company(db, "CCC")
    _assessment(db, a.id, "brand", strength=60)
    _assessment(db, b.id, "brand", strength=60)
    _assessment(db, b.id, "scale", strength=60)  # mismo agregado, mas categorias
    _assessment(db, c.id, "brand", strength=90)
    payload = MoatRankingService().ranking(db)
    assert [item["ticker"] for item in payload["evaluated"]] == ["CCC", "BBB", "AAA"]


def test_sector_filter_and_min_confidence(db):
    tech = _company(db, "TECH", sector="Technology")
    fin = _company(db, "FIN", sector="Financials")
    _assessment(db, tech.id, "brand", strength=80, confidence=0.9)
    _assessment(db, fin.id, "brand", strength=70, confidence=0.2)
    payload = MoatRankingService().ranking(db, sector="Technology")
    assert [item["ticker"] for item in payload["evaluated"]] == ["TECH"]
    assert payload["filters"] == {"sector": "Technology", "min_confidence": None}
    # min_confidence filtra categorias antes de agregar: FIN queda no evaluable.
    payload2 = MoatRankingService().ranking(db, min_confidence=0.5)
    assert [item["ticker"] for item in payload2["evaluated"]] == ["TECH"]
    assert _entry(payload2, "FIN", "not_evaluable")


def test_csv_mirrors_json(db):
    company = _company(db, "CSVCO", factor_tags=["oligopoly"])
    _assessment(db, company.id, "brand", strength=75)
    zero = _company(db, "CSVZERO")
    _assessment(db, zero.id, "brand", status="insufficient_evidence", strength=0)
    service = MoatRankingService()
    payload = service.ranking(db)
    rows = list(csv.DictReader(io.StringIO(service.ranking_csv(payload))))
    assert len(rows) == 2
    ev = next(row for row in rows if row["ticker"] == "CSVCO")
    assert ev["section"] == "evaluated"
    assert ev["aggregate"] == "75"
    assert ev["market_structure"] == "oligopoly"
    ne = next(row for row in rows if row["ticker"] == "CSVZERO")
    assert ne["section"] == "not_evaluable"
    assert ne["aggregate"] == ""  # nunca un 0
    # Mismo universo que el JSON.
    assert {row["ticker"] for row in rows} == {
        item["ticker"] for item in payload["evaluated"] + payload["not_evaluable"]
    }


def test_method_and_basis_declared(db):
    payload = MoatRankingService().ranking(db)
    assert payload["method"] == RANKING_METHOD
    assert "aggregate_strength" in payload["basis"]
    assert payload["evaluated"] == [] and payload["not_evaluable"] == []


def test_stale_policy_rows_count_as_history_but_never_aggregate(db):
    # Misma regla que MoatService.read(): comparable = trace.method == SCORE_VERSION.
    # Solo-V1: historia visible (assessed, versions), pero NO entra en el
    # ranking evaluado ni aporta un 0: va a not_evaluable con motivo de política.
    company = _company(db, "OLD")
    _assessment(db, company.id, "brand", strength=50, method="MOAT_EVIDENCE_V1")
    payload = MoatRankingService().ranking(db)
    assert payload["evaluated"] == []
    entry = _entry(payload, "OLD", "not_evaluable")
    assert "aggregate" not in entry
    assert entry["assessed_categories"] == 1
    assert entry["score_versions"] == ["MOAT_EVIDENCE_V1"]
    assert entry["current_policy_only"] is False
    assert "política antigua" in entry["reason"]


def test_mixed_policies_aggregate_only_the_current_one(db):
    company = _company(db, "MIX")
    _assessment(db, company.id, "brand", strength=80, confidence=1.0)  # V2 vigente
    _assessment(db, company.id, "scale", strength=10, method="MOAT_EVIDENCE_V1")  # vieja
    payload = MoatRankingService().ranking(db)
    entry = _entry(payload, "MIX")
    # Si la fila V1 agregara, la media bajaría de 80. Mutante: quitar el
    # filtro de política -> rojo.
    assert entry["aggregate"] == 80
    assert entry["evaluated_categories"] == 1
    assert entry["assessed_categories"] == 2
    assert entry["score_versions"] == ["MOAT_EVIDENCE_V1", SCORE_VERSION]
    assert entry["current_policy_only"] is False


def test_evaluated_row_without_strength_never_enters_the_aggregate(db):
    # Guard de cobertura viva: una fila evaluada sin strength no agrega ni es 0.
    # La columna es NOT NULL, así que el caso se fuerza con filas stub.
    from types import SimpleNamespace

    company = SimpleNamespace(
        id=999,
        ticker="NOST",
        name="No Strength",
        sector="Tech",
        domicile_country=None,
        factor_tags=[],
    )
    row = SimpleNamespace(
        moat_type="brand",
        status="evidence_backed",
        strength=None,
        trend="stable",
        persistence="high",
        confidence=0.9,
        assessment_trace={"method": SCORE_VERSION},
    )

    class FakeDb:
        info: dict = {}

        def execute(self, _stmt):
            return SimpleNamespace(all=lambda: [(row, company)])

    payload = MoatRankingService().ranking(FakeDb())
    assert payload["evaluated"] == []
    entry = _entry(payload, "NOST", "not_evaluable")
    assert "aggregate" not in entry


def test_min_confidence_boundary_is_inclusive(db):
    company = _company(db, "EDGE")
    _assessment(db, company.id, "brand", strength=80, confidence=0.5)
    payload = MoatRankingService().ranking(db, min_confidence=0.5)
    # 0.5 NO es < 0.5: la categoría entra (borde inclusivo).
    assert _entry(payload, "EDGE")["aggregate"] == 80
    payload2 = MoatRankingService().ranking(db, min_confidence=0.5001)
    assert payload2["evaluated"] == []
    assert _entry(payload2, "EDGE", "not_evaluable")


def test_ticker_tiebreak_with_non_alphabetical_insertion(db):
    zzz = _company(db, "ZZZ")
    aaa = _company(db, "AAA")
    _assessment(db, zzz.id, "brand", strength=60)  # insertado primero
    _assessment(db, aaa.id, "brand", strength=60)
    payload = MoatRankingService().ranking(db)
    # Mismo agregado y mismo nº de categorías: desempate por ticker, no por inserción.
    assert [item["ticker"] for item in payload["evaluated"]] == ["AAA", "ZZZ"]


def test_tenant_predicate_is_explicit_in_the_ranking_statement(db):
    # Cableado de defensa en profundidad: el loader criteria salvaria el
    # comportamiento, pero el predicado explicito es la barrera que queda si
    # el criteria se pierde. Mutante: quitar tenant_filters del statement
    # tumba este test aunque la integration siga en verde.
    from app.services.moat_ranking_service import ranking_statement

    compiled = str(ranking_statement(db).compile(compile_kwargs={"literal_binds": True})).lower()
    assert "moat_assessments.tenant_id = 1" in compiled
    db.info["tenant_id"] = T2
    compiled2 = str(ranking_statement(db).compile(compile_kwargs={"literal_binds": True})).lower()
    assert "moat_assessments.tenant_id = 2" in compiled2
