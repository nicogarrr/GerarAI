"""Tests de la herramienta del calendario de resultados (earnings).

Cada guardia tiene un test que falla si se quita (mutante muerto):
enrutado (palabra de resultados + temporal/lista), exclusiones
(cuenta/cartera, dividendos, ya publicados, no financiero, compraventa),
resolución temporal fail-closed (día de la semana, «próximo» suelto,
«cuándo» por empresa), degradación (unavailable → None + aviso en vivo;
partial → se declara; copia guardada → se declara) y formato (fecha en
cada día, «y N más», cita NASDAQ).
"""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from app.core import i18n
from app.services import brain_earnings_tool
from app.services.brain_earnings_tool import answer_earnings_calendar_question
from app.services.brain_live_tools import LIVE_FAILURES

HOY = date(2026, 12, 10)  # jueves


def _event(symbol: str, company: str, day: date = HOY, **extra) -> dict:
    base = {
        "symbol": symbol,
        "company": company,
        "date": day.isoformat(),
        "time": None,
        "eps_forecast": None,
        "n_estimates": None,
        "fiscal_quarter_ending": None,
        "market_cap": None,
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
    monkeypatch.setattr(brain_earnings_tool, "_live_calls_allowed", lambda: True)

    async def _fake(desde, hasta):
        return _range_ok([_event("AVGO", "Broadcom")])

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", _fake)


def test_sin_palabra_resultados_no_enruta(live_ok):
    assert asyncio.run(answer_earnings_calendar_question("¿abre hoy Wall Street?", today=HOY)) is None


def test_sin_referencia_temporal_ni_lista_no_enruta(live_ok):
    assert asyncio.run(answer_earnings_calendar_question("¿resultados?")) is None


def test_resultados_de_cartera_es_ruta_cuenta(live_ok):
    assert (
        asyncio.run(
            answer_earnings_calendar_question(
                "¿cómo van los resultados de mi cartera esta semana?", today=HOY
            )
        )
        is None
    )


def test_dividendos_no_son_esta_herramienta(live_ok):
    assert asyncio.run(answer_earnings_calendar_question("¿qué dividendos hay mañana?", today=HOY)) is None


def test_ultimos_resultados_ya_publicados_no_enruta(live_ok):
    assert (
        asyncio.run(answer_earnings_calendar_question("¿cuáles fueron los últimos resultados de Apple?"))
        is None
    )


def test_resultado_no_financiero_no_enruta(live_ok):
    assert (
        asyncio.run(answer_earnings_calendar_question("¿qué resultados hubo hoy en el partido?", today=HOY))
        is None
    )


def test_dividendos_mezclados_con_resultados_no_enruta(live_ok):
    assert (
        asyncio.run(answer_earnings_calendar_question("¿qué dividendos y resultados hay mañana?", today=HOY))
        is None
    )


def test_compraventa_no_es_calendario(live_ok):
    assert (
        asyncio.run(
            answer_earnings_calendar_question("¿vendo antes de que salgan resultados esta semana?", today=HOY)
        )
        is None
    )


def test_cuando_por_empresa_sin_fecha_no_enruta(live_ok):
    assert asyncio.run(answer_earnings_calendar_question("¿cuándo presenta resultados Apple?")) is None


def test_cuando_sin_fecha_ni_empresa_fail_closed(live_ok):
    assert asyncio.run(answer_earnings_calendar_question("¿cuándo hay resultados?", today=HOY)) is None


def test_dia_de_semana_sin_fecha_fail_closed(live_ok):
    assert (
        asyncio.run(answer_earnings_calendar_question("¿qué resultados hay el viernes?", today=HOY)) is None
    )


def test_proximo_suelto_fail_closed(live_ok):
    assert (
        asyncio.run(answer_earnings_calendar_question("¿qué resultados hay el próximo trimestre?", today=HOY))
        is None
    )


def test_fecha_explicita_invalida_fail_closed(live_ok):
    assert (
        asyncio.run(answer_earnings_calendar_question("¿qué resultados hay el 31 de febrero?", today=HOY))
        is None
    )


def test_hoy_lista_responde_con_fecha_y_cita(live_ok):
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados se publican hoy?", today=HOY))
    assert response is not None
    assert "jueves 10 dic 2026" in response.answer
    assert "AVGO" in response.answer and "Broadcom" in response.answer
    assert response.sources[0]["url"] == "https://www.nasdaq.com/market-activity/earnings"
    assert response.llm_trace["path"] == "earnings_calendar_live"


def test_manana_resuelve_mas_uno(monkeypatch, live_ok):
    seen: list[tuple[date, date]] = []

    async def fake_range(desde: date, hasta: date) -> dict:
        seen.append((desde, hasta))
        return _range_ok(desde=desde.isoformat(), hasta=hasta.isoformat())

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", fake_range)
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados hay mañana?", today=HOY))
    assert response is not None
    assert seen == [(date(2026, 12, 11), date(2026, 12, 11))]


def test_esta_semana_hasta_domingo(monkeypatch, live_ok):
    seen: list[tuple[date, date]] = []

    async def fake_range(desde: date, hasta: date) -> dict:
        seen.append((desde, hasta))
        return _range_ok(desde=desde.isoformat(), hasta=hasta.isoformat())

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", fake_range)
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados hay esta semana?", today=HOY))
    assert response is not None
    assert seen == [(HOY, date(2026, 12, 13))]  # jueves → domingo


def test_semana_que_viene_lunes_a_domingo(monkeypatch, live_ok):
    seen: list[tuple[date, date]] = []

    async def fake_range(desde: date, hasta: date) -> dict:
        seen.append((desde, hasta))
        return _range_ok(desde=desde.isoformat(), hasta=hasta.isoformat())

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", fake_range)
    response = asyncio.run(answer_earnings_calendar_question("resultados de la semana que viene", today=HOY))
    assert response is not None
    assert seen == [(date(2026, 12, 14), date(2026, 12, 20))]


def test_fecha_explicita_sin_ano_pasada_es_el_ano_que_viene(monkeypatch, live_ok):
    seen: list[tuple[date, date]] = []

    async def fake_range(desde: date, hasta: date) -> dict:
        seen.append((desde, hasta))
        return _range_ok(desde=desde.isoformat(), hasta=hasta.isoformat())

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", fake_range)
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados hay el 5 de enero?", today=HOY))
    assert response is not None
    assert seen == [(date(2027, 1, 5), date(2027, 1, 5))]


def test_lista_sin_temporal_es_hoy(monkeypatch, live_ok):
    seen: list[tuple[date, date]] = []

    async def fake_range(desde: date, hasta: date) -> dict:
        seen.append((desde, hasta))
        return _range_ok(desde=desde.isoformat(), hasta=hasta.isoformat())

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", fake_range)
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados hay?", today=HOY))
    assert response is not None
    assert seen == [(HOY, HOY)]


def test_dia_sin_eventos_lo_dice_con_fecha(live_ok, monkeypatch):
    async def _fake_empty(desde, hasta):
        return _range_ok([])

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", _fake_empty)
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados hay hoy?", today=HOY))
    assert response is not None
    assert "No hay resultados previstos" in response.answer
    assert "jueves 10 dic 2026" in response.answer
    assert response.sources  # la cita va igualmente


def test_unavailable_fail_closed_y_avisa_en_vivo(monkeypatch, live_ok):
    async def _fake_down(desde, hasta):
        return _range_ok([], status="unavailable")

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", _fake_down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_earnings_calendar_question("¿qué resultados hay hoy?", today=HOY)) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario de resultados de NASDAQ"]


