"""Chat: «¿Qué tesis activas tengo?» resume y prioriza, no vuelca cientos.

Re-test 2026-12-20 (Cerebro 3/10): con 733 tesis publicadas la respuesta
las listaba todas sin resumir, adjuntaba una fuente por tesis (el contador
anunciaba cientos y la interfaz solo mostraba 24) y la traza pintaba el
nombre interno «ruta: portfolio_theses». Ahora: total, las 10 prioritarias
(empresas en cartera por valor de la posición, después publicación más
reciente), cuántas quedan, fuentes solo de lo mostrado y traza legible.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Position, ThesisVersion
from app.services.brain_tool_trace import build_tool_trace
from app.services.chat_service import ChatService


class _NoLLM:
    name = "no-llm"

    async def complete(self, *a, **k):
        raise AssertionError("las tesis guardadas no deben pasar por el LLM")


def _session(published: int, positions: dict[str, str] | None = None) -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = 1
    for index in range(published):
        ticker = f"T{index:02d}"
        company = Company(ticker=ticker, name=f"{ticker} Inc", exchange="NYSE",
                          company_type="platform", valuation_model="unassigned",
                          currency="USD")
        session.add(company)
        session.flush()
        session.add(ThesisVersion(tenant_id=1, company_id=company.id, version=1,
                                  status="published", thesis_markdown="# Tesis",
                                  executive_summary="Resumen"))
        if positions and ticker in positions:
            session.add(Position(tenant_id=1, company_id=company.id,
                                 quantity=Decimal("10"),
                                 market_value_base=Decimal(positions[ticker])))
    session.commit()
    return session


def _ask(session: Session, question: str = "¿Qué tesis activas tengo?"):
    return asyncio.run(ChatService(provider=_NoLLM()).answer(session, question, "global", None))


def test_muchas_tesis_se_resumen_y_priorizan_por_cartera():
    session = _session(30, positions={"T29": "90000", "T25": "5000"})
    response = _ask(session)
    assert response.llm_trace["path"] == "portfolio_theses"
    assert "Tienes 30 tesis activas" in response.answer
    assert "y 20 tesis activas más" in response.answer
    shown = [line for line in response.answer.splitlines() if "(publicada)" in line]
    assert len(shown) == 10
    # Primero las empresas en cartera, por valor de la posición.
    assert shown[0].startswith("- T29:")
    assert shown[1].startswith("- T25:")
    # Fuentes solo de lo mostrado: el contador cuadra con lo visible.
    assert len(response.sources) == 10
    trace = build_tool_trace(response, [])
    assert [entry["tool"] for entry in trace] == ["Datos guardados", "Fuentes citadas"]
    assert "10 fuentes visibles" in trace[1]["result"]
    assert "ruta:" not in str(trace)
    assert "portfolio_theses" not in str(trace)


def test_pocas_tesis_se_listan_todas_sin_resumen():
    response = _ask(_session(3))
    assert response.answer.startswith("Tesis activas (última publicada por empresa):")
    assert "prioritarias" not in response.answer
    for ticker in ("T00", "T01", "T02"):
        assert f"- {ticker}: tesis v1 (publicada)." in response.answer
    assert len(response.sources) == 3


def test_contador_de_fuentes_es_el_visible_con_tope_y_sin_duplicados():
    class FakeResponse:
        llm_trace = {"path": "portfolio_theses"}
        model = "deterministic"
        sources = (
            [{"type": "thesis_version", "id": i, "title": f"Tesis T{i}"} for i in range(100)]
            + [{"type": "thesis_version", "id": 0, "title": "Tesis T0"}]
        )
        context = {}

    trace = build_tool_trace(FakeResponse(), [])
    assert trace[0]["tool"] == "Datos guardados"
    assert "24 fuentes visibles" in trace[1]["result"]
    assert "ruta:" not in str(trace)
