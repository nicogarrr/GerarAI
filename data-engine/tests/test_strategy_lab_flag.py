"""Flag CAVAAI_ENABLE_STRATEGY_LAB: lecturas siempre, escritura tras flag.

Regresión /propicks/estrategias: con el flag apagado (el compose de
producción ni inyecta la variable) la ruta entera no se montaba, el GET
de veredictos daba 404 y la página solo enseñaba un error de carga. Las
lecturas se montan siempre; ejecutar el lote y crear prerregistros
sigue exigiendo el flag y sin él responde 404.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys

import pytest
from fastapi import HTTPException

CODE = (
    "import main\n"
    "rutas = [p for p in main.app.openapi()[\"paths\"] if \"strategy-lab\" in p]\n"
    "print(len(rutas), \"/api/strategy-lab/verdicts\" in rutas)\n"
)


def _corre(valor):
    env = dict(os.environ)
    env.pop("CAVAAI_ENABLE_STRATEGY_LAB", None)
    if valor is not None:
        env["CAVAAI_ENABLE_STRATEGY_LAB"] = valor
    r = subprocess.run([sys.executable, "-c", CODE], env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-2000:]
    n_rutas, verdicts = r.stdout.strip().split()
    return int(n_rutas), verdicts == "True"


def test_sin_variable_las_lecturas_estan_montadas():
    n_rutas, verdicts = _corre(None)
    assert n_rutas >= 1 and verdicts


def test_cero_las_lecturas_estan_montadas():
    n_rutas, verdicts = _corre("0")
    assert n_rutas >= 1 and verdicts


def test_uno_monta_la_ruta():
    n_rutas, verdicts = _corre("1")
    assert n_rutas >= 1 and verdicts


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
