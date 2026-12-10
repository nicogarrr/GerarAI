"""Tests de la herramienta de materias primas.

Cada guardia tiene un test que falla si se quita (mutante muerto):
enrutado (materia nombrada + palabra de precio; «petróleo» da WTI y
Brent; genérica da las seis), exclusiones (compraventa, cartera),
precio siempre con fecha/hora (sin timestamp no hay precio), precio
viejo presentado como «último registrado», degradación (una caída se
declara y se responden las demás; todas caídas → None + aviso en vivo)
y citas Yahoo por símbolo.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from app.core import i18n
from app.core.local_date import USER_TIMEZONE
from app.services import brain_commodities_tool
from app.services.brain_commodities_tool import answer_commodities_question
from app.services.brain_live_tools import LIVE_FAILURES

AHORA = datetime(2026, 12, 10, 12, 0, tzinfo=USER_TIMEZONE)
TS_AHORA = int(AHORA.timestamp())
TS_VIEJO = int((AHORA - timedelta(hours=30)).timestamp())


def _quote(price: float = 3784.5, ts: int = TS_AHORA, exchange: str = "CMX") -> dict:
    return {
        "regularMarketPrice": price,
        "regularMarketTime": ts,
        "currency": "USD",
        "exchangeName": exchange,
    }


@pytest.fixture
def live_ok(monkeypatch):
    monkeypatch.setattr(brain_commodities_tool, "_live_calls_allowed", lambda: True)

    async def _fake(symbol: str) -> dict:
        return _quote(exchange="NYM" if symbol in ("CL=F", "BZ=F", "NG=F") else "CMX")

    monkeypatch.setattr(brain_commodities_tool, "_quote", _fake)


def test_sin_materia_prima_no_enruta(live_ok):
    assert asyncio.run(answer_commodities_question("¿a cuánto está el euro?", now=AHORA)) is None


def test_materia_sin_palabra_precio_no_enruta(live_ok):
    assert asyncio.run(answer_commodities_question("¿oro?")) is None


def test_compraventa_no_enruta(live_ok):
    assert asyncio.run(answer_commodities_question("¿compro oro ahora?", now=AHORA)) is None


def test_cartera_no_enruta(live_ok):
    assert asyncio.run(answer_commodities_question("¿a cuánto está el oro de mi cartera?", now=AHORA)) is None


def test_oro_con_precio_fecha_y_cita(live_ok):
    response = asyncio.run(answer_commodities_question("¿a cuánto está el oro?", now=AHORA))
    assert response is not None
    assert "**Oro**" in response.answer and "3.784,50 USD por onza troy" in response.answer
    assert "12:00 del jueves 10 dic 2026" in response.answer
    assert "COMEX" in response.answer
    assert response.sources[0]["url"] == "https://finance.yahoo.com/quote/GC=F"
    assert response.llm_trace["path"] == "commodities_live"


def test_petroleo_a_secas_da_wti_y_brent(live_ok):
    response = asyncio.run(answer_commodities_question("¿a cómo está el petróleo?", now=AHORA))
    assert response is not None
    assert "**Petróleo WTI**" in response.answer and "**Petróleo Brent**" in response.answer
    assert "USD por barril" in response.answer


def test_barril_es_petroleo(live_ok):
    response = asyncio.run(answer_commodities_question("¿a cuánto está el barril?", now=AHORA))
    assert response is not None
    assert "**Petróleo WTI**" in response.answer


def test_generica_da_las_seis(live_ok):
    response = asyncio.run(answer_commodities_question("¿a cómo están las materias primas?", now=AHORA))
    assert response is not None
    for name in (
        "**Oro**",
        "**Plata**",
        "**Petróleo WTI**",
        "**Petróleo Brent**",
        "**Gas natural**",
        "**Cobre**",
    ):
        assert name in response.answer


def test_gas_y_cobre_enrutan(live_ok):
    assert asyncio.run(answer_commodities_question("¿precio del gas natural?", now=AHORA)) is not None
    assert asyncio.run(answer_commodities_question("¿a cuánto está el cobre?", now=AHORA)) is not None


def test_precio_viejo_es_ultimo_registrado(monkeypatch, live_ok):
    async def _fake(symbol: str) -> dict:
        return _quote(ts=TS_VIEJO)

    monkeypatch.setattr(brain_commodities_tool, "_quote", _fake)
    response = asyncio.run(answer_commodities_question("¿a cuánto está el oro?", now=AHORA))
    assert response is not None
    assert "último precio registrado el" in response.answer
    assert "a las" in response.answer  # siempre con su hora


def test_sin_timestamp_no_hay_precio(monkeypatch, live_ok):
    async def _fake(symbol: str) -> dict:
        q = _quote()
        q["regularMarketTime"] = None
        return q

    monkeypatch.setattr(brain_commodities_tool, "_quote", _fake)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_commodities_question("¿a cuánto está el oro?", now=AHORA)) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["los precios de las materias primas"]


def test_fuente_caida_se_declara_y_se_responde_la_otra(monkeypatch, live_ok):
    async def _fake(symbol: str) -> dict:
        if symbol == "BZ=F":
            raise RuntimeError("yahoo caido")
        return _quote(exchange="NYM")

    monkeypatch.setattr(brain_commodities_tool, "_quote", _fake)
    response = asyncio.run(answer_commodities_question("¿a cómo está el petróleo?", now=AHORA))
    assert response is not None
    assert "**Petróleo WTI**" in response.answer
    assert "Brent" not in response.answer.split("Ojo")[0]
    assert "petróleo brent no responde ahora mismo" in response.answer


def test_todas_caidas_fail_closed_y_avisa(monkeypatch, live_ok):
    async def _fake(symbol: str) -> dict:
        raise RuntimeError("yahoo caido")

    monkeypatch.setattr(brain_commodities_tool, "_quote", _fake)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_commodities_question("¿a cuánto está el oro?", now=AHORA)) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["los precios de las materias primas"]


def test_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(answer_commodities_question("gold price?", now=AHORA))
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "**Gold**" in response.answer
    assert "3,784.50 USD per troy ounce" in response.answer
    assert "Thursday Dec 10, 2026" in response.answer


def test_limite_llamadas_en_vivo_no_llama(monkeypatch, live_ok):
    monkeypatch.setattr(brain_commodities_tool, "_live_calls_allowed", lambda: False)
    called: list[bool] = []

    async def _fake(symbol: str) -> dict:
        called.append(True)
        return _quote()

    monkeypatch.setattr(brain_commodities_tool, "_quote", _fake)
    assert asyncio.run(answer_commodities_question("¿a cuánto está el oro?", now=AHORA)) is None
    assert not called


def test_ingles_precio_viejo(monkeypatch, live_ok):
    async def _fake(symbol: str) -> dict:
        return _quote(ts=TS_VIEJO)

    monkeypatch.setattr(brain_commodities_tool, "_quote", _fake)
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(answer_commodities_question("gold price?", now=AHORA))
    finally:
        i18n.reset_language_scope(token)
    assert response is not None
    assert "last price recorded on" in response.answer
