"""Flag CAVAAI_ENABLE_STRATEGY_LAB: lecturas siempre, escritura tras flag.

Regresión /propicks/estrategias: con el flag apagado (el compose de
producción ni inyecta la variable) la ruta entera no se montaba, el GET
de veredictos daba 404 y la página solo enseñaba un error de carga. Las
lecturas se montan siempre; ejecutar el lote y crear prerregistros
sigue exigiendo el flag y sin él responde 404.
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


def test_escritura_sin_flag_es_404(monkeypatch):
    from app.api.routes import strategy_lab

    monkeypatch.delenv("CAVAAI_ENABLE_STRATEGY_LAB", raising=False)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(strategy_lab.run_lote_endpoint(db=None))  # type: ignore[arg-type]
    assert exc.value.status_code == 404


def test_escritura_con_flag_pasa_la_puerta(monkeypatch):
    from app.api.routes import strategy_lab

    monkeypatch.setenv("CAVAAI_ENABLE_STRATEGY_LAB", "1")
    strategy_lab._require_lab_enabled()  # no levanta
