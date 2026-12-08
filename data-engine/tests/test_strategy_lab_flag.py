"""Flag CAVAAI_ENABLE_STRATEGY_LAB: la ruta solo se monta con "1".

La variable se lee al importar app.api.router, asi que cada caso corre en un
subproceso con su propio entorno. Mata `if True` (caso "0" y sin variable) y
la eliminacion del flag (caso "1").
"""

from __future__ import annotations

import os
import subprocess
import sys

CODE = (
    "from fastapi.testclient import TestClient\n"
    "import main\n"
    "rutas = [p for p in main.app.openapi()[\"paths\"] if \"strategy-lab\" in p]\n"
    # Sin ruta: el 404 llega sin tocar auth ni DB. Con ruta, el GET necesitaria
    # DB (dependencias Research OS), asi que solo se comprueba el montaje.
    "if rutas:\n"
    "    print(len(rutas), \"MONTADA\")\n"
    "else:\n"
    "    c = TestClient(main.app)\n"
    "    print(0, c.get(\"/api/strategy-lab/data-quality\").status_code)\n"
)


def _corre(valor):
    env = dict(os.environ)
    env.pop("CAVAAI_ENABLE_STRATEGY_LAB", None)
    if valor is not None:
        env["CAVAAI_ENABLE_STRATEGY_LAB"] = valor
    r = subprocess.run([sys.executable, "-c", CODE], env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-2000:]
    n_rutas, status = r.stdout.strip().split()
    return int(n_rutas), status


def test_sin_variable_no_hay_ruta():
    assert _corre(None) == (0, "404")


def test_cero_no_hay_ruta():
    assert _corre("0") == (0, "404")


def test_uno_monta_la_ruta():
    n_rutas, status = _corre("1")
    assert n_rutas >= 1 and status == "MONTADA"
