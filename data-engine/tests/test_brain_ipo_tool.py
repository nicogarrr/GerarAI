"""Tests de la herramienta del calendario de salidas a bolsa (IPOs).

Cada guardia tiene un test que falla si se quita (mutante muerto):
enrutado (palabra IPO/OPV/salida a bolsa + temporal/lista), exclusiones
(compraventa, cuenta), resolución temporal («este mes», semana que cruza
meses, fail-closed compartida), degradación (unavailable → None + aviso
en vivo; mes que falta → se declara; mes guardado → se declara),
cobertura declarada (solo EE. UU., fechas previstas) y formato (fecha,
mercado, precio, «y N más», cita NASDAQ).
"""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from app.core import i18n
from app.services import brain_ipo_tool
from app.services.brain_ipo_tool import answer_ipo_calendar_question
from app.services.brain_live_tools import LIVE_FAILURES

HOY = date(2026, 12, 10)  # jueves


def _event(symbol: str, company: str, day: date = HOY, **extra) -> dict:
    base = {
        "deal_id": "x-1",
        "symbol": symbol,
        "company": company,
        "exchange": "NASDAQ Global",
        "date": day.isoformat() if day else None,
        "price": "10.00",
        "shares": "1,000,000",
        "offer_amount": "$10,000,000",
        "status": "upcoming",
        "source": "Calendario de IPOs de NASDAQ",
    }
    base.update(extra)
    return base


def _month_ok(events: list[dict] | None = None, **extra) -> dict:
    result = {
        "status": "ok",
        "month": "2026-12-01",
        "events": events or [],
        "errors": [],
    }
    result.update(extra)
    return result


@pytest.fixture
def live_ok(monkeypatch):
    monkeypatch.setattr(brain_ipo_tool, "_live_calls_allowed", lambda: True)

    async def _fake(month, client=None):
        return _month_ok([_event("FBLLU", "Football Manager SPAC Inc.")])

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", _fake)


def test_sin_palabra_ipo_no_enruta(live_ok):
    assert asyncio.run(answer_ipo_calendar_question("¿qué resultados hay hoy?", today=HOY)) is None


def test_sin_temporal_ni_lista_no_enruta(live_ok):
    assert asyncio.run(answer_ipo_calendar_question("¿IPOs?")) is None


def test_opv_y_salida_a_bolsa_enrutan(live_ok):
    assert asyncio.run(answer_ipo_calendar_question("¿qué OPVs hay esta semana?", today=HOY)) is not None
    assert (
        asyncio.run(answer_ipo_calendar_question("¿qué salidas a bolsa hay esta semana?", today=HOY))
        is not None
    )


def test_compraventa_no_es_calendario(live_ok):
    assert asyncio.run(answer_ipo_calendar_question("¿compro la IPO de mañana?", today=HOY)) is None


def test_cartera_no_es_calendario(live_ok):
    assert (
        asyncio.run(answer_ipo_calendar_question("¿hay IPOs en mi cartera esta semana?", today=HOY)) is None
    )


def test_dia_de_semana_sin_fecha_fail_closed(live_ok):
    assert asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay el viernes?", today=HOY)) is None


def test_hoy_responde_con_fecha_precio_y_cita(live_ok):
    response = asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay hoy?", today=HOY))
    assert response is not None
    assert "jueves 10 dic 2026" in response.answer
    assert "FBLLU" in response.answer and "NASDAQ Global" in response.answer
    assert "precio 10.00 USD" in response.answer
    assert response.sources[0]["url"] == "https://www.nasdaq.com/market-activity/ipos"
    assert response.llm_trace["path"] == "ipo_calendar_live"


def test_cobertura_eeuu_y_fechas_previstas_declaradas(live_ok):
    response = asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay hoy?", today=HOY))
    assert response is not None
    assert "solo mercados de EE. UU." in response.answer
    assert "previstas por la fuente y pueden moverse" in response.answer


def test_este_mes_hasta_fin_de_mes(monkeypatch, live_ok):
    seen: list[date] = []

    async def fake_month(month, client=None):
        seen.append(month)
        return _month_ok([_event("FINMES", "Fin de Mes Co", date(2026, 12, 31))])

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", fake_month)
    response = asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay este mes?", today=HOY))
    assert response is not None
    assert seen == [date(2026, 12, 1)]
    # Con «este mes» el rango llega al 31; sin él sería solo hoy y no saldría.
    assert "FINMES" in response.answer


def test_semana_que_cruza_mes_consulta_dos_meses(monkeypatch, live_ok):
    seen: list[date] = []

    async def fake_month(month, client=None):
        seen.append(month)
        return _month_ok()

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", fake_month)
    # El miércoles 30 dic, «esta semana» va del 30 dic al 3 ene: dos meses.
    response = asyncio.run(
        answer_ipo_calendar_question("¿qué IPOs hay esta semana?", today=date(2026, 12, 30))
    )
    assert response is not None
    assert seen == [date(2026, 12, 1), date(2027, 1, 1)]