def test_timeout_fail_closed(monkeypatch, live_ok):
    async def _slow(desde: date, hasta: date) -> dict:
        await asyncio.sleep(30)
        return _range_ok()

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", _slow)
    monkeypatch.setattr(brain_earnings_tool, "_TIMEOUT_SECONDS", 0.05)
    assert asyncio.run(answer_earnings_calendar_question("¿qué resultados hay hoy?", today=HOY)) is None


def test_partial_declara_el_dia_que_falta(live_ok, monkeypatch):
    async def fake_range(desde: date, hasta: date) -> dict:
        return _range_ok(
            [_event("AVGO", "Broadcom")],
            status="partial",
            errors=["2026-12-11: calendario no disponible"],
        )

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", fake_range)
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados hay esta semana?", today=HOY))
    assert response is not None
    assert "AVGO" in response.answer
    assert "NASDAQ no respondió para 2026-12-11" in response.answer


def test_copia_guardada_se_declara(live_ok, monkeypatch):
    async def fake_range(desde: date, hasta: date) -> dict:
        return _range_ok(
            [_event("AVGO", "Broadcom")],
            status="partial",
            errors=["2026-12-10: copia guardada hace más de una hora; actualización pendiente o fallida."],
            stale_days=["2026-12-10"],
        )

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", fake_range)
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados hay hoy?", today=HOY))
    assert response is not None
    assert "copia guardada hace más de una hora" in response.answer
    assert "no respondió" not in response.answer


