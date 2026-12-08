"""Nota del marco de calidad (P3): resultados e inversión, huecos declarados.

La pregunta real de Nico: «analiza ASTS a precio actual, nota». La nota de
resultados y la de inversión se dan por separado; cada criterio sin datos se
declara en huecos y si nada es medible se dice, nunca se inventa la cifra.
"""

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, FinancialFact
from app.models.entities import Base
from app.services.brain_fundamental_verdict_tool import (
    _is_score_ask,
    answer_fundamental_verdict_question,
)
from app.services.chat_service import ChatService


class _LLMCaido:
    name = "caido"

    async def complete(self, request):
        raise RuntimeError("proveedor caido")


VALORES = {
    "revenue": "1000",
    "free_cash_flow": "100",
    "net_income": "200",
    "total_equity": "1000",
    "total_assets": "2000",
    "operating_income": "300",
    "total_debt": "500",
    "cash_and_equivalents": "100",
    "ebitda": "350",
    "net_debt": "400",
}


def _facts(db, company, *, tenant=1, valores=None, anos=range(2021, 2026), market_cap=True):
    for y in anos:
        for metric, value in (valores or VALORES).items():
            db.add(
                FinancialFact(
                    company_id=company.id,
                    tenant_id=tenant,
                    metric=metric,
                    value=Decimal(value),
                    unit="USD",
                    period=f"FY{y}",
                    fiscal_year=y,
                    fiscal_quarter="FY",
                    source_type="test_metric",
                    is_reported=True,
                    confidence=Decimal("0.90"),
                )
            )
    if market_cap:
        db.add(
            FinancialFact(
                company_id=company.id,
                tenant_id=tenant,
                metric="market_cap",
                value=Decimal("1000"),
                unit="USD",
                period="FY2025",
                fiscal_year=2025,
                fiscal_quarter="FY",
                source_type="test_metric",
                is_reported=True,
                confidence=Decimal("0.90"),
            )
        )
    db.commit()


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.add(
            Company(
                ticker="ASTS",
                name="AST SpaceMobile",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        session.commit()
        yield session


# --- routing ---------------------------------------------------------------


def test_routing_positivos():
    assert _is_score_ask("qué nota le pones a los resultados de ASTS")
    assert _is_score_ask("analiza ASTS a precio actual nota")
    assert _is_score_ask("analiza asts al precio actual nota")
    assert _is_score_ask("dame la nota final de ASTS")
    assert _is_score_ask("marco de calidad de ASTS")
    assert _is_score_ask("ponle nota a ASTS")


def test_routing_negativos():
    assert not _is_score_ask("nota de prensa de ASTS")
    assert not _is_score_ask("toma nota de ASTS: comprar más si baja")
    assert not _is_score_ask("¿qué régimen hay de mercado?")


def test_none_sin_ask(db):
    assert answer_fundamental_verdict_question(db, "¿cómo está el mercado?") is None


def test_none_pregunta_de_concepto(db):
    assert answer_fundamental_verdict_question(db, "qué es el marco de calidad de ASTS") is None


def test_none_sin_compania(db):
    assert answer_fundamental_verdict_question(db, "qué nota le pones a los resultados") is None


# --- nota de resultados ----------------------------------------------------


def test_nota_resultados_exacta_y_hueco_wacc(db):
    _facts(db, db.query(Company).one())
    resp = answer_fundamental_verdict_question(db, "qué nota le pones a los resultados de ASTS")
    assert resp is not None
    assert "Nota: 8.3/10 (5/6 criterios medibles superados)" in resp.answer
    assert "Margen neto medio" in resp.answer and "20,00 %" in resp.answer
    assert "ROE medio" in resp.answer and "ROA medio" in resp.answer
    assert "Deuda neta / EBITDA: 1,14x" in resp.answer
    assert "✘ Crecimiento de ventas" in resp.answer  # ingresos planos en el fixture
    assert "ROIC > WACC: sin datos" in resp.answer and "falta el WACC" in resp.answer
    assert "Confianza: 0,80" in resp.answer
    assert "Nota de inversión" not in resp.answer  # solo resultados


def test_nota_inversion_con_fcf_yield(db):
    _facts(db, db.query(Company).one())
    resp = answer_fundamental_verdict_question(db, "analiza ASTS a precio actual nota")
    assert resp is not None
    assert "Nota de inversión" in resp.answer
    assert "✔ FCF yield a precio actual: 10,00 %" in resp.answer
    assert "Nota de resultados" not in resp.answer  # solo inversión


def test_nota_generica_da_las_dos(db):
    _facts(db, db.query(Company).one())
    resp = answer_fundamental_verdict_question(db, "qué nota le pones a ASTS")
    assert "Nota de resultados" in resp.answer and "Nota de inversión" in resp.answer


def test_sin_datos_no_inventa_la_nota(db):
    resp = answer_fundamental_verdict_question(db, "qué nota le pones a los resultados de ASTS")
    assert resp is not None
    assert "No puedo poner nota" in resp.answer
    assert "/10" not in resp.answer


def test_sin_market_cap_fcf_yield_declarado(db):
    _facts(db, db.query(Company).one(), market_cap=False)
    resp = answer_fundamental_verdict_question(db, "analiza ASTS a precio actual nota")
    assert "FCF yield a precio actual: sin datos" in resp.answer
    assert "market cap" in resp.answer


def test_ebitda_negativo_nd_declarado(db):
    valores = dict(VALORES, ebitda="-50", net_debt="400")
    _facts(db, db.query(Company).one(), valores=valores)
    resp = answer_fundamental_verdict_question(db, "qué nota le pones a los resultados de ASTS")
    assert "Deuda neta / EBITDA: sin datos" in resp.answer


def test_hechos_de_otro_tenant_no_cuentan(db):
    # Las filas del tenant 2 se escriben con SU contexto; con la sesión del
    # tenant 1 la herramienta sigue sin ver datos y declara el hueco.
    db.info["tenant_id"] = 2
    _facts(db, db.query(Company).one(), tenant=2)
    db.info["tenant_id"] = 1
    resp = answer_fundamental_verdict_question(db, "qué nota le pones a los resultados de ASTS")
    assert "No puedo poner nota" in resp.answer


# --- wiring ----------------------------------------------------------------


def test_chat_responde_la_nota_sin_llm(db):
    _facts(db, db.query(Company).one())
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "qué nota le pones a los resultados de ASTS", "portfolio", None, use_jev=False
        )
    )
    assert "Nota: 8.3/10" in response.answer
    assert response.llm_trace["path"] == "fundamental_verdict"
    assert response.llm_trace["provider_calls"] == 0


