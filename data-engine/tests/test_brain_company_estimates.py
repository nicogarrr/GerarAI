"""Estimaciones y precio objetivo de analistas: sin fuente oficial guardada, la respuesta lo dice y no da cifras."""
import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company
from app.models.entities import Base
from app.services.chat_service import ChatService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        row = Company(ticker="ASTS", name="AST SpaceMobile", currency="USD", exchange="NASDAQ",
                      company_type="operating", valuation_model="unassigned")
        session.add(row)
        session.flush()
        yield session


def ask(db, q):
    return asyncio.run(ChatService().answer(db, q, "portfolio", None))


@pytest.mark.parametrize("question", [
    "precio objetivo de los analistas para ASTS",
    "¿cuáles son las estimaciones de los analistas de ASTS?",
    "consenso de precio objetivo de ASTS por analistas",
    "estimaciones de BPA de ASTS según los analistas",
    "analyst price target for ASTS",
    "what are analysts' revenue estimates for ASTS",
    "consensus EPS for ASTS",
    "los analistas esperan un BPA de ASTS",
    "ASTS price target according to analysts",
])
def test_honest_no_figures_answer(db, question):
    r = ask(db, question)
    assert r.llm_trace["path"] == "company_estimates_unavailable"
    assert "N/D" in r.answer and "no he consultado proveedores en directo" in r.answer
    assert r.sources == []
    assert "$" not in r.answer and "ingiere" not in r.answer


def test_english_answer(db, monkeypatch):
    from app.services import brain_data_tools

    monkeypatch.setattr(brain_data_tools, "_english", lambda: True)
    r = ask(db, "analyst price target for ASTS")
    assert "N/A in the official saved targets and verified saved notes checked" in r.answer
    assert "no live provider was checked" in r.answer


def test_unrelated_question_not_captured(db):
    r = ask(db, "¿Precio de ASTS?")
    assert (r.llm_trace or {}).get("path") != "company_estimates_unavailable"


def test_without_named_company_not_captured(db):
    r = ask(db, "estimaciones de los analistas de una empresa cualquiera")
    assert (r.llm_trace or {}).get("path") != "company_estimates_unavailable"


def test_consensus_of_recommendations_keeps_its_own_route(db):
    r = ask(db, "¿cuál es el consenso de analistas de ASTS?")
    assert (r.llm_trace or {}).get("path") != "company_estimates_unavailable"


def test_saved_analyst_revenue_wins_over_recommendation_consensus_and_stays_tenant_scoped(db):
    from datetime import date
    from decimal import Decimal

    from sqlalchemy import select

    from app.models.declared_input_value import DeclaredInputValue

    company_id = db.scalar(select(Company.id).where(Company.ticker == "ASTS"))
    for tenant, value in [(1, "425000000"), (2, "888000000")]:
        db.info["tenant_id"] = tenant
        db.add(DeclaredInputValue(
            tenant_id=tenant, company_id=company_id, input_key="analyst.revenue.fy2027.firm", base=Decimal(value),
            unit="USD", method="analyst", status="estimado", analyst_firm="Sample Research", as_of=date(2026, 10, 1),
            source_url="https://example.com/report", source_quote="Sample Research estimates revenue for 2027.",
            metadata_={"kind": "analyst_press", "metric": "revenue", "year": 2027},
        ))
        db.flush()
    db.info["tenant_id"] = 1
    r = ask(db, "¿Cuál es el consenso de analistas sobre ingresos de ASTS para 2027?")
    assert r.llm_trace["path"] == "company_estimates"
    assert "$425,000,000.00" in r.answer and "888" not in r.answer
    assert "Sample Research" in r.answer and "ejercicio 2027" in r.answer
    assert r.llm_trace["provider_calls"] == 0
    assert r.sources[0]["url"] == "https://example.com/report"
    for year in (2028, 2050, "FY2050"):
        other = ask(db, f"Consenso de analistas sobre ingresos de ASTS para {year}")
        assert other.llm_trace["path"] == "company_estimates_unavailable"
        assert "Ingresos: N/D" in other.answer and "$425" not in other.answer


def test_analyst_notes_about_a_metric_keep_their_route(db):
    for question in ("muéstrame las notas de analistas de ASTS sobre ingresos",
                     "show me analyst notes about ASTS revenue"):
        response = ask(db, question)
        assert response.llm_trace["path"] == "analyst_notes"
    response = ask(db, "¿Cuánto estiman los analistas de ingresos de ASTS según sus notas?")
    assert response.llm_trace["path"] == "company_estimates_unavailable"


def test_official_saved_price_target_is_dated_and_not_an_eps_estimate(db):
    from datetime import UTC, date, datetime, timedelta
    from decimal import Decimal

    from sqlalchemy import select

    from app.models.public_market_data import PublicAnalystTargets, PublicSourceDocument

    company_id = db.scalar(select(Company.id).where(Company.ticker == "ASTS"))
    now = datetime.now(UTC)
    doc = PublicSourceDocument(company_id=company_id, listing_key="ASTS", provider="Sample Research",
                               source_url="https://example.com/target", checksum="a" * 64, fetched_at=now, official=True)
    db.add(doc)
    db.flush()
    db.add(PublicAnalystTargets(source_document_id=doc.id, firm="Sample Research", published_on=date(2026, 10, 1),
                               value=Decimal("54"), unit="USD", expires_at=now + timedelta(days=1)))
    db.flush()
    r = ask(db, "Precio objetivo y BPA según analistas para ASTS")
    assert r.llm_trace["path"] == "company_estimates"
    assert "$54.00" in r.answer and "BPA: N/D" in r.answer and "oct" in r.answer
    assert r.sources[0]["url"] == "https://example.com/target"
