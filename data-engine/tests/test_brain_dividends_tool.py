"""Tests de la herramienta del calendario de dividendos.

Cada guardia tiene un test que falla si se quita (mutante muerto):
enrutado (palabra dividendo + temporal/lista), exclusiones (cuenta/
cartera, «me pagan», compraventa), resolución temporal fail-closed
(compartida con earnings), degradación (unavailable → None + aviso en
vivo; partial → se declara; copia guardada → se declara) y formato
(importe con fecha, fecha de pago, «y N más», cita NASDAQ).
"""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from app.core import i18n
from app.services import brain_dividends_tool
from app.services.brain_dividends_tool import answer_dividend_calendar_question
from app.services.brain_live_tools import LIVE_FAILURES

HOY = date(2026, 12, 10)  # jueves


def _event(symbol: str, company: str, day: date = HOY, **extra) -> dict:
    base = {
        "symbol": symbol,
        "company": company,
        "date": day.isoformat(),
        "ex_date": day.isoformat(),
        "payment_date": None,
        "record_date": day.isoformat(),
        "amount": None,
    }
    base.update(extra)
    return base


def _range_ok(events: list[dict] | None = None, **extra) -> dict:
    result = {
        "status": "ok",
        "desde": HOY.isoformat(),
        "hasta": HOY.isoformat(),
        "count": len(events or []),
        "events": events or [],
        "errors": [],
        "stale_days": [],
    }
    result.update(extra)
    return result


@pytest.fixture
def live_ok(monkeypatch):
    monkeypatch.setattr(brain_dividends_tool, "_live_calls_allowed", lambda: True)

    async def _fake(desde, hasta):
        return _range_ok([_event("AUBN", "Auburn National", amount=0.27, payment_date="2026-12-28")])

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", _fake)


def test_sin_palabra_dividendo_no_enruta(live_ok):
    assert asyncio.run(answer_dividend_calendar_question("¿qué resultados hay hoy?", today=HOY)) is None


def test_sin_temporal_ni_lista_no_enruta(live_ok):
    assert asyncio.run(answer_dividend_calendar_question("¿dividendos?")) is None


def test_mis_dividendos_es_ruta_cuenta(live_ok):
    assert (
        asyncio.run(answer_dividend_calendar_question("¿qué dividendos me pagan esta semana?", today=HOY))
        is None
    )


def test_dividendos_de_cartera_es_ruta_cuenta(live_ok):
    assert (
        asyncio.run(
            answer_dividend_calendar_question("¿qué dividendos hay en mi cartera esta semana?", today=HOY)
        )
        is None
    )


def test_cobro_es_ruta_cuenta(live_ok):
    assert asyncio.run(answer_dividend_calendar_question("¿qué dividendos cobro mañana?", today=HOY)) is None


def test_compraventa_no_es_calendario(live_ok):
    assert (
        asyncio.run(answer_dividend_calendar_question("¿compro antes del dividendo de mañana?", today=HOY))
        is None
    )


def test_dia_de_semana_sin_fecha_fail_closed(live_ok):
    assert (
        asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay el viernes?", today=HOY)) is None
    )


def test_cuando_sin_fecha_fail_closed(live_ok):
    assert asyncio.run(answer_dividend_calendar_question("¿cuándo hay dividendos?", today=HOY)) is None


def test_hoy_responde_con_fecha_importe_y_cita(live_ok):
    response = asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay hoy?", today=HOY))
    assert response is not None
    assert "jueves 10 dic 2026" in response.answer
    assert "AUBN" in response.answer and "0.27 USD" in response.answer
    assert "pago lunes 28 dic 2026" in response.answer
    assert response.sources[0]["url"] == "https://www.nasdaq.com/market-activity/dividends"
    assert response.llm_trace["path"] == "dividend_calendar_live"


def test_esta_semana_hasta_domingo(monkeypatch, live_ok):
    seen: list[tuple[date, date]] = []

    async def fake_range(desde: date, hasta: date) -> dict:
        seen.append((desde, hasta))
        return _range_ok(desde=desde.isoformat(), hasta=hasta.isoformat())

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", fake_range)
    response = asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay esta semana?", today=HOY))
    assert response is not None
    assert seen == [(HOY, date(2026, 12, 13))]


