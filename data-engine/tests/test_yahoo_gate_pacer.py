"""Compuerta de ritmo de Yahoo: espera con tope, Retry-After, nunca cola infinita."""

from __future__ import annotations

import asyncio
import time

import pytest

from app.services.connectors import yahoo as yahoo_module
from app.services.connectors import yahoo_gate
from app.services.connectors.global_pacing import GlobalPacer
from app.services.connectors.yahoo import YahooFinanceClient
from app.services.data_source_health import get_data_source_registry


@pytest.fixture()
def pacer(monkeypatch):
    p = GlobalPacer("yahoo-test", min_interval_seconds=5.0, redis_client_factory=None)
    monkeypatch.setattr(yahoo_gate, "yahoo_pacer", p)
    st = get_data_source_registry().get_status(yahoo_module.REGISTRY_KEY)
    st.record_success(1.0)
    yield p
    st.record_success(1.0)


def test_primer_hueco_pasa_y_el_segundo_se_corta_en_el_tope(pacer):
    async def go():
        await yahoo_gate.pace(0.05)
        t0 = time.monotonic()
        with pytest.raises(yahoo_gate.YahooBusy):
            await yahoo_gate.pace(0.05)
        return time.monotonic() - t0

    assert asyncio.run(go()) < 1.0  # tope respetado, no los 5 s del intervalo


def test_retry_after_mayor_que_el_tope_falla_sin_esperar(pacer):
    yahoo_gate.note_retry_after("120")

    async def go():
        t0 = time.monotonic()
        with pytest.raises(yahoo_gate.YahooBusy):
            await yahoo_gate.pace(1.0)
        return time.monotonic() - t0

    assert asyncio.run(go()) < 0.5


@pytest.mark.parametrize("raw", [None, "", "abc", "-3", "0", "nan", "Wed, 21 Oct 2015 07:28:00 GMT"])
def test_retry_after_ilegible_o_no_positivo_no_bloquea(pacer, raw):
    yahoo_gate.note_retry_after(raw)
    assert pacer.blocked_for() == 0


def test_chart_busy_no_hace_llamada_de_red(pacer, monkeypatch):
    async def busy(_max_wait):
        raise yahoo_gate.YahooBusy("x")

    class _NoNet:
        def __init__(self, *a, **k):
            raise AssertionError("sin red cuando no hay hueco")

    monkeypatch.setattr(yahoo_module, "pace", busy)
    monkeypatch.setattr(yahoo_module.httpx, "AsyncClient", _NoNet)
    with pytest.raises(RuntimeError):
        asyncio.run(YahooFinanceClient().quote("AAPL"))


def test_429_con_retry_after_activa_cooldown_global(pacer, monkeypatch):
    import httpx

    class _Resp:
        status_code = 429
        headers = {"Retry-After": "90"}

        def raise_for_status(self):
            raise httpx.HTTPStatusError(
                "429", request=httpx.Request("GET", "http://x"), response=httpx.Response(429)
            )

    class _C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, *a, **k):
            return _Resp()

    monkeypatch.setattr(yahoo_module.httpx, "AsyncClient", _C)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(YahooFinanceClient().quote("AAPL"))
    assert pacer.blocked_for() > 60


def test_tope_por_defecto_es_corto():
    assert yahoo_gate.DEFAULT_MAX_WAIT_SECONDS == 1.0
    assert YahooFinanceClient.max_wait_seconds == 1.0


def _fake_pacer(clock, interval=0.25):
    async def no_sleep(_d):
        return None

    return GlobalPacer(
        "yahoo-burst",
        min_interval_seconds=interval,
        redis_client_factory=None,
        monotonic=lambda: clock[0],
        sleep_async=no_sleep,
    )


def test_rafaga_no_empuja_el_horizonte_y_acepta_tope_sobre_intervalo(monkeypatch):
    clock = [1000.0]
    p = _fake_pacer(clock)
    monkeypatch.setattr(yahoo_gate, "yahoo_pacer", p)

    async def burst():
        async def one():
            try:
                await yahoo_gate.pace(1.0)
                return True
            except yahoo_gate.YahooBusy:
                return False

        return [await one() for _ in range(50)]

    results = asyncio.run(burst())
    assert sum(results) == 5  # huecos a 0, .25, .5, .75 y 1.0 s: tope / intervalo
    assert p._local_next == 1000.0 + 1.25  # los 45 rechazados no reservaron nada
    clock[0] += 1.0
    assert asyncio.run(yahoo_gate.pace(1.0)) is None  # una llamada nueva pasa tras la rafaga


def test_retry_after_enorme_se_limita(pacer):
    yahoo_gate.note_retry_after("inf")
    assert 100 < pacer.blocked_for() <= yahoo_gate.MAX_COOLDOWN_SECONDS
    assert yahoo_gate.MAX_COOLDOWN_SECONDS == 120.0


