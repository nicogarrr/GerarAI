"""Re-encolados manuales de propicks: 300 mensajes, 1 corrida.

Residual del carril rate-limit/abuso: POST /api/propicks/prices/refresh y
/api/propicks/radar/scan estan en el tier estandar (300/min por usuario) y
sus actores solo tenian job lease. El lease descarta las copias que SOLAPAN,
pero las encoladas drenan tras el release y cada una corria el barrido
COMPLETO (yfinance top-40 + momentum; radar del universo): 1 minuto de spam
= ~300 corridas encadenadas en la cola COMPUTED.

Patron de los hermanos (_coalesce_on_success) con dos ajustes de la
revision de A2:

- El radar devuelve status completed/company_budget/time_budget/
  provider_throttled, nunca "ok": con el criterio por defecto el claim se
  liberaba siempre y la coalescencia era inerte. ok_statuses=("completed",)
  lo fija con el status REAL; los parciales (presupuesto agotado, cursor
  reanudable) liberan el claim como sus hermanos.
- El tick PROGRAMADO (scheduled=True) nunca queda bloqueado por el claim
  de una pulsacion manual (POST a las 16:00 con ventana de 6 h: job diario
  de las 22:00 en skipped). Trabaja siempre y renueva la marca fresca.

Ventana 6 h < cadencia diaria (22:00/23:00), invariante de
tests/test_scheduler_coalesce_window_guard.py.
"""

from __future__ import annotations

import threading
from unittest.mock import patch

import app.workers.scheduler as sched
from app.workers import dramatiq_app
from app.workers.dramatiq_app import _COALESCE_POLICIES


class FakeRedis:
    """Mini-Redis thread-safe con SET NX, compare-and-delete y TTL con reloj
    controlable (advance): el claim de 6 h puede "caducar" en el test."""

    def __init__(self):
        self.store = {}
        self.lock = threading.Lock()
        self.clock = 0.0

    def advance(self, seconds):
        with self.lock:
            self.clock += seconds

    def _purge(self, key):
        entry = self.store.get(key)
        if entry is not None and entry[1] is not None and entry[1] <= self.clock:
            self.store.pop(key, None)

    def set(self, key, value, nx=False, ex=None):
        with self.lock:
            self._purge(key)
            if nx and key in self.store:
                return None
            self.store[key] = (value, self.clock + ex if ex is not None else None)
            return True

    def get(self, key):
        with self.lock:
            self._purge(key)
            entry = self.store.get(key)
        if entry is None:
            return None
        value = entry[0]
        return value.encode() if isinstance(value, str) else value

    def delete(self, key):
        with self.lock:
            self.store.pop(key, None)

    def eval(self, script, numkeys, *args):
        key, token = args
        with self.lock:
            self._purge(key)
            entry = self.store.get(key)
            if entry is not None and entry[0] == token:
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


def test_ventana_literal_anclada():
    """6 h < cadencia diaria: si alguien sube la ventana por encima del tick,
    el job diario puede quedar en skipped y este test lo grita."""
    assert _COALESCE_POLICIES["refresh_propicks_prices"]["window"] == 6 * 3600
    assert _COALESCE_POLICIES["propicks_radar_scan"]["window"] == 6 * 3600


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


def test_prices_el_claim_es_por_tenant(monkeypatch):
    """Dos tenants alternados: cada uno tiene SU corrida (mata el mutante que
    quita ("tenant_id",) de la clave: con clave global el tenant 4 skippea)."""
    import app.services.propicks_price_service as price_service

    runs = []
    monkeypatch.setattr(
        price_service,
        "refresh_propicks_prices",
        lambda db, budget_seconds: runs.append(1) or {"status": "ok", "prices": 40},
    )
    _patch_commons(monkeypatch, FakeRedis())

    results = [
        dramatiq_app.refresh_propicks_prices(tenant_id=tenant, user_id="u1") for tenant in [3, 4] * 150
    ]
    assert len(runs) == 2
    assert results[0]["status"] == "ok" and results[1]["status"] == "ok"
    assert all(r["status"] == "skipped" for r in results[2:])


def test_300_encolados_de_radar_1_corrida_con_status_real(monkeypatch):
    """El radar devuelve completed (nunca ok): es el status que cuenta como
    exito. Con el criterio por defecto el claim se liberaba en cada copia y
    las 300 corrian."""
    import app.services.propicks_radar_job as radar_job

    runs = []
    monkeypatch.setattr(
        radar_job,
        "run_radar_scan",
        lambda db: runs.append(1) or {"status": "completed", "scanned": 1000},
    )
    _patch_commons(monkeypatch, FakeRedis())

    results = [dramatiq_app.propicks_radar_scan(tenant_id=3, user_id="u1") for _ in range(300)]
    assert len(runs) == 1
    assert results[0]["status"] == "completed"
    assert all(r["status"] == "skipped" and r["reason"] == "fresh_or_running" for r in results[1:])


def test_radar_parcial_libera_el_claim(monkeypatch):
    """company_budget/time_budget/provider_throttled: presupuesto agotado con
    cursor reanudable; como sus hermanos, el parcial libera el claim y la
    siguiente copia continua el barrido."""
    import app.services.propicks_radar_job as radar_job

    runs = []
    monkeypatch.setattr(
        radar_job,
        "run_radar_scan",
        lambda db: runs.append(1) or {"status": "company_budget", "scanned": 200},
    )
    _patch_commons(monkeypatch, FakeRedis())

    first = dramatiq_app.propicks_radar_scan(tenant_id=3, user_id="u1")
    second = dramatiq_app.propicks_radar_scan(tenant_id=3, user_id="u1")
    assert first["status"] == "company_budget"
    assert second["status"] == "company_budget"
    assert len(runs) == 2