def test_manana_resuelve_mas_uno(monkeypatch, live_ok):
    seen: list[tuple[date, date]] = []

    async def fake_range(desde: date, hasta: date) -> dict:
        seen.append((desde, hasta))
        return _range_ok(desde=desde.isoformat(), hasta=hasta.isoformat())

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", fake_range)
    response = asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay mañana?", today=HOY))
    assert response is not None
    assert seen == [(date(2026, 12, 11), date(2026, 12, 11))]


def test_dia_sin_eventos_lo_dice_con_fecha(live_ok, monkeypatch):
    async def _fake_empty(desde, hasta):
        return _range_ok([])

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", _fake_empty)
    response = asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay hoy?", today=HOY))
    assert response is not None
    assert "No hay fechas ex-dividendo" in response.answer
    assert "jueves 10 dic 2026" in response.answer
    assert response.sources


def test_unavailable_fail_closed_y_avisa_en_vivo(monkeypatch, live_ok):
    async def _fake_down(desde, hasta):
        return _range_ok([], status="unavailable")

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", _fake_down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay hoy?", today=HOY)) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario de dividendos de NASDAQ"]


def test_partial_declara_el_dia_que_falta(live_ok, monkeypatch):
    async def fake_range(desde: date, hasta: date) -> dict:
        return _range_ok(
            [_event("AUBN", "Auburn National", amount=0.27)],
            status="partial",
            errors=["2026-12-11: calendario no disponible"],
        )

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", fake_range)
    response = asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay esta semana?", today=HOY))
    assert response is not None
    assert "AUBN" in response.answer
    assert "NASDAQ no respondió para 2026-12-11" in response.answer


def test_copia_guardada_se_declara(live_ok, monkeypatch):
    async def fake_range(desde: date, hasta: date) -> dict:
        return _range_ok(
            [_event("AUBN", "Auburn National", amount=0.27)],
            status="partial",
            errors=["2026-12-10: copia guardada hace más de una hora; actualización pendiente o fallida."],
            stale_days=["2026-12-10"],
        )

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", fake_range)
    response = asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay hoy?", today=HOY))
    assert response is not None
    assert "copia guardada hace más de una hora" in response.answer
    assert "no respondió" not in response.answer


def test_mas_de_cinco_por_dia_se_resume(live_ok, monkeypatch):
    events = [_event(f"T{i}", f"Company {i}", amount=10.0 - i) for i in range(7)]

    async def _fake_events(desde, hasta):
        return _range_ok(events)

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", _fake_events)
    response = asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay hoy?", today=HOY))
    assert response is not None
    assert "y 2 más" in response.answer
    assert "T6" not in response.answer


def test_orden_por_importe(live_ok, monkeypatch):
    events = [
        _event("LOW", "Low Co", amount=0.01),
        _event("HIGH", "High Co", amount=2.5),
    ]

    async def _fake_events(desde, hasta):
        return _range_ok(events)

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", _fake_events)
    response = asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay hoy?", today=HOY))
    assert response is not None
    assert response.answer.index("HIGH") < response.answer.index("LOW")


def test_sin_importe_no_se_inventa(live_ok, monkeypatch):
    async def _fake_events(desde, hasta):
        return _range_ok([_event("NOCASH", "No Cash Co", amount=None)])

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", _fake_events)
    response = asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay hoy?", today=HOY))
    assert response is not None
    assert "NOCASH" in response.answer
    assert "USD" not in response.answer


def test_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(
            answer_dividend_calendar_question("what dividends are there today?", today=HOY)
        )
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Thursday Dec 10, 2026" in response.answer
    assert "pays Monday Dec 28, 2026" in response.answer
    assert response.sources[0]["title"] == "NASDAQ, dividend calendar"


def test_limite_llamadas_en_vivo_no_llama(monkeypatch, live_ok):
    monkeypatch.setattr(brain_dividends_tool, "_live_calls_allowed", lambda: False)
    called: list[bool] = []

    async def _fake_range(desde, hasta):
        called.append(True)
        return _range_ok([])

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", _fake_range)
    assert asyncio.run(answer_dividend_calendar_question("¿qué dividendos hay hoy?", today=HOY)) is None
    assert not called
