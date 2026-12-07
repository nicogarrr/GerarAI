"""Re-encolados manuales de propicks: 300 mensajes, 1 corrida.

Residual del carril rate-limit/abuso: POST /api/propicks/prices/refresh y
/api/propicks/radar/scan estan en el tier estandar (300/min por usuario) y
sus actores solo tenian job lease. El lease descarta las copias que SOLAPAN,
pero las encoladas drenan tras el release y cada una corria el barrido
COMPLETO (yfinance top-40 + momentum; radar del universo): 1 minuto de spam
= ~300 corridas encadenadas en la cola COMPUTED.

El patron de los hermanos (_coalesce_on_success: claim SET NX al inicio +
marca fresca por ventana) lo frena: la primera corrida reclama y las 299
restantes skippean con fresh_or_running. Ventana 6 h < cadencia diaria del
scheduler (22:00 y 23:00): el siguiente tick nunca se descarta (guardia de
tests/test_scheduler_coalesce_window_guard.py).
"""

from __future__ import annotations

import threading

from app.workers import dramatiq_app


class FakeRedis:
    """Mini-Redis thread-safe con SET NX y compare-and-delete."""

    def __init__(self):
        self.store = {}
        self.lock = threading.Lock()

    def set(self, key, value, nx=False, ex=None):
        with self.lock:
            if nx and key in self.store:
                return None
            self.store[key] = value
            return True

    def get(self, key):
        with self.lock:
            value = self.store.get(key)
        return value.encode() if isinstance(value, str) else value

    def delete(self, key):
        with self.lock:
            self.store.pop(key, None)

    def eval(self, script, numkeys, *args):
        key, token = args
        with self.lock:
            if self.store.get(key) == token:
                self.store.pop(key)


class _DB:
    def rollback(self):
        pass

    def close(self):
        pass


def _patch_commons(monkeypatch, redis_client):
    monkeypatch.setattr(dramatiq_app, "_redis_client", lambda: redis_client)
    monkeypatch.setattr(dramatiq_app, "_session", lambda tenant_id, user_id: _DB())
    monkeypatch.setattr(dramatiq_app, "acquire_job_lease", lambda *a, **k: object())
    monkeypatch.setattr(dramatiq_app, "release_job_lease", lambda *a, **k: None)


def test_300_encolados_de_prices_1_corrida(monkeypatch):
    import app.services.propicks_price_service as price_service

    runs = []
    monkeypatch.setattr(
        price_service,
        "refresh_propicks_prices",
        lambda db, budget_seconds: runs.append(1) or {"status": "ok", "prices": 40},
    )
    _patch_commons(monkeypatch, FakeRedis())

    results = [dramatiq_app.refresh_propicks_prices(tenant_id=3, user_id="u1") for _ in range(300)]
    assert len(runs) == 1
    assert results[0]["status"] == "ok"
    assert all(r["status"] == "skipped" and r["reason"] == "fresh_or_running" for r in results[1:])


def test_300_encolados_de_radar_1_corrida(monkeypatch):
    import app.services.propicks_radar_job as radar_job

    runs = []
    monkeypatch.setattr(
        radar_job,
        "run_radar_scan",
        lambda db: runs.append(1) or {"status": "ok", "scanned": 1000},
    )
    _patch_commons(monkeypatch, FakeRedis())

    results = [dramatiq_app.propicks_radar_scan(tenant_id=None, user_id=None) for _ in range(300)]
    assert len(runs) == 1
    assert results[0]["status"] == "ok"
    assert all(r["status"] == "skipped" and r["reason"] == "fresh_or_running" for r in results[1:])


def test_error_libera_el_claim_y_la_siguiente_copia_trabaja(monkeypatch):
    """Una corrida que falla NO deja la marca: el reintento trabaja."""
    import app.services.propicks_price_service as price_service

    outcomes = iter(
        [
            RuntimeError("yfinance caido"),
            {"status": "ok", "prices": 40},
        ]
    )
    runs = []

    def flaky(db, budget_seconds):
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        runs.append(1)
        return outcome

    monkeypatch.setattr(price_service, "refresh_propicks_prices", flaky)
    # El error permanente se reporta por error_events: se silencia la salida.
    monkeypatch.setattr(dramatiq_app, "_report_permanent", lambda *a, **k: None)
    _patch_commons(monkeypatch, FakeRedis())

    first = dramatiq_app.refresh_propicks_prices(tenant_id=3, user_id="u1")
    second = dramatiq_app.refresh_propicks_prices(tenant_id=3, user_id="u1")
    assert first["status"] == "error"
    assert second["status"] == "ok"
    assert len(runs) == 1
