"""Singleflight + SWR de /alerts/open-count.

Medido en produccion el 2026-12-15: 51.685 alertas abiertas; la campana
sondea cada ~60 s (n=5/300 s) y el TTL era 60 s, asi que casi cada
sondeo llegaba vencido y el lider pagaba la proyeccion de ~38.000
abiertas EN la request (10,8-11,7 s, 15 lentos en 28 min) pese a
singleflight (#9184) y huella de proyeccion (#9188, cambia con el churn
constante de altas/acks). Ahora: fresco 120 s; vencido se sirve la copia
al instante y refresca un solo hilo de fondo; invalidate() marca
vencida sin borrar.
"""

import threading
import time

from app.api.routes.alerts import _SingleFlightTTLCache


def _manual_spawn():
    """Spawn que encola el refresco para ejecutarlo cuando el test diga."""
    pending = []
    return pending, pending.append


def test_concurrentes_en_frio_comparten_un_solo_calculo():
    cache = _SingleFlightTTLCache(ttl_s=120.0)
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


def test_vencido_sirve_copia_sin_bloquear_y_refresca_detras():
    now = [1000.0]
    pending, spawn = _manual_spawn()
    cache = _SingleFlightTTLCache(ttl_s=120.0, clock=lambda: now[0], spawn=spawn)
    calls = []

    def compute():
        calls.append(1)
        return len(calls)

    assert cache.get_or_compute(1, compute) == 1
    assert cache.get_or_compute(1, compute) == 1  # fresco
    assert cache.get_or_compute(2, compute) == 2  # otro tenant, otro calculo

    now[0] += 121  # TTL vencido, como el sondeo de los ~60 s x2
    # Sirve la copia al instante (sin ejecutar el refresco) y encola uno.
    assert cache.get_or_compute(1, compute) == 1
    assert len(pending) == 1
    # Sondeos repetidos mientras refresca: misma copia, ningun refresco mas.
    assert cache.get_or_compute(1, compute) == 1
    assert len(pending) == 1

    pending.pop()()  # el hilo de fondo termina
    assert cache.get_or_compute(1, compute) == 3  # valor refrescado, fresco
    assert len(pending) == 0


def test_refresco_usa_su_propio_compute_no_el_de_la_request():
    now = [1000.0]
    pending, spawn = _manual_spawn()
    cache = _SingleFlightTTLCache(ttl_s=120.0, clock=lambda: now[0], spawn=spawn)
    assert cache.get_or_compute(1, lambda: "frio") == "frio"
    now[0] += 121
    # La request solo aporta el compute en frio; el refresco (sesion
    # propia en produccion) es el que corre en fondo.
    assert cache.get_or_compute(
        1, lambda: "request", refresh=lambda: "fondo",
    ) == "frio"
    pending.pop()()
    assert cache.get_or_compute(1, lambda: "request") == "fondo"


def test_invalidate_no_borra_ni_bloquea_y_converge_tras_refresco():
    now = [1000.0]
    pending, spawn = _manual_spawn()
    cache = _SingleFlightTTLCache(ttl_s=120.0, clock=lambda: now[0], spawn=spawn)
    calls = []

    def compute():
        calls.append(1)
        return len(calls)

    assert cache.get_or_compute(1, compute) == 1
    cache.invalidate(1)  # accion sobre una alerta
    # No hay 11 s en request tras el ack: copia + refresco en fondo.
    assert cache.get_or_compute(1, compute) == 1
    assert len(pending) == 1
    pending.pop()()
    assert cache.get_or_compute(1, compute) == 2


def test_invalidate_durante_refresco_no_marca_fresco_lo_anterior():
    now = [1000.0]
    pending, spawn = _manual_spawn()
    cache = _SingleFlightTTLCache(ttl_s=120.0, clock=lambda: now[0], spawn=spawn)
    calls = []

    def compute():
        calls.append(1)
        return len(calls)

    assert cache.get_or_compute(1, compute) == 1
    now[0] += 121
    assert cache.get_or_compute(1, compute) == 1
    cache.invalidate(1)  # ack mientras el refresco aun no ha guardado
    pending.pop()()  # guarda un conteo previo al ack: queda vencido
    assert cache.get_or_compute(1, compute) == 2  # copia, y encola otro
    assert len(pending) == 1
    pending.pop()()
    assert cache.get_or_compute(1, compute) == 3


def test_fallo_de_refresco_conserva_copia_y_reintenta_tras_backoff():
    now = [1000.0]
    pending, spawn = _manual_spawn()
    cache = _SingleFlightTTLCache(
        ttl_s=120.0, retry_s=30.0, clock=lambda: now[0], spawn=spawn,
    )
    assert cache.get_or_compute(1, lambda: "ok") == "ok"
    now[0] += 121

    def boom():
        raise RuntimeError("db caida")

    assert cache.get_or_compute(1, boom) == "ok"  # copia, no un cero
    pending.pop()()  # refresco fallido: no envenena ni borra
    assert cache.get_or_compute(1, lambda: "nuevo") == "ok"
    assert len(pending) == 0  # backoff: no reintenta en cada sondeo
    now[0] += 31
    assert cache.get_or_compute(1, lambda: "nuevo") == "ok"
    assert len(pending) == 1
    pending.pop()()
    assert cache.get_or_compute(1, lambda: "otro") == "nuevo"


def test_fallo_del_lider_en_frio_no_envenena_la_cache():
    cache = _SingleFlightTTLCache(ttl_s=120.0)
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
