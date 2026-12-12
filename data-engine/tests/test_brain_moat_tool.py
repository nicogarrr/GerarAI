"""Cerebro/expertos: marco MOAT V2 guardado, con checks y abstención."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, CalculatedMetric, Company
from app.services.brain_moat_tool import answer_moat_question, moat_context
from app.services.expert_team import RunContext, build_tools

CHECKS = [
    {"check": "fcf_margin_5y_gt_5pct", "metric": "fcf_margin_5y", "value": "0.21",
     "threshold": "0.05", "passed": True, "source_fact_ids": [11, 12]},
    {"check": "net_margin_5y_gt_15pct", "metric": "net_margin_5y", "value": "0.36",
     "threshold": "0.15", "passed": True, "source_fact_ids": [13]},
    {"check": "roic_gt_wacc", "metric": "roic", "value": None, "threshold": "0.08",
     "passed": None, "reason": "missing_inputs"},
]


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        msft = Company(ticker="MSFT", name="Microsoft", exchange="NASDAQ", currency="USD", company_type="operating", valuation_model="dcf")
        session.add(msft)
        session.flush()
        session.add(
            CalculatedMetric(
                tenant_id=1, company_id=msft.id, metric="quality_moat_score_v2",
                value=Decimal("2"), unit="score", period="FY2025", fiscal_year=2025,
                status="partial", definition_version="MARCO_V2", formula="checks",
                source_fact_ids=[11, 12, 13],
                calculation_trace={"checks": CHECKS, "score_comparable": True,
                                   "interpretation": "Diagnóstico de calidad financiera."},
            )
        )
        session.commit()
        yield session, msft


def test_contexto_estructurado_con_checks_y_citas(db) -> None:
    session, msft = db
    ctx = moat_context(session, 1, msft)
    assert ctx["status"] == "partial"
    assert ctx["score"] == 2.0
    assert (ctx["checks_total"], ctx["checks_evaluable"], ctx["checks_passed"]) == (3, 2, 2)
    assert ctx["checks"][0]["source_fact_ids"] == [11, 12]
    assert ctx["checks"][2]["passed"] is None
    assert ctx["source_fact_ids"] == [11, 12, 13]


def test_otro_tenant_no_ve_el_score(db) -> None:
    session, msft = db
    ctx = moat_context(session, 2, msft)
    assert ctx["status"] == "sin_datos" and ctx["score"] is None


def test_chat_responde_con_score_checks_y_no_evaluables(db) -> None:
    session, msft = db
    answer = answer_moat_question(session, "¿Qué moat tiene MSFT?", 1, msft)
    assert answer is not None
    assert "MOAT V2 2" in answer.answer
    assert "Margen FCF 5 años" in answer.answer and "superado" in answer.answer
    assert "ROIC > WACC: no evaluable" in answer.answer
    assert "[financial_fact:11,12]" in answer.answer
    assert "no demuestra un foso" in answer.answer


def test_chat_sin_dato_se_abstiene_declarado(db) -> None:
    session, msft = db
    answer = answer_moat_question(session, "¿Tiene foso MSFT?", 2, msft)
    assert answer is not None
    assert "no es evaluable" in answer.answer and "no doy ningún score" in answer.answer


def test_concepto_y_sin_empresa_no_roban_la_pregunta(db) -> None:
    session, msft = db
    assert answer_moat_question(session, "¿Qué es un moat?", 1, msft) is None
    assert answer_moat_question(session, "¿Qué empresas tienen moat?", 1, None) is None
    assert answer_moat_question(session, "precio de MSFT", 1, msft) is None


def test_expertos_leen_moat_con_cita(db) -> None:
    session, msft = db
    out = build_tools(session)["moat_quality"].fn(
        RunContext(tenant_id=1, ticker="MSFT", question="moat")
    )
    assert out is not None
    assert out.source["table"] == "calculated_metrics"
    assert out.data["score"] == 2.0
    assert out.data["checks_evaluable"] == 2