def test_retry_after_fecha_http_se_interpreta(pacer):
    from datetime import UTC, datetime, timedelta
    from email.utils import format_datetime

    when = datetime.now(UTC) + timedelta(seconds=60)
    yahoo_gate.note_retry_after(format_datetime(when, usegmt=True))
    assert 40 < pacer.blocked_for() <= 61


def test_busy_no_consume_la_sonda_half_open(pacer, monkeypatch):
    st = get_data_source_registry().get_status(yahoo_module.REGISTRY_KEY)
    for _ in range(st.failure_threshold):
        st.record_failure("HTTP 429")
    st.last_failure_time -= st.cooldown_seconds + 1

    async def busy(_max_wait):
        raise yahoo_gate.YahooBusy("x")

    monkeypatch.setattr(yahoo_module, "pace", busy)
    with pytest.raises(yahoo_gate.YahooBusy):
        asyncio.run(YahooFinanceClient().quote("AAPL"))
    assert st.can_attempt() is True  # la sonda sigue disponible


class _FakeRedis:
    def __init__(self, reply):
        self.reply = reply
        self.scripts = []

    def eval(self, script, numkeys, *args):
        self.scripts.append((script, args))
        return self.reply

    def get(self, _key):
        return None


def test_redis_acotado_rechaza_sin_reservar_y_pasa_el_argumento_de_tope():
    from app.services.connectors import global_pacing

    fake = _FakeRedis(-1)
    p = GlobalPacer("yahoo-r", min_interval_seconds=0.2, redis_client_factory=lambda: fake)
    assert asyncio.run(p.wait_within(1.0)) is False
    script, args = fake.scripts[0]
    assert script == global_pacing._CLAIM_SLOT_BOUNDED_LUA
    assert args[-1] == 1000  # tope en ms
    ok = _FakeRedis(0)
    p2 = GlobalPacer("yahoo-r2", min_interval_seconds=0.2, redis_client_factory=lambda: ok)
    assert asyncio.run(p2.wait_within(1.0)) is True


def test_guarda_nan_de_retry_after_devuelve_none():
    # "nan" no es <= 0: sin la guarda math.isnan llegaria como cooldown NaN (y a
    # Redis como argumento invalido). Se comprueba la funcion, no el efecto local.
    assert yahoo_gate._retry_after_seconds("nan") is None
    assert yahoo_gate._retry_after_seconds("inf") == float("inf")  # el tope lo pone note_retry_after
    assert yahoo_gate._retry_after_seconds("-inf") is None


def test_lua_acotado_rechaza_antes_de_reservar_y_usa_el_tope_argv4():
    """Sin motor Lua en el entorno (ni fakeredis/lupa), se fija la estructura del
    script: comparar con el tope ARGV[4] y devolver -1 ANTES de cualquier SET.
    El camino Python (wait_within) se prueba con eval doble en otros tests."""
    from app.services.connectors import global_pacing

    script = global_pacing._CLAIM_SLOT_BOUNDED_LUA
    assert "local cap = tonumber(ARGV[4])" in script
    guard = script.index("if start - now > cap then")
    reject = script.index("return -1")
    first_set = script.index("redis.call('SET'")
    assert guard < reject < first_set
    # El script sin tope (el de wait()) sigue sin devolver -1.
    assert "return -1" not in global_pacing._CLAIM_SLOT_LUA


class _EmulatedRedis:
    """eval doble que implementa la MISMA semantica que el Lua acotado."""

    def __init__(self):
        self.next_slot = 0
        self.sets = 0

    def eval(self, script, numkeys, slot_key, cooldown_key, now_ms, interval_ms, ttl_ms, cap_ms):
        start = max(now_ms, self.next_slot)
        if start - now_ms > cap_ms:
            return -1
        self.next_slot = start + interval_ms
        self.sets += 1
        return max(0, start - now_ms)

    def get(self, _key):
        return None


def test_redis_acotado_rafaga_no_reserva_los_rechazados_y_espera_menos_que_el_tope():
    emulated = _EmulatedRedis()
    slept: list[float] = []

    async def fake_sleep(d):
        slept.append(d)

    p = GlobalPacer(
        "yahoo-emul",
        min_interval_seconds=0.25,
        redis_client_factory=lambda: emulated,
        wall_clock=lambda: 1000.0,
        sleep_async=fake_sleep,
    )

    async def burst():
        return [await p.wait_within(1.0) for _ in range(50)]

    results = asyncio.run(burst())
    assert sum(results) == 5 and emulated.sets == 5  # los 45 rechazados no reservaron
    assert max(slept) <= 1.0


def test_intervalo_de_yahoo_es_la_cota_declarada_de_5_req_por_segundo():
    # 0.2 s (5 req/s) es una COTA DECLARADA, no medida contra Yahoo: se fija para que
    # cambiarla (p. ej. a 0.5 s) sea una decision visible y no un cambio silencioso.
    assert yahoo_gate.YAHOO_MIN_INTERVAL_SECONDS == 0.2
    assert yahoo_gate.yahoo_pacer.min_interval_seconds == yahoo_gate.YAHOO_MIN_INTERVAL_SECONDS
