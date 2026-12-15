"""Arranque/swap/memoria (2026-12-15): apagado limpio, warmups escalonados, cotas.

Evidencia de produccion que motiva cada test: scheduler con exit 137 en cada
swap (PID 1 sin handler SIGTERM), primer /health/ready de 9,3 s con seis
warmups simultaneos en t=0, y refresco SWR de movers_cache insertando claves
sin la cota que si tiene el camino bloqueante.
"""
import ast
import signal
from pathlib import Path

import pytest

from app.services import movers_cache as mcache
from app.workers import scheduler as sched

ROOT = Path(__file__).resolve().parents[1]


class _FakeScheduler:
    def __init__(self):
        self.shutdown_calls = []

    def shutdown(self, wait=True):
        self.shutdown_calls.append(wait)


def test_scheduler_sigterm_apaga_y_sale_con_cero(monkeypatch):
    handlers = {}
    monkeypatch.setattr(sched.signal, "signal", lambda sig, fn: handlers.__setitem__(sig, fn))
    fake = _FakeScheduler()
    sched._install_termination_handlers(fake)
    assert signal.SIGTERM in handlers and signal.SIGINT in handlers
    with pytest.raises(SystemExit) as exc:
        handlers[signal.SIGTERM](signal.SIGTERM, None)
    assert exc.value.code == 0
    assert fake.shutdown_calls == [False]  # no espera jobs: son encolados


def test_scheduler_handler_tolera_scheduler_ya_parado(monkeypatch):
    handlers = {}
    monkeypatch.setattr(sched.signal, "signal", lambda sig, fn: handlers.__setitem__(sig, fn))

    class _Stopped(_FakeScheduler):
        def shutdown(self, wait=True):
            raise RuntimeError("not running")

    sched._install_termination_handlers(_Stopped())
    with pytest.raises(SystemExit) as exc:
        handlers[signal.SIGINT](signal.SIGINT, None)
    assert exc.value.code == 0


def test_swr_refresh_respeta_la_cota_de_claves():
    mcache.clear_local()
    try:
        for i in range(mcache._KEYED_MAX):
            mcache._entry_by_key[f"k{i}"] = {"at": 0.0, "version": "v", "value": i, "generation": mcache._generation}
        mcache._background_refresh("nueva", lambda: 99, "v", mcache._generation)
        assert len(mcache._entry_by_key) <= mcache._KEYED_MAX
        assert mcache._entry_by_key["nueva"]["value"] == 99
    finally:
        mcache.clear_local()


def test_swr_fallo_respeta_la_cota_de_claves():
    mcache.clear_local()
    try:
        for i in range(mcache._KEYED_MAX):
            mcache._refresh_failed_at[f"k{i}"] = 0.0

        def boom():
            raise RuntimeError("db down")

        mcache._background_refresh("nueva", boom, "v", mcache._generation)
        assert len(mcache._refresh_failed_at) <= mcache._KEYED_MAX
        assert "nueva" in mcache._refresh_failed_at
    finally:
        mcache.clear_local()


def test_warmups_no_criticos_escalonados_en_el_lifespan():
    tree = ast.parse((ROOT / "main.py").read_text())
    life = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "lifespan")
    delayed = {}
    for node in ast.walk(life):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_start_delayed":
            delayed[ast.unparse(node.args[1])] = ast.unparse(node.args[0])
    # PDF (matplotlib/fuentes) y themes (descargas) no compiten en t=0...
    assert delayed["_start_pdf_warmup"] == "_PDF_WARMUP_DELAY_SECONDS"
    assert delayed["start_themes_warmup"] == "_THEMES_WARMUP_DELAY_SECONDS"
    # ...y lo del camino de peticion sigue inmediato.
    direct = {
        c.func.id
        for c in ast.walk(life)
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
    }
    assert "_start_embedder_warmup" in direct
    assert "start_common_sessions_prewarm" in direct


def test_uvicorn_drena_acotado_antes_del_sigkill():
    # El flag vive en el entrypoint de la imagen: en el CMD del Dockerfile
    # nunca llegaba a produccion porque el swap clona el Cmd del contenedor
    # viejo sobre la imagen nueva (main-275893d9: imagen con el flag,
    # contenedor vivo sin el). Ver docker-entrypoint.sh.
    entrypoint = (ROOT / "docker-entrypoint.sh").read_text()
    assert "--timeout-graceful-shutdown 8" in entrypoint  # < 10 s de docker stop
    dockerfile = (ROOT / "Dockerfile.prod").read_text()
    # Un solo elemento: el clonador del swap solo copia Entrypoint[0]; un
    # ENTRYPOINT ["sh", script] se truncaria a "sh" en el segundo swap.
    assert 'ENTRYPOINT ["/app/docker-entrypoint.sh"]' in dockerfile