def test_roic_mayor_que_wacc_cuando_hay_wacc(db):
    # WACC = rf 4% + beta 1 * erp 5% = 9% < ROIC 16,9% -> el criterio pasa.
    company = db.query(Company).one()
    _facts(db, company, market_cap=False)
    # El cruce equity/deuda del WACC exige provenance absoluta (SEC/FMP/...):
    # con fuentes de test genericas se declara inconsistente (fail-closed).
    for metric, value in (("market_cap", "10000"), ("total_debt", "500")):
        db.add(
            FinancialFact(
                company_id=company.id,
                tenant_id=1,
                metric=metric,
                value=Decimal(value),
                unit="USD",
                period="FY2025",
                fiscal_year=2025,
                fiscal_quarter="FY",
                source_type="SEC",
                is_reported=True,
                confidence=Decimal("0.90"),
            )
        )
    for metric, value, unit in (
        ("risk_free_rate", "0.04", "decimal"),
        ("beta", "1.0", "ratio"),
        ("equity_risk_premium", "0.05", "decimal"),
        ("cost_of_debt", "0.06", "decimal"),
        ("tax_rate", "0.25", "decimal"),
        ("country_risk_premium", "0", "decimal"),
    ):
        db.add(
            FinancialFact(
                company_id=company.id,
                tenant_id=1,
                metric=metric,
                value=Decimal(value),
                unit=unit,
                period="FY2025",
                fiscal_year=2025,
                fiscal_quarter="FY",
                source_type="test_metric",
                is_reported=True,
                confidence=Decimal("0.90"),
            )
        )
    db.commit()
    resp = answer_fundamental_verdict_question(db, "qué nota le pones a los resultados de ASTS")
    assert "✔ ROIC > WACC" in resp.answer
    assert "Nota: 8.6/10 (6/7 criterios medibles superados)" in resp.answer


def test_consistencia_justo_4_de_5_pasa(db):
    # Borde del marco: exactamente 4 de 5 ejercicios en beneficio SI cumple.
    company = db.query(Company).one()
    for y in range(2021, 2026):
        for metric, value in VALORES.items():
            v = "-100" if metric == "net_income" and y == 2021 else value
            db.add(
                FinancialFact(
                    company_id=company.id,
                    tenant_id=1,
                    metric=metric,
                    value=Decimal(v),
                    unit="USD",
                    period=f"FY{y}",
                    fiscal_year=y,
                    fiscal_quarter="FY",
                    source_type="test_metric",
                    is_reported=True,
                    confidence=Decimal("0.90"),
                )
            )
    db.commit()
    resp = answer_fundamental_verdict_question(db, "qué nota le pones a los resultados de ASTS")
    assert "✔ Beneficio en 4 de los últimos 5 años" in resp.answer


def test_ventas_a_la_baja_no_pasan(db):
    company = db.query(Company).one()
    for y in range(2021, 2026):
        for metric, value in VALORES.items():
            v = str(2000 - 200 * (y - 2021)) if metric == "revenue" else value
            db.add(
                FinancialFact(
                    company_id=company.id,
                    tenant_id=1,
                    metric=metric,
                    value=Decimal(v),
                    unit="USD",
                    period=f"FY{y}",
                    fiscal_year=y,
                    fiscal_quarter="FY",
                    source_type="test_metric",
                    is_reported=True,
                    confidence=Decimal("0.90"),
                )
            )
    db.commit()
    resp = answer_fundamental_verdict_question(db, "qué nota le pones a los resultados de ASTS")
    assert "✘ Crecimiento de ventas" in resp.answer
    assert "Nota: 6.7/10 (4/6 criterios medibles superados)" in resp.answer


def test_toma_nota_final_no_enruta():
    # «toma nota final de ASTS: vender si baja» pide recordar, no una nota.
    assert not _is_score_ask("toma nota final de ASTS: vender si baja de 20")
