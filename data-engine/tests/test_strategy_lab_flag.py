"""CAVAAI_ENABLE_STRATEGY_LAB en la API: solo condiciona los prerregistros.

Con la variable desactivada o ausente debe seguir siendo posible auditar
las estrategias manualmente. Las lecturas tampoco dependen de la variable.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient


def test_lecturas_montadas_sin_flag(monkeypatch):
    monkeypatch.delenv("CAVAAI_ENABLE_STRATEGY_LAB", raising=False)
    from app.api.router import api_router
    from app.api.routes import strategy_lab

    # FastAPI puede montar routers de forma diferida, sin atributo path en
    # api_router.routes. Comprobar el despacho HTTP, no la representación interna.
    app = FastAPI()
    app.include_router(api_router)
    app.dependency_overrides[strategy_lab.get_db] = lambda: object()
    monkeypatch.setattr(strategy_lab, "_verdict_rows", lambda db, limit: [])
    monkeypatch.setattr(strategy_lab, "panel_resumen", lambda db: {"estado": "datos_pendientes"})
    with TestClient(app) as client:
        verdicts = client.get("/strategy-lab/verdicts")
        comparison = client.get("/strategy-lab/comparison")
    assert verdicts.status_code == comparison.status_code == 200
    assert verdicts.json()["puede_ejecutar"] is True
    assert comparison.json()["estrategias"] == []


@pytest.mark.parametrize("flag", [None, "0", "1"])
def test_corrida_manual_no_depende_del_flag(monkeypatch, flag):
    from app.api.routes import strategy_lab

    if flag is None:
        monkeypatch.delenv("CAVAAI_ENABLE_STRATEGY_LAB", raising=False)
    else:
        monkeypatch.setenv("CAVAAI_ENABLE_STRATEGY_LAB", flag)
    seen = {}

    def fake_lote(db, tenant_id, seed=0):
        seen["tenant_id"] = tenant_id
        return {"estado": "datos_pendientes", "faltan": ["DTB3"]}

    monkeypatch.setattr(strategy_lab, "ejecutar_lote", fake_lote)

    class FakeDb:
        info = {"tenant_id": "tenant-test"}

    result = asyncio.run(strategy_lab.run_lote_endpoint(db=FakeDb()))  # type: ignore[arg-type]
    assert result["estado"] == "datos_pendientes"
    assert seen["tenant_id"] == "tenant-test"


def test_preregistro_sin_flag_es_404(monkeypatch):
    from app.api.routes import strategy_lab

    monkeypatch.delenv("CAVAAI_ENABLE_STRATEGY_LAB", raising=False)
    body = strategy_lab.PreregIn(nombre="x", hipotesis="y", reglas={})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(strategy_lab.crear_prereg(body=body, db=None))  # type: ignore[arg-type]
    assert exc.value.status_code == 404


def test_escritura_con_flag_pasa_la_puerta(monkeypatch):
    from app.api.routes import strategy_lab

    monkeypatch.setenv("CAVAAI_ENABLE_STRATEGY_LAB", "1")
    strategy_lab._require_lab_enabled()  # no levanta


def test_production_compose_requires_explicit_opt_in_for_strategy_lab():
    from pathlib import Path

    compose = (Path(__file__).resolve().parents[2] / "docker-compose.prod.yml").read_text()
    assert "CAVAAI_ENABLE_STRATEGY_LAB: ${CAVAAI_ENABLE_STRATEGY_LAB:-0}" in compose