def test_mas_de_cinco_por_dia_se_resume(live_ok, monkeypatch):
    events = [_event(f"T{i}", f"Company {i}", market_cap=100.0 - i) for i in range(8)]

    async def _fake_events(desde, hasta):
        return _range_ok(events)

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", _fake_events)
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados hay hoy?", today=HOY))
    assert response is not None
    assert "y 3 más" in response.answer
    assert "T7" not in response.answer


def test_orden_por_capitalizacion(live_ok, monkeypatch):
    events = [
        _event("SMALL", "Small Co", market_cap=1.0),
        _event("BIG", "Big Co", market_cap=900.0),
    ]

    async def _fake_events(desde, hasta):
        return _range_ok(events)

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", _fake_events)
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados hay hoy?", today=HOY))
    assert response is not None
    assert response.answer.index("BIG") < response.answer.index("SMALL")


def test_franja_horaria_se_traduce(live_ok, monkeypatch):
    events = [_event("AVGO", "Broadcom", time="time-pre-market")]

    async def _fake_events(desde, hasta):
        return _range_ok(events)

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", _fake_events)
    response = asyncio.run(answer_earnings_calendar_question("¿qué resultados hay hoy?", today=HOY))
    assert response is not None
    assert "antes de la apertura" in response.answer


def test_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(answer_earnings_calendar_question("what earnings are there today?", today=HOY))
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Thursday Dec 10, 2026" in response.answer
    assert response.sources[0]["title"] == "NASDAQ, earnings calendar"


def test_limite_llamadas_en_vivo_no_llama(monkeypatch, live_ok):
    monkeypatch.setattr(brain_earnings_tool, "_live_calls_allowed", lambda: False)
    called: list[bool] = []

    async def fake_range(desde: date, hasta: date) -> dict:
        called.append(True)
        return _range_ok()

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", fake_range)
    assert asyncio.run(answer_earnings_calendar_question("¿qué resultados hay hoy?", today=HOY)) is None
    assert not called


# --- «¿Cuándo presenta resultados <empresa>?» (ruta por empresa) -------------

from types import SimpleNamespace  # noqa: E402

from app.services.brain_earnings_tool import answer_earnings_company_question  # noqa: E402

APPLE = SimpleNamespace(name="Apple Inc.", ticker="AAPL")
MSFT = SimpleNamespace(name="Microsoft Corporation", ticker="MSFT")


