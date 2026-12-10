"""Herramienta de índices del Cerebro: niveles en vivo con fuente y fecha.

Se verifica el enrutado (índice concreto, conjunto por defecto, exclusiones
de régimen/cripto/empresa), la composición de la respuesta (nivel con
variación, marca temporal, sesión y fuente), el índice caído declarado y el
fail-closed: sin niveles del proveedor, nada inventado.
"""

from __future__ import annotations

import asyncio

import pytest

from app.core import i18n
from app.services import brain_index_tools
from app.services.brain_index_tools import answer_index_question
from app.services.brain_live_tools import LIVE_FAILURES
from app.services.extended_quote_service import ExtendedQuote

NOW = 1_781_000_000


def quote(symbol: str, *, price=11234.5, change=0.42, status="available", session="regular"):
    return ExtendedQuote(
        ticker=symbol,
        status=status,
        session=session,
        price=price,
        timestamp=NOW,
        currency="EUR",
        source="Yahoo Finance",
        fetched_at=NOW,
        change_percent=change,
    )


class FakeQuotes:
    """Sustituto del servicio de cotizaciones: niveles fijos sin red."""

    calls: list[str] = []
    down: set[str] = set()

    async def get(self, symbol: str) -> ExtendedQuote:
        FakeQuotes.calls.append(symbol)
        if symbol in FakeQuotes.down:
            raise RuntimeError(f"{symbol} caído en el test")
        prices = {"^IBEX": 11234.5, "^STOXX50E": 5123.25, "^GSPC": 6789.0, "^IXIC": 22345.75}
        return quote(symbol, price=prices.get(symbol, 1000.0))


@pytest.fixture(autouse=True)
def fake_provider(monkeypatch):
    monkeypatch.setattr(brain_index_tools, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(brain_index_tools, "extended_quote_service", FakeQuotes())
    FakeQuotes.calls = []
    FakeQuotes.down = set()


def run(question: str):
    return asyncio.run(answer_index_question(question))


# --- Enrutado ---------------------------------------------------------------


def test_pregunta_sin_indice_no_enruta():
    assert run("¿cómo está el mercado hoy?") is None
    assert run("¿a cómo está ASTS?") is None


def test_regimen_y_riesgo_excluidos():
    assert run("¿cómo va el régimen del S&P 500?") is None
    assert run("¿hay riesgo en el IBEX?") is None


def test_cripto_excluida():
    assert run("¿cómo va el bitcoin frente al nasdaq?") is None


def test_sin_intencion_de_nivel_no_enruta():
    assert run("¿qué empresas componen el IBEX?") is None


# --- Respuesta en vivo --------------------------------------------------------


def test_ibex_con_nivel_fecha_y_fuente():
    answer = run("¿cómo va el IBEX?")
    assert answer is not None
    assert answer.model == "deterministic"
    assert answer.prompt_version == "brain-index-v1"
    assert answer.llm_trace["path"] == "index_live"
    assert "IBEX 35" in answer.answer
    assert "11 234,50 puntos" in answer.answer
    assert "+0,42 %" in answer.answer
    assert "Yahoo Finance" in answer.answer
    assert answer.sources and "finance.yahoo.com/quote/%5EIBEX" in answer.sources[0]["url"]
    assert FakeQuotes.calls == ["^IBEX"]


def test_sp500_en_ingles(monkeypatch):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = run("how is the S&P 500 doing?")
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert "S&P 500" in answer.answer
    assert "6,789.00 points" in answer.answer
    assert "+0.42 %" in answer.answer


def test_generico_trae_el_conjunto_por_defecto():
    answer = run("¿cómo van los índices?")
    assert answer is not None
    assert FakeQuotes.calls == ["^IBEX", "^STOXX50E", "^GSPC", "^IXIC"]
    for name in ("IBEX 35", "EuroStoxx 50", "S&P 500", "Nasdaq Composite"):
        assert name in answer.answer
    assert len(answer.sources) == 4


def test_dos_indices_nombrados():
    answer = run("¿cómo van el DAX y el NASDAQ?")
    assert answer is not None
    assert FakeQuotes.calls == ["^IXIC", "^GDAXI"]
    assert "DAX" in answer.answer and "Nasdaq Composite" in answer.answer


def test_indice_caido_se_declara():
    FakeQuotes.down = {"^GSPC"}
    answer = run("¿cómo van el IBEX y el S&P?")
    assert answer is not None
    assert "IBEX 35" in answer.answer
    assert "S&P 500" in answer.answer
    assert "el proveedor no ha respondido" in answer.answer
    # El nivel del índice caído no se inventa.
    assert "6,789" not in answer.answer.split("S&P 500")[1]


def test_todos_caidos_fail_closed():
    FakeQuotes.down = {"^IBEX"}
    failures: list[str] = []
    token = LIVE_FAILURES.set(failures)
    try:
        assert run("¿cómo va el IBEX?") is None
    finally:
        LIVE_FAILURES.reset(token)
    assert failures == ["las cotizaciones de índices"]


def test_mercado_cerrado_se_declara():
    class ClosedQuotes(FakeQuotes):
        async def get(self, symbol: str) -> ExtendedQuote:
            return quote(symbol, session="cerrado")

    import app.services.brain_index_tools as mod

    original = mod.extended_quote_service
    mod.extended_quote_service = ClosedQuotes()
    try:
        answer = run("¿cómo va el IBEX?")
    finally:
        mod.extended_quote_service = original
    assert answer is not None
    assert "mercado cerrado" in answer.answer


# --- Cableado en el chat ------------------------------------------------------


def test_cableado_en_chat_service():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "services" / "chat_service.py").read_text()
    assert "answer_index_question" in source


