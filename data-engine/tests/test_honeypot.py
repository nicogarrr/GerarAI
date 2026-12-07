"""Bateria del honeypot (pentest fase 2): superficies, canarios, alertas,
aislamiento por construccion y contratos de no-oraculo."""

from __future__ import annotations

import ast
import re
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.services import honeypot

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def trap_client():
    from app.api.routes.honeypot import router

    # Como prod: sin docs reales, asi la trampa es quien responde /docs.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(router)
    honeypot._reset_alerts()
    return TestClient(app, client=("198.51.100.23", 5000))


# --- Superficies y canarios ---


def test_superficies_sirven_fixtures_con_canario(trap_client):
    assert trap_client.get("/.env").status_code == 200
    assert honeypot.CANARY_API_KEY in trap_client.get("/.env").text
    assert honeypot.CANARY_API_KEY in trap_client.get("/config.json").text
    for path in ("/docs", "/redoc", "/wp-login.php", "/api/admin"):
        res = trap_client.get(path)
        assert res.status_code == 200
        assert "Admin" in res.text


def test_openapi_falso_no_lista_ninguna_ruta_real():
    import main

    reales = {getattr(r, "path", "") for r in main.app.routes}
    falsas = set(honeypot.FAKE_OPENAPI["paths"])
    assert falsas
    assert falsas & reales == set(), f"el openapi falso lista rutas reales: {falsas & reales}"


def test_ningun_canario_tiene_formato_de_clave_real():
    # Las firmas reales aceptadas son 64 hex minusculas; un canario con ese
    # formato podria colisionar con una clave legitima.
    for canary in honeypot.CANARIES:
        assert re.fullmatch(r"[0-9a-f]{64}", canary) is None


def test_404_fuera_de_trampa_identico_al_real(trap_client):
    res = trap_client.get("/api/esto-no-existe")
    assert res.status_code == 404
    assert res.json() == {"detail": "Not Found"}


# --- Alertas ---


def test_agregacion_una_alerta_por_ip_y_hora(trap_client, monkeypatch):
    enviadas = []
    monkeypatch.setattr(honeypot, "_send_webhook", lambda text: enviadas.append(text) or "delivered")
    trap_client.get("/.env")
    trap_client.get("/config.json")
    trap_client.get("/docs")
    assert len(enviadas) == 1


def test_tope_global_diario_con_suprimidas_en_log(monkeypatch, caplog):
    enviadas = []
    monkeypatch.setattr(honeypot, "_send_webhook", lambda text: enviadas.append(text) or "delivered")
    honeypot._reset_alerts()
    honeypot._day_bucket.update(
        {"day": time.strftime("%Y-%m-%d"), "sent": honeypot.GLOBAL_DAILY_CAP, "suppressed": 0}
    )
    with caplog.at_level("WARNING", logger="gerarai.honeypot"):
        # La clave canario alerta siempre, pero dentro del tope global.
        assert honeypot.canary_presented(honeypot.CANARY_API_KEY, "203.0.113.9") is True
    assert enviadas == []
    assert honeypot._day_bucket["suppressed"] == 1
    assert "honeypot_alert_suppressed" in caplog.text


def test_sin_webhook_configurado_solo_log(caplog):
    honeypot._reset_alerts()
    with caplog.at_level("INFO", logger="gerarai.honeypot"):
        result = honeypot._send_webhook("prueba")
    assert result == "log_only"  # default sin ALERT_EMAIL_WEBHOOK_URL: sin error


# --- Canario en auth ---


def test_canario_en_firma_alertan_sin_cambiar_el_401(monkeypatch):
    from types import SimpleNamespace

    import app.core.auth as auth_module

    settings = SimpleNamespace(
        research_auth_required=True,
        research_auth_secret="0" * 32,
        research_auth_max_age_seconds=300,
        research_auth_strict_binding=False,
        is_production=False,
        is_local_environment=True,
    )
    monkeypatch.setattr(auth_module, "get_settings", lambda: settings)
    alertas = []
    monkeypatch.setattr(honeypot, "_send_webhook", lambda text: alertas.append(text) or "delivered")
    honeypot._reset_alerts()

    app = FastAPI()

    from fastapi import Depends

    @app.get("/probe")
    def probe(principal=Depends(auth_module.get_research_principal)):
        return {"ok": True}  # pragma: no cover

    client = TestClient(app, raise_server_exceptions=False, client=("203.0.113.77", 5000))
    res = client.get(
        "/probe",
        headers={
            "x-cavaai-user": "x",
            "x-cavaai-tenant": "y",
            "x-cavaai-timestamp": "1",
            "x-cavaai-signature": honeypot.CANARY_API_KEY,
        },
    )
    assert res.status_code == 401  # la respuesta no cambia
    assert len(alertas) == 1 and "canario" in alertas[0]


def test_firma_no_canario_no_alerta():
    alertas = []
    orig = honeypot._send_webhook
    honeypot._send_webhook = lambda text: alertas.append(text) or "delivered"  # noqa: ARG001
    try:
        honeypot._reset_alerts()
        assert honeypot.canary_presented("f" * 64, "203.0.113.9") is False
    finally:
        honeypot._send_webhook = orig
    assert alertas == []


# --- Aislamiento por construccion ---


def test_honeypot_no_importa_bd_ni_modelos():
    prohibidos = {"app.core.database", "app.models", "app.core.tenancy"}
    for rel in ("app/services/honeypot.py", "app/api/routes/honeypot.py"):
        tree = ast.parse((ROOT / rel).read_text())
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
        assert not (imports & prohibidos), f"{rel} importa {imports & prohibidos}"


def test_en_test_el_honeypot_no_esta_montado():
    # APP_ENV=test en la suite: las trampas no existen (fail-closed).
    from fastapi.testclient import TestClient as TC

    import main

    client = TC(main.app, client=("198.51.100.99", 5000))
    assert client.get("/wp-login.php").status_code == 404
