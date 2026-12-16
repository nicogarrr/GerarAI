"""Frescura por componente en /api/health (frente estado/fiabilidad).

Motivo (14-dic-2026): /estado decia «Operativo: todo responde» con la
ingesta de noticias parada desde el 12-dic, las notificaciones desde el
11-dic, proveedores con limites y tareas programadas «Sin comprobar».
Health ahora resume los latidos del planificador por componente y la
sonda web degrada el agregado si algo esta stale o no consta.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.api.routes import health

NOW = datetime(2026, 12, 14, 20, 0, tzinfo=UTC)


def test_freshness_entry_ok_stale_unknown_y_futuro():
    fresh = NOW - timedelta(minutes=10)
    assert health._freshness_entry([None, fresh], 900, now=NOW) == {
        "state": "ok",
        "last_run_at": fresh.isoformat(),
    }
    old = NOW - timedelta(days=2)
    assert health._freshness_entry([old], 7_200, now=NOW)["state"] == "stale"
    assert health._freshness_entry([None, None], 900, now=NOW) == {
        "state": "unknown",
        "last_run_at": None,
    }
    # Latido futuro mas alla del desfase: dato corrupto, no frescura.
    future = NOW + timedelta(hours=3)
    assert health._freshness_entry([future], 900, now=NOW)["state"] == "stale"


def test_freshness_future_beyond_skew_cannot_mask_another_heartbeat():
    valid = NOW - timedelta(minutes=10)
    invalid_future = NOW + timedelta(seconds=61)
    assert health._freshness_entry([invalid_future, None, valid], 900, now=NOW) == {
        "state": "ok",
        "last_run_at": valid.isoformat(),
    }


def test_freshness_keeps_reported_past_and_existing_skew_boundary():
    expired = NOW - timedelta(seconds=901)
    bad_future = NOW + timedelta(seconds=61)
    assert health._freshness_entry([expired, bad_future], 900, now=NOW) == {
        "state": "stale",
        "last_run_at": expired.isoformat(),
    }
    tolerated = NOW + timedelta(seconds=60)
    assert health._freshness_entry([bad_future, expired, tolerated], 900, now=NOW) == {
        "state": "ok",
        "last_run_at": tolerated.isoformat(),
    }


def test_public_health_keeps_verified_scheduler_despite_one_future_job(monkeypatch):
    import asyncio

    from app.services import scheduler_heartbeat

    valid = NOW - timedelta(seconds=30)
    fake_runs = {
        "queue_watchdog": NOW + timedelta(minutes=2),
        "source_health_watchdog": valid,
    }
    monkeypatch.setattr(scheduler_heartbeat, "last_runs", lambda _ids: fake_runs)
    read_freshness = health._freshness_status
    monkeypatch.setattr(health, "_freshness_status", lambda: read_freshness(now=NOW))
    monkeypatch.setattr(
        health, "get_settings", lambda: SimpleNamespace(workers_enabled=False)
    )
    monkeypatch.setattr(health, "_database_status", lambda: "ok")
    monkeypatch.setattr(health, "_providers_status", lambda: {"state": "unknown"})
    monkeypatch.setattr(health, "_git_version", lambda: "main-test")
    monkeypatch.setattr(health, "schema_migration_issues", lambda: [])

    result = asyncio.run(health.health())

    assert result["status"] == "ok"
    assert result["scheduler"]["running"] is True
    assert result["freshness"]["scheduler"]["last_run_at"] == valid.isoformat()
    assert result["freshness"]["notifications"]["state"] == "unknown"


def test_scheduler_externo_observable_por_latido(monkeypatch):
    monkeypatch.setattr(
        health, "get_settings", lambda: SimpleNamespace(workers_enabled=False)
    )
    ok = health._scheduler_status(
        {"scheduler": {"state": "ok", "last_run_at": NOW.isoformat()}}
    )
    assert ok["running"] is True and ok["last_run_at"] == NOW.isoformat()
    stale = health._scheduler_status(
        {"scheduler": {"state": "stale", "last_run_at": NOW.isoformat()}}
    )
    assert stale["running"] is False
    unknown = health._scheduler_status(
        {"scheduler": {"state": "unknown", "last_run_at": None}}
    )
    assert unknown["running"] is None


def test_providers_con_freno_es_degradado_y_sin_senal_unknown(monkeypatch):
    registry = SimpleNamespace(overall_status=lambda: "unknown")
    monkeypatch.setattr(health, "get_data_source_registry", lambda: registry)
    monkeypatch.setattr(health, "_open_provider_brakes", lambda: [{"provider": "sec"}])
    assert health._providers_status() == {"state": "degraded"}
    monkeypatch.setattr(health, "_open_provider_brakes", lambda: [])
    assert health._providers_status() == {"state": "unknown"}
    registry.overall_status = lambda: "healthy"
    assert health._providers_status() == {"state": "ok"}


def test_frenos_de_noticias_no_degradan_agregado(monkeypatch):
    # GDELT, Google News y Yahoo RSS son carriles de noticias con
    # fallback entre si y ``news`` vigila la frescura real: su freno 429
    # no debe marcar todo providers (precios/fundamentales) degradado.
    # Medido en prod el 16-dic-2026: freno google-news abierto con
    # registro healthy y noticias frescas dejaba providers degradado.
    # El freno ``yahoo`` es el mismo carril de noticias por ticker
    # (Yahoo Finance RSS), no la chart API de precios: esa degrada por
    # el registro ``yahoo_finance`` (AGGREGATE_SOURCES). Solo el freno
    # de fundamentales (sec) degrada por esta via.
    registry = SimpleNamespace(overall_status=lambda: "healthy")
    monkeypatch.setattr(health, "get_data_source_registry", lambda: registry)
    monkeypatch.setattr(
        health,
        "_open_provider_brakes",
        lambda: [
            {"provider": "gdelt"},
            {"provider": "google-news"},
            {"provider": "yahoo"},
        ],
    )
    assert health._providers_status() == {"state": "ok"}
    monkeypatch.setattr(
        health,
        "_open_provider_brakes",
        lambda: [{"provider": "google-news"}, {"provider": "sec"}],
    )
    assert health._providers_status() == {"state": "degraded"}
