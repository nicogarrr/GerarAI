"""Precedencia conceptual en las rutas en vivo (earnings, IPO, macro).

«Qué es X» pide la definición del glosario, no un volcado en vivo. Cada
caso usa un espía en el proveedor: la ruta se «hace cargo» solo si llegó a
pedir datos. Los controles negativos fijan que las preguntas de DATO
siguen en vivo (incluido «what is the ECB rate?» y la letra del Tesoro).
"""

from __future__ import annotations

import asyncio

import pytest

from app.services import brain_concept_guard, brain_dividends_tool
from app.services import brain_earnings_tool as earnings
from app.services import brain_ipo_tool as ipo
from app.services import brain_macro_tools as macro

CONCEPT = {
    "earn": [
        "qué son los earnings",
        "qué es un earnings call",
        "qué es earnings per share",
        "qué es el earnings yield",
        "qué es la temporada de earnings",
        "qué son los resultados trimestrales",
        "qué es el calendario de resultados",
        "What does earnings call mean?",
        "definition of earnings per share",
    ],
    "ipo": ["qué es la OPV", "qué es una IPO", "qué es la salida a bolsa", "meaning of IPO"],
    "macro": [
        "qué es el BCE",
        "qué es el euribor hipotecario",
        "qué es la curva de tipos invertida",
        "qué es el bono del tesoro",
    ],
}
LIVE = {
    "earn": [
        "¿qué empresas presentan resultados esta semana?",
        "earnings this week",
        "¿cuándo hay resultados hoy?",
    ],
    "ipo": ["salidas a bolsa esta semana", "IPOs this month"],
    "macro": [
        "¿a cuánto están los tipos del BCE?",
        "what is the ECB rate?",
        "curva de tipos del tesoro hoy",
        "¿qué es la letra del tesoro?",
        "qué son las letras del Tesoro",
    ],
}


@pytest.fixture
def spy(monkeypatch):
    calls: list[str] = []

    async def fe(*a, **k):
        calls.append("e")
        return {"status": "unavailable"}

    async def fi(*a, **k):
        calls.append("i")
        return {"status": "unavailable"}

    def rf(spec):
        async def f():
            calls.append("m")
            return None

        return f

    monkeypatch.setattr(earnings, "fetch_earnings_range", fe)
    monkeypatch.setattr(ipo, "fetch_ipo_month", fi)
    monkeypatch.setattr(macro, "resolve_fetcher", rf)
    for mod in (earnings, ipo, macro):
        monkeypatch.setattr(mod, "_live_calls_allowed", lambda: True)
    return calls


def _route(kind: str, question: str):
    fn = {
        "earn": earnings.answer_earnings_calendar_question,
        "ipo": ipo.answer_ipo_calendar_question,
        "macro": macro.answer_macro_question,
    }[kind]
    return asyncio.run(fn(question))


@pytest.mark.parametrize(("kind", "question"), [(k, q) for k, qs in CONCEPT.items() for q in qs])
def test_pregunta_conceptual_no_toca_la_fuente_en_vivo(spy, kind, question):
    assert _route(kind, question) is None
    assert spy == []


@pytest.mark.parametrize(("kind", "question"), [(k, q) for k, qs in LIVE.items() for q in qs])
def test_pregunta_de_dato_sigue_en_vivo(spy, kind, question):
    _route(kind, question)
    assert spy != []


def test_guarda_identica_a_la_de_dividendos():
    # Una sola definición de «pregunta conceptual» en todo el cerebro.
    assert brain_concept_guard.CONCEPT_RE.pattern == brain_dividends_tool._CONCEPT_RE.pattern


def test_is_conceptual_vacio_y_en_ingles():
    assert brain_concept_guard.is_conceptual("") is False
    assert brain_concept_guard.is_conceptual(None) is False  # type: ignore[arg-type]
    assert brain_concept_guard.is_conceptual("what is the Fed rate?") is False
    assert brain_concept_guard.is_conceptual("what does yield curve inversion mean") is True
