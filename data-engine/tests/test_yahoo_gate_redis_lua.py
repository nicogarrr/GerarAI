"""Compuerta de Yahoo con el Lua REAL (fakeredis + lupa, ya en pyproject [test]): cooldown de Retry-After
entre procesos, rechazo antes de reservar y fecha HTTP sin zona. Se omite si falta el motor Lua."""

from __future__ import annotations

import asyncio
import os
import time
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest

fakeredis = pytest.importorskip("fakeredis")
pytest.importorskip("lupa")

from app.services.connectors import yahoo_gate  # noqa: E402
from app.services.connectors.global_pacing import GlobalPacer  # noqa: E402

WALL = 1_000_000.0


def _server():
    return fakeredis.FakeServer()


def _pacer(server, key="yahoo-lua", interval=0.25):
    client = fakeredis.FakeRedis(server=server)
    return GlobalPacer(
        key,
        min_interval_seconds=interval,
        redis_client_factory=lambda: client,
        wall_clock=lambda: WALL,
        sleep_async=lambda d: asyncio.sleep(0),
    ), client


def test_lua_real_rafaga_acota_y_los_rechazados_no_reservan():
    pacer, client = _pacer(_server())

    async def burst():
        return [await pacer.wait_within(1.0) for _ in range(50)]

    results = asyncio.run(burst())
    assert sum(results) == 5  # huecos a 0, 250, 500, 750 y 1000 ms caben en el tope de 1 s
    assert float(client.get(pacer._slot_key)) == WALL * 1000 + 5 * 250  # solo los 5 aceptados avanzaron


def test_lua_real_cooldown_de_otro_proceso_bloquea_sin_reservar():
    server = _server()
    a, _ = _pacer(server)
    b, client_b = _pacer(server)  # otro "proceso": mismo Redis, sin cooldown local
    a.cool_down(30)
    assert b.blocked_for() == pytest.approx(30, abs=0.01)
    assert asyncio.run(b.wait_within(1.0)) is False
    assert client_b.get(b._slot_key) is None  # el rechazo no consumio hueco


def test_lua_real_cooldown_corto_cabe_en_el_tope_y_espera_lo_justo():
    server = _server()
    a, _ = _pacer(server)
    slept: list[float] = []

    async def sleep(d):
        slept.append(d)

    client = fakeredis.FakeRedis(server=server)
    b = GlobalPacer(
        "yahoo-lua",
        min_interval_seconds=0.25,
        redis_client_factory=lambda: client,
        wall_clock=lambda: WALL,
        sleep_async=sleep,
    )
    a.cool_down(0.6)
    assert asyncio.run(b.wait_within(1.0)) is True
    assert slept and slept[0] == pytest.approx(0.6, abs=0.001)


def test_lua_real_cooldown_extend_only():
    a, client = _pacer(_server())
    a.cool_down(60)
    first = float(client.get(a._cooldown_key))
    a.cool_down(10)  # menor: no acorta
    assert float(client.get(a._cooldown_key)) == first
    a.cool_down(90)  # mayor: extiende
    assert float(client.get(a._cooldown_key)) == WALL * 1000 + 90_000


def test_lua_real_cooldown_tiene_ttl_para_no_quedar_para_siempre():
    a, client = _pacer(_server())
    a.cool_down(2)
    ttl_ms = client.pttl(a._cooldown_key)
    assert 0 < ttl_ms <= 2000 + 5000


def test_note_retry_after_llega_al_lua_real_y_se_limita_al_tope(monkeypatch):
    server = _server()
    pacer, client = _pacer(server, key="yahoo-note")
    monkeypatch.setattr(yahoo_gate, "yahoo_pacer", pacer)
    yahoo_gate.note_retry_after("1e9")
    assert float(client.get(pacer._cooldown_key)) == WALL * 1000 + yahoo_gate.MAX_COOLDOWN_SECONDS * 1000
    yahoo_gate.note_retry_after("nan")  # ilegible: no toca Redis
    assert float(client.get(pacer._cooldown_key)) == WALL * 1000 + yahoo_gate.MAX_COOLDOWN_SECONDS * 1000


def _http_date(offset_seconds: float, zone: str) -> str:
    when = datetime.now(UTC) + timedelta(seconds=offset_seconds)
    if zone == "GMT":
        return format_datetime(when, usegmt=True)
    return when.strftime("%a, %d %b %Y %H:%M:%S ") + zone  # "-0000": parsedate la devuelve SIN tzinfo


@pytest.mark.parametrize("zone", ["GMT", "-0000", "+0000"])
def test_retry_after_fecha_http_con_y_sin_zona(zone):
    seconds = yahoo_gate._retry_after_seconds(_http_date(45, zone))
    assert seconds is not None and 40 < seconds <= 45


def test_retry_after_fecha_http_naive_se_toma_como_utc_no_como_hora_local():
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Asia/Tokyo"  # +9 h: si se leyera como local el resultado se desviaria ~9 h
    time.tzset()
    try:
        seconds = yahoo_gate._retry_after_seconds(_http_date(45, "-0000"))
        assert seconds is not None and 40 < seconds <= 45
    finally:
        if old is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old
        time.tzset()


def test_retry_after_fecha_http_pasada_o_basura_no_bloquea():
    assert yahoo_gate._retry_after_seconds(_http_date(-60, "GMT")) is None
    assert yahoo_gate._retry_after_seconds(_http_date(-60, "-0000")) is None
    assert yahoo_gate._retry_after_seconds("no es una fecha") is None


def test_intervalo_de_yahoo_es_la_cota_declarada_de_5_req_por_segundo():
    # 0.2 s (5 req/s) es una COTA DECLARADA, no medida contra Yahoo: se fija para que
    # cambiarla (p. ej. a 0.5 s) sea una decision visible y no un cambio silencioso.
    assert yahoo_gate.YAHOO_MIN_INTERVAL_SECONDS == 0.2
    assert yahoo_gate.yahoo_pacer.min_interval_seconds == yahoo_gate.YAHOO_MIN_INTERVAL_SECONDS


def test_lua_real_el_pacer_de_yahoo_separa_los_huecos_por_el_intervalo_declarado():
    server = _server()
    client = fakeredis.FakeRedis(server=server)
    pacer = GlobalPacer(
        "yahoo-int",
        min_interval_seconds=yahoo_gate.YAHOO_MIN_INTERVAL_SECONDS,
        redis_client_factory=lambda: client,
        wall_clock=lambda: WALL,
        sleep_async=lambda d: asyncio.sleep(0),
    )
    assert asyncio.run(pacer.wait_within(10.0)) is True
    assert float(client.get(pacer._slot_key)) == WALL * 1000 + 200
