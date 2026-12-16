"""Prioridad IA A: contexto permanente, memoria de decisiones y auditor.

Sin LLM (cuota agotada hasta el lunes 01:00): todo lo probado aquí es
determinista y no finge respuesta del modelo.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Company,
    Document,
    DocumentChunk,
    FinancialFact,
    MarketPrice,
    Position,
    ResearchAlert,
    ThesisVersion,
)
from app.services.brain_permanent_context import build_permanent_context
from app.services.decision_memory import decision_memory
from app.services.fundamental_review_service import DecisionJournalService
from app.services.journal_trade_link import journal_entry_payload
from app.services.thesis_publication_audit import run_publication_thesis_audit


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _company(db: Session, ticker: str = "ACME") -> Company:
    company = Company(
        ticker=ticker, name=f"{ticker} Corp", exchange="NYSE", currency="USD",
        sector="Industrials", industry="Machinery", company_type="operating",
        valuation_model="standard_dcf", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _price(db: Session, company: Company, close: str, day: date) -> None:
    db.add(MarketPrice(
        company_id=company.id, date=day, open=Decimal(close), high=Decimal(close),
        low=Decimal(close), close=Decimal(close), adj_close=Decimal(close),
        source="test",
    ))
    db.flush()


def test_decision_memory_freezes_risks_invalidations_and_outcome(db):
    company = _company(db)
    _price(db, company, "40", date(2026, 1, 2))
    entry = DecisionJournalService().create(
        db, company, decision="buy", rationale="Margen de seguridad amplio",
        what_must_be_true=["Ingresos crecen a doble dígito"],
        risks=["Deuda alta", "Deuda alta"],
        invalidation_conditions=["Deuda neta supera 4x EBITDA"],
    )
    memory = decision_memory(entry)
    assert memory["hypothesis"] == ["Ingresos crecen a doble dígito"]
    assert memory["risks"] == ["Deuda alta"]  # sin duplicados
    assert memory["invalidation_conditions"] == ["Deuda neta supera 4x EBITDA"]
    assert memory["outcome"] is None
    payload = journal_entry_payload(db, entry)
    assert payload["risks"] == ["Deuda alta"]
    assert payload["outcome"] is None

    _price(db, company, "50", date(2026, 6, 2))
    reviewed = DecisionJournalService().record_outcome(
        db, company, entry.id, verdict="mixed",
        note="Ingresos crecen, pero la deuda no baja",
    )
    assert reviewed.status == "reviewed"
    outcome = decision_memory(reviewed)["outcome"]
    assert outcome["verdict"] == "mixed"
    assert outcome["return_since_decision_pct"] == 25.0

    closed = DecisionJournalService().record_outcome(
        db, company, entry.id, verdict="refuted",
        note="La deuda cruzó el umbral de invalidación",
    )
    assert closed.status == "closed"
    history = decision_memory(closed)["outcome_history"]
    assert [item["verdict"] for item in history] == ["mixed", "refuted"]


def test_permanent_context_company_portfolio_view_decision(db):
    company = _company(db)
    other = _company(db, "BETA")
    _price(db, company, "40", date(2026, 1, 2))
    db.add_all([
        Position(
            tenant_id=1, company_id=company.id, quantity=Decimal("10"),
            currency="USD", base_currency="EUR",
            market_value_base=Decimal("300"), market_value=Decimal("400"),
        ),
        Position(
            tenant_id=1, company_id=other.id, quantity=Decimal("5"),
            currency="USD", base_currency="EUR",
            market_value_base=Decimal("100"), market_value=Decimal("200"),
        ),
    ])
    db.commit()
    # Posición de otro tenant: nunca debe contar en el peso.
    db.info["tenant_id"] = 2
    db.add(Position(
        tenant_id=2, company_id=company.id, quantity=Decimal("999"),
        currency="USD", base_currency="EUR",
        market_value_base=Decimal("99999"), market_value=Decimal("99999"),
    ))
    db.commit()
    db.info["tenant_id"] = 1
    DecisionJournalService().create(
        db, company, decision="hold", rationale="Esperar al próximo trimestre",
        what_must_be_true=["Márgenes estables"],
        risks=["Ciclo débil"],
        invalidation_conditions=["Margen cae bajo el 10 %"],
    )
    page = SimpleNamespace(
        path="/research/ACME", label="ACME", ticker="ACME", company=company,
    )
    view = SimpleNamespace(kind="company", tab="tesis", years=None)
    ctx = build_permanent_context(db, company=company, page=page, view=view)
    assert ctx["vista"]["view"] == {"kind": "company", "tab": "tesis"}
    assert ctx["empresa"]["ticker"] == "ACME"
    assert ctx["cartera"]["status"] == "con_posicion"
    assert ctx["cartera"]["weight_pct"] == 75.0
    assert ctx["decision"]["decision"] == "hold"
    assert ctx["decision"]["invalidation_conditions"] == ["Margen cae bajo el 10 %"]
    assert any("75,0 % de la cartera" in line for line in ctx["lines"])
    assert any("Se invalidaría si" in line for line in ctx["lines"])

    # Sin posición se dice, no se inventa un 0.
    third = _company(db, "GAMA")
    db.commit()
    ctx2 = build_permanent_context(db, company=third)
    assert ctx2["cartera"]["status"] == "sin_posicion"
    assert ctx2["decision"] is None

    # Sin tenant: ni cartera ni decisión ajenas.
    db.info.pop("tenant_id")
    ctx3 = build_permanent_context(db, company=company, page=page, view=view)
    assert ctx3["cartera"] == {"status": "sin_tenant"}
    assert ctx3["decision"] is None
    assert ctx3["empresa"]["ticker"] == "ACME"


def _thesis_and_document(db: Session, company: Company) -> Document:
    thesis = ThesisVersion(
        tenant_id=1, company_id=company.id, version=3, status="published",
        thesis_markdown="Tesis ACME", executive_summary="Baja deuda.",
        rating="buy", current_price=Decimal("41"), base_value=Decimal("55"),
        margin_of_safety=Decimal("0.25"),
        invalidation_rules=[
            {"metric": "metrica:total_debt", "operator": ">", "threshold": 400000000},
        ],
    )
    doc = Document(
        tenant_id=1, company_id=company.id, title="ACME 10-K 2025",
        source_type="SEC", source_url="https://www.sec.gov/2025.htm",
        published_at=datetime(2026, 2, 1, tzinfo=UTC),
        metadata_={"form": "10-K", "period_of_report": "2025-12-31"},
    )
    db.add_all([thesis, doc])
    db.flush()
    db.add_all([
        DocumentChunk(
            tenant_id=1, document_id=doc.id, chunk_index=0,
            text="Guidance\nCompany expects revenue headwinds in 2026.",
        ),
        FinancialFact(
            tenant_id=1, company_id=company.id, metric="total_debt",
            value=Decimal("500000000"), unit="USD", period="2025-12-31:FY",
            fiscal_year=2025, fiscal_quarter="FY", source_id=doc.id,
            source_type="SEC", is_reported=True,
        ),
    ])
    db.commit()
    return doc


def test_publication_audit_alerts_once_and_never_reopens(db):
    company = _company(db)
    doc = _thesis_and_document(db, company)
    alert = run_publication_thesis_audit(db, company, doc)
    db.commit()
    assert alert is not None
    assert alert.alert_type == "thesis_publication_audit"
    assert alert.severity == "high"  # regla de invalidación cruzada
    assert "v3" in alert.title
    assert alert.metadata_["llm_enhanced"] is False
    assert alert.metadata_["weakened"]

    # Reingerir la misma publicación: mismo aviso, sin duplicado.
    again = run_publication_thesis_audit(db, company, doc)
    db.commit()
    assert again is not None and again.id == alert.id
    assert len(db.scalars(select(ResearchAlert)).all()) == 1

    # Cerrado por el usuario: la misma evidencia no lo reabre.
    alert.status = "resolved"
    db.commit()
    third = run_publication_thesis_audit(db, company, doc)
    db.commit()
    assert third is not None and third.status == "resolved"
    assert len(db.scalars(select(ResearchAlert)).all()) == 1


def test_publication_audit_silent_without_thesis(db):
    company = _company(db)
    doc = Document(
        tenant_id=1, company_id=company.id, title="Nota sin tesis",
        source_type="SEC", published_at=datetime(2026, 2, 1, tzinfo=UTC),
        metadata_={},
    )
    db.add(doc)
    db.commit()
    assert run_publication_thesis_audit(db, company, doc) is None
    assert db.scalars(select(ResearchAlert)).all() == []


def test_peso_cerebro_base_bruta_como_cartera_con_corto(db):
    """Largo 150 + corto -50: Cartera/ficha pintan 75 %/-25 % (base
    bruta); el Cerebro dividia por el neto firmado y decia 150 %/-50 %,
    y con neto cero no daba peso. Misma metrica, misma cifra."""
    from app.services.position_value import gross_weight_pct

    assert gross_weight_pct(150, [150, -50]) == 75.0
    assert gross_weight_pct(-50, [150, -50]) == -25.0
    assert gross_weight_pct(50, [50, -50]) == 50.0  # neto cero: hay peso
    assert gross_weight_pct(150, [150, None]) is None  # denominador parcial
    assert gross_weight_pct(0, [0, 0]) is None

    company = _company(db)
    other = _company(db, "BETA")
    db.add_all([
        Position(
            tenant_id=1, company_id=company.id, quantity=Decimal("10"),
            currency="USD", base_currency="EUR",
            market_value_base=Decimal("150"), market_value=Decimal("150"),
        ),
        Position(
            tenant_id=1, company_id=other.id, quantity=Decimal("-5"),
            currency="USD", base_currency="EUR",
            market_value_base=Decimal("-50"), market_value=Decimal("-50"),
        ),
    ])
    db.commit()
    ctx = build_permanent_context(db, company=company)
    assert ctx["cartera"]["weight_pct"] == 75.0
    assert any("75,0 % de la cartera" in line for line in ctx["lines"])
    ctx_short = build_permanent_context(db, company=other)
    assert ctx_short["cartera"]["weight_pct"] == -25.0
