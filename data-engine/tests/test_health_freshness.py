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
    monkeypatch.setattr(health, "_open_provider_brakes", lambda: [{"provider": "yahoo"}])
    assert health._providers_status() == {"state": "degraded"}
    monkeypatch.setattr(health, "_open_provider_brakes", lambda: [])
    assert health._providers_status() == {"state": "unknown"}
    registry.overall_status = lambda: "healthy"
    assert health._providers_status() == {"state": "ok"}


def test_freno_gdelt_suplementario_no_degrada_agregado(monkeypatch):
    # GDELT tiene fallback automatico RSS y ``news`` vigila la frescura real:
    # su disyuntor (abierto casi siempre por 429 del tier gratuito) no debe
    # marcar todo providers degradado. Un carril primario si degrada.
    registry = SimpleNamespace(overall_status=lambda: "unknown")
    monkeypatch.setattr(health, "get_data_source_registry", lambda: registry)
    monkeypatch.setattr(health, "_open_provider_brakes", lambda: [{"provider": "gdelt"}])
    assert health._providers_status() == {"state": "unknown"}
    monkeypatch.setattr(
        health,
        "_open_provider_brakes",
        lambda: [{"provider": "gdelt"}, {"provider": "sec"}],
    )
    assert health._providers_status() == {"state": "degraded"}
