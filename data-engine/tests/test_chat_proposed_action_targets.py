"""Proposed-action targets del chat: cada acción propuesta lleva su destino.

El panel del cerebro muestra `proposed_actions` como acciones clicables; el
destino vive en `proposed_action_targets` con la misma etiqueta. Sin destino,
la acción se muestra como texto, nunca como botón muerto. La confianza del
baseline determinista ya no es 0: los retornos que no pasan por síntesis
(plazo agotado, fast-path Jev) la conservan.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Claim,
    Company,
    FinancialFact,
    NewsEvent,
    ThesisVersion,
)
from app.services.chat_service import ChatService
from app.services.chat_synthesis_service import ChatSynthesisService


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = "tenant-test"
    return session


def _company(db: Session) -> Company:
    company = Company(
        ticker="AAPL", name="Apple", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _targets_by_label(response):
    return {target.label: target for target in response.proposed_action_targets}


def test_empty_company_targets_thesis_and_marks_ingest_without_destination():
    db = _db()
    company = _company(db)
    response = ChatService()._deterministic_answer(
        db, "What is the outlook for AAPL?", "company", "AAPL"
    )
    assert f"Crear la primera tesis para {company.ticker}" in response.proposed_actions
    targets = _targets_by_label(response)
    thesis = targets[f"Crear la primera tesis para {company.ticker}"]
    assert thesis.href == "/research/AAPL/tesis"
    assert thesis.panel_action is None
    # Ingerir hechos SEC/FMP no tiene destino en la UI: la etiqueta viaja
    # pero sin target, para mostrarse como texto y no como botón muerto.
    ingest = next(a for a in response.proposed_actions if "Ingerir hechos financieros" in a)
    assert ingest not in targets
    # Toda etiqueta con destino está en proposed_actions (invariante del panel).
    assert {t.label for t in response.proposed_action_targets} <= set(response.proposed_actions)
    # Confianza del baseline: con cero fuentes es el suelo 0.2, no 0.
    assert response.confidence == pytest.approx(0.2)


def test_populated_company_targets_claims_and_news():
    db = _db()
    company = _company(db)
    db.add(FinancialFact(
        company_id=company.id, metric="revenue", value=Decimal("391000000000"),
        unit="USD", period="2025-09-27:FY", fiscal_year=2025,
        source_type="SEC", is_reported=True, confidence=Decimal("0.95"),
    ))
    db.add(ThesisVersion(
        company_id=company.id, version=3, status="published",
        thesis_markdown="# t", executive_summary="e", rating="watch",
        current_price=Decimal("150"), expected_value=Decimal("200"),
    ))
    db.add(Claim(
        company_id=company.id, statement="Margins will expand next year",
        status="unverified", confidence=Decimal("0.5"), materiality_score=6,
    ))
    db.add(NewsEvent(
        company_id=company.id, title="Apple (AAPL) presenta resultados",
        date=date(2026, 10, 16), event_type="news", requires_update=True,
    ))
    db.commit()

    response = ChatService()._deterministic_answer(db, "Revenue trend for AAPL?", "company", "AAPL")
    targets = _targets_by_label(response)
    # Con tesis ya creada no hay acción de crear tesis.
    assert not any("Crear la primera tesis" in a for a in response.proposed_actions)
    claims = targets["Revisar afirmaciones no verificadas o contradichas"]
    assert claims.href == "/research/AAPL?view=tesis"
    news = targets["Revisar cambios de tesis por noticias materiales"]
    assert news.href == "/research/news?ticker=AAPL"
    # Confianza del baseline: 0.20 + 1 hecho financiero (0.06) = 0.26.
    assert response.confidence == pytest.approx(0.26)


def test_general_path_targets_ticker_picker_and_sources():
    db = _db()
    response = ChatService()._deterministic_answer(
        db, "¿Cómo va mi cartera?", "portfolio", None
    )
    assert "Pregunta por un ticker" in response.proposed_actions
    assert "Ingiere documentos de cartera" in response.proposed_actions
    targets = _targets_by_label(response)
    assert targets["Pregunta por un ticker"].panel_action == "focus-ticker"
    assert targets["Pregunta por un ticker"].href is None
    assert targets["Ingiere documentos de cartera"].href == "/research/sources"
    assert response.confidence == pytest.approx(0.2)


def test_general_fallback_carries_targets_from_baseline():
    db = _db()
    company = _company(db)
    baseline = ChatService()._deterministic_answer(
        db, "What is the outlook for AAPL?", "company", "AAPL"
    )
    assert baseline.proposed_action_targets
    fallback = ChatSynthesisService._general_fallback(baseline, reason="test")
    assert fallback.proposed_actions == baseline.proposed_actions
    assert [t.label for t in fallback.proposed_action_targets] == [
        t.label for t in baseline.proposed_action_targets
    ]
    assert fallback.proposed_action_targets[0].href == "/research/AAPL/tesis"
