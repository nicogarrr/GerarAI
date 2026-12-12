"""Cerebro: contraste EDGAR/Yahoo declarado en el chat, sin promediar."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, FinancialFact
from app.services.brain_contrast_tool import answer_contrast_question


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        msft = Company(
            ticker="MSFT", name="Microsoft", exchange="NASDAQ", currency="USD",
            company_type="operating", valuation_model="dcf",
        )
        session.add(msft)
        session.flush()
        common = dict(
            tenant_id=1, company_id=msft.id, unit="USD", period="2025-06-30:FY",
            fiscal_year=2025, fiscal_quarter="FY", is_reported=True,
        )
        session.add_all(
            [
                FinancialFact(metric="revenue", value=245_000, source_type="SEC",
                              filed=date(2025, 7, 30), accession_number="0000950170-25-100235", **common),
                # Testigo Yahoo discrepa >2 %: en revisión, manda EDGAR.
                FinancialFact(metric="revenue", value=230_000, source_type="YAHOO_FUNDAMENTALS", **common),
                FinancialFact(metric="net_income", value=100_000, source_type="SEC",
                              filed=date(2025, 7, 30), accession_number="0000950170-25-100235", **common),
                FinancialFact(metric="net_income", value=100_500, source_type="YAHOO_FUNDAMENTALS", **common),
            ]
        )
        session.commit()
        yield session, msft


def test_chat_declara_en_revision_y_confirmado(db) -> None:
    session, msft = db
    answer = answer_contrast_question(
        session, "¿Coinciden las fuentes EDGAR y Yahoo en MSFT?", 1, msft
    )
    assert answer is not None
    assert "Ingresos: EN REVISIÓN" in answer.answer
    assert "245.000 USD" in answer.answer and "230.000 USD" in answer.answer
    assert "accession 0000950170-25-100235" in answer.answer
    assert "sin promediar" in answer.answer
    assert "Beneficio neto: confirmado por ambas fuentes" in answer.answer
    # Sin testigo no se finge contraste.
    assert "Deuda total: sin datos" in answer.answer


def test_otra_pregunta_o_sin_empresa_no_roba(db) -> None:
    session, msft = db
    assert answer_contrast_question(session, "precio de MSFT", 1, msft) is None
    assert answer_contrast_question(session, "contraste de fuentes", 1, None) is None
