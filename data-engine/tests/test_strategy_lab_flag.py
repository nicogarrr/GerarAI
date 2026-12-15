"""Flag CAVAAI_ENABLE_STRATEGY_LAB: solo prerregistros tras flag.

Regresión /propicks/estrategias: con el flag apagado (el compose de
producción lo deja a 0) primero la ruta entera no se montaba
y después el botón de auditoría nacía deshabilitado: sin veredictos y
sin forma de generarlos desde la app. Lecturas y corrida del lote van
sin flag (tenant autenticado, idempotente, datos_pendientes si faltan
series); crear prerregistros sigue exigiendo el flag.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException


def test_lecturas_montadas_sin_flag(monkeypatch):
    monkeypatch.delenv("CAVAAI_ENABLE_STRATEGY_LAB", raising=False)
    from app.api.router import api_router

    paths = {getattr(route, "path", "") for route in api_router.routes}
    assert "/strategy-lab/verdicts" in paths
    assert "/strategy-lab/comparison" in paths


def test_corrida_sin_flag_no_es_404(monkeypatch):
    from app.api.routes import strategy_lab

    monkeypatch.delenv("CAVAAI_ENABLE_STRATEGY_LAB", raising=False)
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