def test_eventos_fuera_de_rango_no_aparecen(monkeypatch, live_ok):
    events = [
        _event("IN", "In Range Co", HOY),
        _event("OUT", "Out Of Range Co", date(2026, 12, 20)),
    ]

    async def _fake(month, client=None):
        return _month_ok(events)

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", _fake)
    response = asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay hoy?", today=HOY))
    assert response is not None
    assert "IN" in response.answer and "OUT" not in response.answer


def test_evento_sin_fecha_no_aparece(monkeypatch, live_ok):
    async def _fake(month, client=None):
        return _month_ok([_event("NODATE", "No Date Co", None)])

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", _fake)
    response = asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay hoy?", today=HOY))
    assert response is not None
    assert "NODATE" not in response.answer
    assert "No hay salidas a bolsa previstas" in response.answer


def test_unavailable_fail_closed_y_avisa_en_vivo(monkeypatch, live_ok):
    async def _fake(month, client=None):
        return _month_ok([], status="unavailable")

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", _fake)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay hoy?", today=HOY)) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el calendario de salidas a bolsa de NASDAQ"]


def test_mes_que_falta_se_declara(monkeypatch, live_ok):
    async def fake_month(month, client=None):
        if month.month == 12:
            return _month_ok([_event("FBLLU", "Football Manager SPAC Inc.", date(2026, 12, 31))])
        return _month_ok(status="unavailable")

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", fake_month)
    response = asyncio.run(
        answer_ipo_calendar_question("¿qué IPOs hay esta semana?", today=date(2026, 12, 30))
    )
    assert response is not None
    assert "FBLLU" in response.answer
    assert "NASDAQ no respondió para 2027-01" in response.answer


def test_mes_guardado_se_declara(monkeypatch, live_ok):
    async def _fake(month, client=None):
        return _month_ok(
            [_event("FBLLU", "Football Manager SPAC Inc.")],
            status="partial",
            stale=True,
            cache_age_seconds=4000,
            errors=["2026-12-01: copia guardada hace más de una hora; actualización pendiente o fallida."],
        )

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", _fake)
    response = asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay hoy?", today=HOY))
    assert response is not None
    assert "copia guardada" in response.answer
    assert "no respondió" not in response.answer


def test_mas_de_cinco_por_dia_se_resume(monkeypatch, live_ok):
    events = [_event(f"T{i}", f"Company {i}") for i in range(7)]

    async def _fake(month, client=None):
        return _month_ok(events)

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", _fake)
    response = asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay hoy?", today=HOY))
    assert response is not None
    assert "y 2 más" in response.answer
    assert "T6" not in response.answer


def test_orden_por_fecha(monkeypatch, live_ok):
    events = [
        _event("LATE", "Late Co", date(2026, 12, 12)),
        _event("SOON", "Soon Co", HOY),
    ]

    async def _fake(month, client=None):
        return _month_ok(events)

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", _fake)
    response = asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay esta semana?", today=HOY))
    assert response is not None
    assert response.answer.index("SOON") < response.answer.index("LATE")


def test_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(answer_ipo_calendar_question("any IPOs today?", today=HOY))
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "Thursday Dec 10, 2026" in response.answer
    assert "price 10.00 USD" in response.answer
    assert "U.S. markets only" in response.answer
    assert response.sources[0]["title"].startswith("NASDAQ, IPO calendar")


def test_limite_llamadas_en_vivo_no_llama(monkeypatch, live_ok):
    monkeypatch.setattr(brain_ipo_tool, "_live_calls_allowed", lambda: False)
    called: list[bool] = []

    async def _fake(month, client=None):
        called.append(True)
        return _month_ok()

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", _fake)
    assert asyncio.run(answer_ipo_calendar_question("¿qué IPOs hay hoy?", today=HOY)) is None
    assert not called


def test_meses_en_paralelo_no_secuencial(monkeypatch, live_ok):
    """Dos meses lentos a la vez: gather, no la suma de los dos tiempos."""
    import time

    async def fake_month(month, client=None):
        await asyncio.sleep(0.3)
        return _month_ok()

    monkeypatch.setattr(brain_ipo_tool, "fetch_ipo_month", fake_month)
    t0 = time.monotonic()
    response = asyncio.run(
        answer_ipo_calendar_question("¿qué IPOs hay esta semana?", today=date(2026, 12, 30))
    )
    elapsed = time.monotonic() - t0
    assert response is not None
    assert elapsed < 0.55  # secuencial serían >= 0,6s