def _company_ok(monkeypatch, companies, events, **extra):
    import app.services.company_catalog as catalog
    import app.services.company_names as names

    monkeypatch.setattr(brain_earnings_tool, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(catalog, "all_companies", lambda db: list(companies))
    monkeypatch.setattr(
        names,
        "companies_named_in",
        lambda text, comps: SimpleNamespace(companies=[c for c in companies], spans=[]),
    )

    async def _fake_range(desde, hasta):
        return _range_ok(events, **extra)

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", _fake_range)


def test_empresa_cuando_sin_empresa_no_enruta(monkeypatch):
    _company_ok(monkeypatch, [], [])
    assert (
        asyncio.run(answer_earnings_company_question(None, "¿cuándo presenta resultados?", today=HOY)) is None
    )


def test_empresa_sin_cuando_es_calendario_o_metrica(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [])
    assert (
        asyncio.run(answer_earnings_company_question(None, "¿qué resultados presenta Apple?", today=HOY))
        is None
    )


def test_empresa_con_temporal_es_calendario(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [])
    assert (
        asyncio.run(
            answer_earnings_company_question(None, "¿cuándo presenta Apple resultados mañana?", today=HOY)
        )
        is None
    )


def test_empresa_varias_no_se_elige(monkeypatch):
    _company_ok(monkeypatch, [APPLE, MSFT], [])
    assert (
        asyncio.run(
            answer_earnings_company_question(
                None, "¿cuándo presentan resultados Apple y Microsoft?", today=HOY
            )
        )
        is None
    )


def test_empresa_excluida_cartera(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [])
    assert (
        asyncio.run(
            answer_earnings_company_question(None, "¿cuándo presenta resultados mi cartera?", today=HOY)
        )
        is None
    )


def test_empresa_encontrada_con_fecha_y_cita(monkeypatch):
    manana = date(2026, 12, 11)
    _company_ok(monkeypatch, [APPLE], [_event("AAPL", "Apple Inc.", manana, time="time-after-hours")])
    response = asyncio.run(
        answer_earnings_company_question(None, "¿cuándo presenta resultados Apple?", today=HOY)
    )
    assert response is not None
    assert "AAPL" in response.answer and "viernes 11 dic 2026" in response.answer
    assert "tras el cierre" in response.answer
    assert response.sources[0]["url"] == "https://www.nasdaq.com/market-activity/earnings"
    assert response.llm_trace["path"] == "earnings_company_live"


def test_empresa_no_en_calendario_se_declara(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [_event("MSFT", "Microsoft Corporation")])
    response = asyncio.run(
        answer_earnings_company_question(None, "¿cuándo presenta resultados Apple?", today=HOY)
    )
    assert response is not None
    assert "no aparece en el calendario de resultados de NASDAQ" in response.answer
    assert "31" in response.answer


def test_empresa_nasdaq_caido_fail_closed_y_avisa(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [], status="unavailable")
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert (
            asyncio.run(
                answer_earnings_company_question(None, "¿cuándo presenta resultados Apple?", today=HOY)
            )
            is None
        )
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario de resultados de NASDAQ"]


def test_empresa_dias_sin_respuesta_se_declaran(monkeypatch):
    _company_ok(monkeypatch, [APPLE], [], status="partial", errors=["2026-12-12: calendario no disponible"])
    response = asyncio.run(
        answer_earnings_company_question(None, "¿cuándo presenta resultados Apple?", today=HOY)
    )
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
    response = asyncio.run(
        answer_earnings_company_question(None, "¿cuándo presenta resultados Apple?", today=HOY)
    )
    assert response is not None
    assert "copia guardada hace más de una hora" in response.answer
    assert "no respondió" not in response.answer


def test_empresa_limite_llamadas_no_llama(monkeypatch):
    import app.services.company_catalog as catalog
    import app.services.company_names as names

    monkeypatch.setattr(brain_earnings_tool, "_live_calls_allowed", lambda: False)
    monkeypatch.setattr(catalog, "all_companies", lambda db: [APPLE])
    monkeypatch.setattr(
        names, "companies_named_in", lambda text, comps: SimpleNamespace(companies=[APPLE], spans=[])
    )
    called: list[bool] = []

    async def _fake_range(desde, hasta):
        called.append(True)
        return _range_ok([])

    monkeypatch.setattr(brain_earnings_tool, "fetch_earnings_range", _fake_range)
    assert (
        asyncio.run(answer_earnings_company_question(None, "¿cuándo presenta resultados Apple?", today=HOY))
        is None
    )
    assert not called


def test_empresa_ingles(monkeypatch):
    manana = date(2026, 12, 11)
    _company_ok(monkeypatch, [APPLE], [_event("AAPL", "Apple Inc.", manana)])
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(
            answer_earnings_company_question(None, "when does Apple report earnings?", today=HOY)
        )
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Friday Dec 11, 2026" in response.answer
    assert "reports earnings on" in response.answer


def test_empresa_varias_fechas_muestra_la_primera(monkeypatch):
    events = [
        _event("AAPL", "Apple Inc.", date(2026, 12, 18)),
        _event("AAPL", "Apple Inc.", date(2026, 12, 12)),
    ]
    _company_ok(monkeypatch, [APPLE], events)
    response = asyncio.run(
        answer_earnings_company_question(None, "¿cuándo presenta resultados Apple?", today=HOY)
    )
    assert response is not None
    assert "sábado 12 dic 2026" in response.answer
    assert "18 dic" not in response.answer
