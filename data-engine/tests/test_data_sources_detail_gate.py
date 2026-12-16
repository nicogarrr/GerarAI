"""Contrato anonimo vs autenticado de /api/data-sources (PR data-sources gate).

El endpoint es publico para orquestacion, pero el detalle operativo (vendors,
latencias, cuota de Alpha Vantage, frenos 429 con TTL) es recon para un
atacante: le dice que proveedor agotar y cuando se abre el freno. Anonimos
reciben solo el estado agregado; el detalle exige identidad firmada Research
OS o el token de ops (X-Data-Sources-Token).
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.auth import sign_research_identity

SECRET = "0123456789abcdef0123456789abcdef"
OPS_TOKEN = "ops-token-de-prueba-32-chars-minimo!"


def _settings(**kw):
    base = dict(
        research_auth_secret=SECRET,
        research_auth_max_age_seconds=300,
        research_auth_required=False,
        research_auth_strict_binding=False,
        is_production=False,
        data_sources_token=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture()
def signed_client(monkeypatch):
    """App real con settings controladas (secreto de firma, sin token)."""
    import app.api.routes.health as health_module
    import app.core.auth as auth_module
    import main

    settings = _settings()
    monkeypatch.setattr(health_module, "_data_source_snapshots", {})
    monkeypatch.setattr(health_module, "get_settings", lambda: settings)
    monkeypatch.setattr(auth_module, "get_settings", lambda: settings)
    return TestClient(main.app)


def _signed_headers(ts: str) -> dict[str, str]:
    sig = sign_research_identity(SECRET, tenant_id="t1", user_id="u1", timestamp=ts)
    return {
        "x-cavaai-user": "u1",
        "x-cavaai-tenant": "t1",
        "x-cavaai-timestamp": ts,
        "x-cavaai-signature": sig,
    }


def test_anonimo_solo_estado_binario_en_ambas_rutas(signed_client):
    for path in ("/api/health/data-sources", "/api/data-sources"):
        res = signed_client.get(path)
        assert res.status_code == 200
        data = res.json()
        assert set(data) == {"overall_status"}
        assert data["overall_status"] in {"healthy", "degraded", "unknown"}


def test_identidad_firmada_recibe_el_detalle(signed_client):
    res = signed_client.get("/api/health/data-sources", headers=_signed_headers(str(int(time.time()))))
    assert res.status_code == 200
    data = res.json()
    assert "sources" in data
    assert len(data["sources"]) >= 4
    source_names = [s["name"] for s in data["sources"]]
    assert "Yahoo Finance" in source_names
    assert "Alpha Vantage" in source_names


def test_firma_invalida_es_401_no_binario_anonimo(signed_client):
    headers = _signed_headers(str(int(time.time())))
    headers["x-cavaai-signature"] = "0" * 64
    res = signed_client.get("/api/health/data-sources", headers=headers)
    assert res.status_code == 401


def test_token_ops_valido_recibe_el_detalle(signed_client, monkeypatch):
    import app.api.routes.health as health_module

    settings = _settings(data_sources_token=OPS_TOKEN)
    monkeypatch.setattr(health_module, "get_settings", lambda: settings)
    res = signed_client.get("/api/health/data-sources", headers={"x-data-sources-token": OPS_TOKEN})
    assert res.status_code == 200
    assert "sources" in res.json()


def test_token_ops_invalido_es_403_no_binario_anonimo(signed_client, monkeypatch):
    import app.api.routes.health as health_module

    settings = _settings(data_sources_token=OPS_TOKEN)
    monkeypatch.setattr(health_module, "get_settings", lambda: settings)
    res = signed_client.get("/api/health/data-sources", headers={"x-data-sources-token": "token-incorrecto"})
    assert res.status_code == 403


def test_cabeceras_de_identidad_parciales_no_dan_detalle(signed_client):
    """Contrato todo-o-nada: el mutante all->any en _full_detail_access dejaria
    pasar una peticion con SOLO algunas cabeceras (get_research_principal es
    laxo cuando research_auth_required=false y devuelve None)."""
    ts = str(int(time.time()))
    parciales = {
        "x-cavaai-user": "u1",
        "x-cavaai-tenant": "t1",
        "x-cavaai-timestamp": ts,
        # sin x-cavaai-signature
    }
    res = signed_client.get("/api/health/data-sources", headers=parciales)
    assert res.status_code == 200
    assert set(res.json()) == {"overall_status"}
    solo_firma = {"x-cavaai-signature": "0" * 64}
    res = signed_client.get("/api/health/data-sources", headers=solo_firma)
    assert res.status_code == 200
    assert set(res.json()) == {"overall_status"}


def test_anonimo_no_serializa_fuentes(signed_client, monkeypatch):
    """El carril anonimo no computa summary() (vendors, estados): basta
    overall_status(). Si alguien "optimiza" devolviendo summary() entero,
    este test lo frena."""
    from app.services.data_source_health import DataSourceHealthRegistry

    def _boom(self):
        raise AssertionError("summary() no debe llamarse en el carril anonimo")

    monkeypatch.setattr(DataSourceHealthRegistry, "summary", _boom)
    res = signed_client.get("/api/health/data-sources")
    assert res.status_code == 200
    assert set(res.json()) == {"overall_status"}


def test_overall_status_ligero_coincide_con_summary():
    from app.services.data_source_health import CircuitState, DataSourceHealthRegistry

    registry = DataSourceHealthRegistry.__new__(DataSourceHealthRegistry)
    registry._init_registry()
    assert registry.overall_status() == registry.summary()["overall_status"]
    # Y con una fuente degradada.
    first = next(iter(registry.sources.values()))
    first.state = CircuitState.HALF_OPEN
    first.last_checked_at = __import__("datetime").datetime.now(__import__("datetime").UTC)
    assert registry.overall_status() == "degraded"
    assert registry.summary()["overall_status"] == "degraded"


def test_anonimo_degrada_con_freno_429_abierto(signed_client, monkeypatch):
    """A14: el registry es memoria del proceso API y la ingesta corre en el
    scheduler, así que el agregado anónimo era siempre "unknown" en
    producción. Un freno 429 abierto (Redis, cross-proceso) debe degradar
    el agregado sin revelar proveedor ni TTL."""
    import app.api.routes.health as health_module

    # ``sec`` es el freno de fundamentales que si degrada; el de
    # ``yahoo`` es el RSS de noticias por ticker y no debe degradar el
    # agregado de precios/fundamentales (ver health.py).
    monkeypatch.setattr(
        health_module,
        "_open_provider_brakes",
        lambda: [{"provider": "sec", "key": "k", "ttl_seconds": 42}],
    )
    res = signed_client.get("/api/health/data-sources")
    assert res.status_code == 200
    assert res.json() == {"overall_status": "degraded"}


def test_anonimo_sin_frenos_conserva_el_agregado_del_registry(signed_client, monkeypatch):
    import app.api.routes.health as health_module

    monkeypatch.setattr(health_module, "_open_provider_brakes", lambda: [])
    res = signed_client.get("/api/health/data-sources")
    assert res.status_code == 200
    assert set(res.json()) == {"overall_status"}
    assert res.json()["overall_status"] in {"healthy", "unknown"}


def test_concurrent_anonymous_health_requests_share_a_snapshot(monkeypatch):
    import asyncio
    from threading import Lock

    from starlette.requests import Request

    from app.api.routes import health

    seen = 0
    lock = Lock()

    def registry():
        nonlocal seen
        with lock:
            seen += 1
        time.sleep(0.02)
        return SimpleNamespace(overall_status=lambda: "healthy")

    monkeypatch.setattr(health, "get_data_source_registry", registry)
    monkeypatch.setattr(health, "_degrading_brakes", lambda: [])
    monkeypatch.setattr(health, "_data_source_snapshots", {}, raising=False)

    async def run():
        req = Request({"type": "http", "headers": []})
        responses = await asyncio.gather(*(health.data_sources_health(req) for _ in range(10)))
        assert responses == [{"overall_status": "healthy"}] * 10
        assert await health.data_sources_health(req) == {"overall_status": "healthy"}

    asyncio.run(run())
    assert seen == 1
