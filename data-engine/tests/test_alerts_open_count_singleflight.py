"""Singleflight de /alerts/open-count: un solo calculo por tenant y TTL.

Medido en produccion el 2026-12-15: 51.685 alertas abiertas; cada
sondeo de la campana proyectaba y triaba todas reteniendo una conexion
del pool 50-107 s en idle-in-transaction (backend al 101 % de CPU,
Postgres al 0,01 %), los sondeos se apilaban (39 lentos en 20 min) y
readiness caia en pool_pressure. La cache con singleflight deja un
solo lider calculando; el resto espera sin conexion o lee el TTL.
"""

import threading
import time

from app.api.routes.alerts import _SingleFlightTTLCache


def test_concurrentes_comparten_un_solo_calculo():
    cache = _SingleFlightTTLCache(ttl_s=60.0)
    calls = []
    barrier = threading.Barrier(8)

    def compute():
        calls.append(1)
        time.sleep(0.2)
        return {"open": 7}

    def worker(results):
        barrier.wait()
        results.append(cache.get_or_compute("tenant-1", compute))

    results: list = []
    threads = [threading.Thread(target=worker, args=(results,)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert len(calls) == 1
    assert results == [{"open": 7}] * 8


def test_ttl_e_invalidacion_y_claves_separadas():
    now = [1000.0]
    cache = _SingleFlightTTLCache(ttl_s=60.0, clock=lambda: now[0])
    calls = []

    def compute():
        calls.append(1)
        return len(calls)

    assert cache.get_or_compute(1, compute) == 1
    assert cache.get_or_compute(1, compute) == 1  # dentro del TTL
    assert cache.get_or_compute(2, compute) == 2  # otro tenant, otro calculo
    now[0] += 61
    assert cache.get_or_compute(1, compute) == 3  # TTL vencido
    cache.invalidate(1)
    assert cache.get_or_compute(1, compute) == 4  # accion sobre alerta


def test_fallo_del_lider_no_envenena_la_cache():
    cache = _SingleFlightTTLCache(ttl_s=60.0)
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("boom")
        return "ok"

    try:
        cache.get_or_compute(1, flaky)
    except RuntimeError:
        pass
    else:  # pragma: no cover
        raise AssertionError("debio propagar el fallo")
    assert cache.get_or_compute(1, flaky) == "ok"