# --- Pins de veracidad y enrutado (NO-FAV auditor 2026-12-10) ----------------


def test_nivel_retrasado_se_declara():
    class DelayedQuotes(FakeQuotes):
        async def get(self, symbol: str) -> ExtendedQuote:
            return quote(symbol, status="retrasado")

    import app.services.brain_index_tools as mod

    original = mod.extended_quote_service
    mod.extended_quote_service = DelayedQuotes()
    try:
        answer = run("¿cómo va el IBEX?")
    finally:
        mod.extended_quote_service = original
    assert answer is not None
    assert "Cotización con retraso." in answer.answer


def test_frente_y_por_que_no_enrutan():
    # Comparativa o causal: el nivel suelto no responde esa pregunta.
    assert run("¿cómo va Apple frente al S&P 500?") is None
    assert run("how is Apple doing against the nasdaq?") is None
    assert run("¿por qué sube el IBEX?") is None
    assert run("why is the S&P 500 down?") is None


def test_sin_marca_temporal_no_se_muestra_cifra():
    # M6: una cotización sin timestamp no puede aparecer (nunca sin fecha).
    class NoTimestamp(FakeQuotes):
        async def get(self, symbol: str) -> ExtendedQuote:
            q = quote(symbol)
            return q.model_copy(update={"timestamp": None})

    import app.services.brain_index_tools as mod

    original = mod.extended_quote_service
    mod.extended_quote_service = NoTimestamp()
    failures: list[str] = []
    token = LIVE_FAILURES.set(failures)
    try:
        assert run("¿cómo va el IBEX?") is None
    finally:
        LIVE_FAILURES.reset(token)
        mod.extended_quote_service = original
    assert failures


def test_status_unavailable_no_se_muestra_aunque_traiga_precio():
    # M5: status unavailable descarta el dato aunque traiga precio y fecha.
    class Unavailable(FakeQuotes):
        async def get(self, symbol: str) -> ExtendedQuote:
            return quote(symbol, status="unavailable")

    import app.services.brain_index_tools as mod

    original = mod.extended_quote_service
    mod.extended_quote_service = Unavailable()
    try:
        assert run("¿cómo va el IBEX?") is None
    finally:
        mod.extended_quote_service = original
