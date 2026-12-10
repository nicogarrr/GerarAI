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
    assert "AUBN" in response.answer and "0,27 USD" in response.answer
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
    assert "0.27 USD" in response.answer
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


# --- «¿Cuándo paga dividendo <empresa>?» (ruta por empresa) -------------------

from types import SimpleNamespace  # noqa: E402

from app.services.brain_dividends_tool import answer_dividend_company_question  # noqa: E402

APPLE = SimpleNamespace(name="Apple Inc.", ticker="AAPL")
MSFT = SimpleNamespace(name="Microsoft Corporation", ticker="MSFT")


def _company_ok(monkeypatch, companies, events, **extra):
    import app.services.company_catalog as catalog
    import app.services.company_names as names

    monkeypatch.setattr(brain_dividends_tool, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(catalog, "all_companies", lambda db: list(companies))
    monkeypatch.setattr(
        names,
        "companies_named_in",
        lambda text, comps: SimpleNamespace(companies=[c for c in companies], spans=[]),
    )

    async def _fake_range(desde, hasta):
        return _range_ok(events, **extra)

    monkeypatch.setattr(brain_dividends_tool, "fetch_dividends_range", _fake_range)


def test_empresa_sin_cuando_es_calendario(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [])
    assert asyncio.run(answer_dividend_company_question(None, "¿qué dividendos hay hoy?", today=HOY)) is None


def test_empresa_con_temporal_es_calendario(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [])
    assert (
        asyncio.run(
            answer_dividend_company_question(None, "¿cuándo paga Apple dividendo esta semana?", today=HOY)
        )
        is None
    )


def test_empresa_sin_empresa_no_enruta(monkeypatch):
    _company_ok(monkeypatch, [], [])
    assert asyncio.run(answer_dividend_company_question(None, "¿cuándo hay dividendos?", today=HOY)) is None


def test_empresa_varias_no_se_elige(monkeypatch):
    _company_ok(monkeypatch, [APPLE, MSFT], [])
    assert (
        asyncio.run(
            answer_dividend_company_question(None, "¿cuándo pagan dividendo Apple y Microsoft?", today=HOY)
        )
        is None
    )


def test_empresa_excluida_cartera(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [])
    assert (
        asyncio.run(answer_dividend_company_question(None, "¿cuándo paga dividendo mi cartera?", today=HOY))
        is None
    )


def test_empresa_encontrada_con_fechas_importe_y_cita(monkeypatch):
    manana = date(2026, 12, 11)
    _company_ok(
        monkeypatch, [APPLE], [_event("AAPL", "Apple Inc.", manana, amount=0.26, payment_date="2026-12-28")]
    )
    response = asyncio.run(answer_dividend_company_question(None, "¿cuándo paga dividendo Apple?", today=HOY))
    assert response is not None
    assert "AAPL" in response.answer and "viernes 11 dic 2026" in response.answer
    assert "0,26 USD" in response.answer and "pago lunes 28 dic 2026" in response.answer
    assert response.sources[0]["url"] == "https://www.nasdaq.com/market-activity/dividends"
    assert response.llm_trace["path"] == "dividend_company_live"


def test_empresa_no_en_calendario_se_declara(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [_event("MSFT", "Microsoft Corporation")])
    response = asyncio.run(answer_dividend_company_question(None, "¿cuándo paga dividendo Apple?", today=HOY))
    assert response is not None
    assert "no aparece en el calendario de fechas ex-dividendo de NASDAQ" in response.answer
    assert "31" in response.answer


def test_empresa_varias_fechas_muestra_la_primera(monkeypatch):
    events = [
        _event("AAPL", "Apple Inc.", date(2026, 12, 18)),
        _event("AAPL", "Apple Inc.", date(2026, 12, 12)),
    ]
    _company_ok(monkeypatch, [APPLE], events)
    response = asyncio.run(answer_dividend_company_question(None, "¿cuándo paga dividendo Apple?", today=HOY))
    assert response is not None
    assert "sábado 12 dic 2026" in response.answer
    assert "18 dic" not in response.answer


def test_empresa_nasdaq_caido_fail_closed_y_avisa(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [], status="unavailable")
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert (
            asyncio.run(answer_dividend_company_question(None, "¿cuándo paga dividendo Apple?", today=HOY))
            is None
        )
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario de dividendos de NASDAQ"]


def test_empresa_dias_sin_respuesta_se_declaran(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [], status="partial", errors=["2026-12-12: calendario no disponible"])
    response = asyncio.run(answer_dividend_company_question(None, "¿cuándo paga dividendo Apple?", today=HOY))
    assert response is not None
    assert "NASDAQ no respondió para 2026-12-12" in response.answer


def test_empresa_copia_guardada_se_declara(monkeypatch):
    _company_ok(
        monkeypatch,
        [APPLE],
        [_event("AAPL", "Apple Inc.")],
        status="partial",
        errors=["2026-12-10: copia guardada hace más de una hora; actualización pendiente o fallida."],
        stale_days=["2026-12-10"],
    )
    response = asyncio.run(answer_dividend_company_question(None, "¿cuándo paga dividendo Apple?", today=HOY))
    assert response is not None
    assert "copia guardada hace más de una hora" in response.answer
    assert "no respondió" not in response.answer


def test_empresa_ingles(monkeypatch):
    manana = date(2026, 12, 11)
    _company_ok(monkeypatch, [APPLE], [_event("AAPL", "Apple Inc.", manana, amount=0.26)])
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(
            answer_dividend_company_question(None, "when does Apple pay a dividend?", today=HOY)
        )
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "goes ex-dividend on Friday Dec 11, 2026" in response.answer
    assert "0.26 USD" in response.answer


def test_empresa_sin_cuando_ni_temporal_no_enruta(monkeypatch):
    # «¿Paga dividendo Apple?» no es pregunta de calendario ni de fecha:
    # la atiende la ruta normal, no esta herramienta.
    _company_ok(monkeypatch, [APPLE], [])
    assert asyncio.run(answer_dividend_company_question(None, "¿paga dividendo Apple?", today=HOY)) is None


# --- Pregunta conceptual pura: la responde el glosario, nunca un dump --------


def test_concepto_es_none_en_calendario(live_ok):
    # Cada forma reportada por G-smalltalk pineada: sin la guarda, la ruta
    # resuelve el rango al día de hoy y vuelca el calendario de dividendos.
    for pregunta in (
        "qué es la rentabilidad por dividendo",
        "qué es un dividendo a cuenta",
        "qué es el scrip dividend",
        "qué es un dividendo extraordinario",
        "qué es la fecha ex-dividendo",
        "qué es el ex-dividendo",
        "qué es el dividendo bruto",
        "qué es el dividendo neto",
        "qué es la retención de dividendos",
        "qué significa dividendo",
        "en qué consiste un dividendo",
        "definition of scrip dividend",
        "what does ex-dividend mean",
        "meaning of dividend yield",
    ):
        assert asyncio.run(answer_dividend_calendar_question(pregunta)) is None, pregunta


def test_concepto_es_none_en_empresa():
    # La ruta de empresa exige «cuándo»: las formas conceptuales no la
    # llevan, así que no enruta (la guarda conceptual vive en calendario).
    assert (
        asyncio.run(answer_dividend_company_question(None, "qué es el dividendo de Apple", today=HOY)) is None
    )