def test_tick_programado_no_queda_bloqueado_por_claim_manual(monkeypatch):
    """POST manual a las 16:00 (claim 6 h) -> el job diario de las 22:00
    trabaja igual (scheduled=True) y deja marca fresca: las pulsaciones
    manuales posteriores skippean. Mata el mutante que quita el bypass:
    sin el, la corrida programada sale skipped y el dia se pierde."""
    import app.services.propicks_price_service as price_service

    runs = []
    monkeypatch.setattr(
        price_service,
        "refresh_propicks_prices",
        lambda db, budget_seconds: runs.append(1) or {"status": "ok", "prices": 40},
    )
    _patch_commons(monkeypatch, FakeRedis())

    manual = dramatiq_app.refresh_propicks_prices(tenant_id=3, user_id="u1")
    programado = dramatiq_app.refresh_propicks_prices(tenant_id=3, user_id="u1", scheduled=True)
    spam = dramatiq_app.refresh_propicks_prices(tenant_id=3, user_id="u1")
    assert manual["status"] == "ok"
    assert programado["status"] == "ok"
    assert spam["status"] == "skipped" and spam["reason"] == "fresh_or_running"
    assert len(runs) == 2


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


def test_scheduler_encola_ambos_jobs_con_scheduled_true():
    """El partial del scheduler lleva scheduled=True: sin el, el tick diario
    es una copia manual mas y el claim de una pulsacion lo deja en skipped.
    Mata el mutante que quita el kwarg de scheduler.py."""
    jobs = []

    class Fake:
        def add_job(self, func, trigger, id=None, **kw):
            jobs.append((id, func))

    with (
        patch.object(sched, "BlockingScheduler", return_value=Fake()),
        patch.object(sched, "tenant_contexts", return_value=[]),
        patch("app.workers.dramatiq_app._redis_client", return_value=None),
    ):
        sched.build_scheduler()

    found = {}
    for job_id, func in jobs:
        if job_id in ("propicks_prices_daily", "propicks_radar_scan_daily"):
            found[job_id] = dict(getattr(func, "keywords", {}) or {})
    assert set(found) == {"propicks_prices_daily", "propicks_radar_scan_daily"}
    assert found["propicks_prices_daily"].get("scheduled") is True
    assert found["propicks_radar_scan_daily"].get("scheduled") is True


def test_tick_programado_renueva_la_marca_con_el_ttl_de_la_ventana(monkeypatch):
    """Claim manual CADUCADO (>6 h) -> el tick programado trabaja y renueva la
    marca con el TTL de la ventana: el spam posterior skippea. Mata dos
    mutantes: quitar la renovacion (spam correria) y ponerle ex=1 (la marca
    caduca enseguida y el spam corre)."""
    import app.services.propicks_price_service as price_service

    runs = []
    monkeypatch.setattr(
        price_service,
        "refresh_propicks_prices",
        lambda db, budget_seconds: runs.append(1) or {"status": "ok", "prices": 40},
    )
    redis_client = FakeRedis()
    _patch_commons(monkeypatch, redis_client)

    manual = dramatiq_app.refresh_propicks_prices(tenant_id=3, user_id="u1")
    assert manual["status"] == "ok"
    # Pasan mas de 6 h: el claim manual caduca por su TTL.
    redis_client.advance(6 * 3600 + 1)

    programado = dramatiq_app.refresh_propicks_prices(tenant_id=3, user_id="u1", scheduled=True)
    assert programado["status"] == "ok"
    assert len(runs) == 2
    # La marca renovada lleva el TTL de la ventana (21600 s), no otro.
    claim = redis_client.store["coalesce:refresh_propicks_prices:3"]
    assert claim[1] - redis_client.clock == 6 * 3600

    redis_client.advance(60)
    spam = dramatiq_app.refresh_propicks_prices(tenant_id=3, user_id="u1")
    assert spam["status"] == "skipped" and spam["reason"] == "fresh_or_running"
    assert len(runs) == 2


def test_tick_programado_radar_tampoco_queda_bloqueado(monkeypatch):
    """El bypass cubre tambien el radar: quitar bypass_arg solo del radar
    dejaba su job diario (23:00) en skipped tras una pulsacion manual."""
    import app.services.propicks_radar_job as radar_job

    runs = []
    monkeypatch.setattr(
        radar_job,
        "run_radar_scan",
        lambda db: runs.append(1) or {"status": "completed", "scanned": 1000},
    )
    _patch_commons(monkeypatch, FakeRedis())

    manual = dramatiq_app.propicks_radar_scan(tenant_id=3, user_id="u1")
    programado = dramatiq_app.propicks_radar_scan(tenant_id=3, user_id="u1", scheduled=True)
    spam = dramatiq_app.propicks_radar_scan(tenant_id=3, user_id="u1")
    assert manual["status"] == "completed"
    assert programado["status"] == "completed"
    assert spam["status"] == "skipped" and spam["reason"] == "fresh_or_running"
    assert len(runs) == 2
