"""Diagnostico de memoria: gate (404/403), salida sin valores y degradacion."""
from __future__ import annotations

import tracemalloc
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import memory_diagnostics as route
from app.core import memdiag

TOKEN = "t" * 40
H = {"X-Memory-Diagnostics-Token": TOKEN}


def _client(monkeypatch, *, enabled=True, token=TOKEN):
    monkeypatch.setattr(
        route, "get_settings",
        lambda: SimpleNamespace(memory_diagnostics_enabled=enabled, memory_diagnostics_token=token),
    )
    app = FastAPI()
    app.include_router(route.router, prefix="/api")
    return TestClient(app)


@pytest.fixture(autouse=True)
def _stop_tracing():
    yield
    if tracemalloc.is_tracing():
        tracemalloc.stop()


def test_flag_apagada_es_404_aun_con_token_correcto(monkeypatch):
    r = _client(monkeypatch, enabled=False).get("/api/admin/memory-diagnostics", headers=H)
    assert r.status_code == 404


def test_flag_encendida_sin_token_configurado_es_404(monkeypatch):
    c = _client(monkeypatch, token=None)
    assert c.get("/api/admin/memory-diagnostics", headers=H).status_code == 404
    c = _client(monkeypatch, token="")
    assert c.get("/api/admin/memory-diagnostics", headers=H).status_code == 404


def test_sin_cabecera_o_token_incorrecto_es_403(monkeypatch):
    c = _client(monkeypatch)
    assert c.get("/api/admin/memory-diagnostics").status_code == 403
    r = c.get("/api/admin/memory-diagnostics", headers={"X-Memory-Diagnostics-Token": "x" * 40})
    assert r.status_code == 403
    assert c.get("/api/admin/memory-diagnostics", headers={"X-Memory-Diagnostics-Token": ""}).status_code == 403


def test_403_no_llama_a_report(monkeypatch):
    called = []
    monkeypatch.setattr(route.memdiag, "report", lambda top: called.append(top) or {})
    c = _client(monkeypatch)
    c.get("/api/admin/memory-diagnostics")
    assert called == []


def test_top_fuera_de_rango_es_422(monkeypatch):
    c = _client(monkeypatch)
    assert c.get("/api/admin/memory-diagnostics?top=0", headers=H).status_code == 422
    assert c.get("/api/admin/memory-diagnostics?top=51", headers=H).status_code == 422


def test_sin_tracemalloc_devuelve_solo_contadores(monkeypatch):
    r = _client(monkeypatch).get("/api/admin/memory-diagnostics", headers=H)
    assert r.status_code == 200
    body = r.json()
    assert body["tracemalloc_enabled"] is False
    assert "top_lines" not in body and "top_files" not in body


def test_salida_sin_valores_ni_contenido(monkeypatch):
    memdiag.start()
    canary = ["SECRETO-TENANT-ACME-" + "z" * 5000 for _ in range(50)]
    r = _client(monkeypatch).get("/api/admin/memory-diagnostics?top=10", headers=H)
    assert r.status_code == 200
    raw = r.text
    assert "SECRETO-TENANT-ACME" not in raw and "zzzzz" not in raw
    body = r.json()
    assert set(body) <= {
        "process_kb", "cgroup_headroom_bytes", "tracemalloc_enabled",
        "traced_current_bytes", "traced_peak_bytes", "tracemalloc_overhead_bytes",
        "snapshot_skipped", "top_lines", "top_files",
    }
    assert 1 <= len(body["top_lines"]) <= 10
    for row in body["top_lines"]:
        assert set(row) == {"file", "line", "size_bytes", "count"}
        assert isinstance(row["file"], str) and isinstance(row["line"], int)
        assert isinstance(row["size_bytes"], int) and isinstance(row["count"], int)
    for row in body["top_files"]:
        assert set(row) == {"file", "size_bytes", "count"}
    assert len(canary) == 50


def test_top_respeta_el_limite(monkeypatch):
    memdiag.start()
    keep = [bytearray(100) for _ in range(500)]
    body = _client(monkeypatch).get("/api/admin/memory-diagnostics?top=3", headers=H).json()
    assert len(body["top_lines"]) == 3 and len(body["top_files"]) <= 3
    assert len(keep) == 500


def test_poco_margen_omite_el_snapshot(monkeypatch):
    memdiag.start()
    monkeypatch.setattr(memdiag, "cgroup_headroom_bytes", lambda: memdiag.MIN_HEADROOM_BYTES - 1)
    taken = []
    monkeypatch.setattr(tracemalloc, "take_snapshot", lambda: taken.append(1))
    out = memdiag.report(5)
    assert out["snapshot_skipped"] == "low_headroom"
    assert taken == [] and "top_lines" not in out


def test_margen_justo_si_toma_snapshot(monkeypatch):
    memdiag.start()
    monkeypatch.setattr(memdiag, "cgroup_headroom_bytes", lambda: memdiag.MIN_HEADROOM_BYTES)
    assert "top_lines" in memdiag.report(5)


def test_start_es_idempotente():
    assert memdiag.start() is True
    assert memdiag.start() is False
    assert tracemalloc.is_tracing()


def test_token_ok():
    assert memdiag.token_ok("a" * 40, "a" * 40) is True
    assert memdiag.token_ok("a" * 40, "b" * 40) is False
    assert memdiag.token_ok("a" * 40, None) is False
    assert memdiag.token_ok(None, "a" * 40) is False
    assert memdiag.token_ok("", "") is False


def test_clean_path_recorta_site_packages_y_rutas_largas():
    assert memdiag._clean_path("/usr/lib/python3.12/site-packages/pandas/core/frame.py") == "pandas/core/frame.py"
    assert memdiag._clean_path("/home/u/app/a/b/c/d/e.py") == "b/c/d/e.py"
    assert memdiag._clean_path("C:\\x\\y.py") == "C:/x/y.py"


def test_cgroup_headroom(monkeypatch, tmp_path):
    vals = {"/sys/fs/cgroup/memory.max": 1000, "/sys/fs/cgroup/memory.current": 400}
    monkeypatch.setattr(memdiag, "_read_int", lambda p: vals.get(p))
    assert memdiag.cgroup_headroom_bytes() == 600
    vals["/sys/fs/cgroup/memory.current"] = 1500
    assert memdiag.cgroup_headroom_bytes() == 0
    vals["/sys/fs/cgroup/memory.max"] = None
    assert memdiag.cgroup_headroom_bytes() is None


def test_read_int(tmp_path, monkeypatch):
    f = tmp_path / "n"
    f.write_text("123\n")
    assert memdiag._read_int(str(f)) == 123
    f.write_text("max\n")
    assert memdiag._read_int(str(f)) is None
    assert memdiag._read_int(str(tmp_path / "no")) is None


def test_proc_status_solo_claves_numericas(monkeypatch, tmp_path):
    f = tmp_path / "status"
    f.write_text("Name:\tpython\nVmRSS:\t  1234 kB\nVmHWM:\t5 kB\nVmSwap:\tx kB\nThreads:\t7\nUid:\t1\n")
    real = memdiag.Path
    monkeypatch.setattr(memdiag, "Path", lambda p: real(f) if p == "/proc/self/status" else real(p))
    assert memdiag.proc_status_kb() == {"VmRSS": 1234, "VmHWM": 5, "Threads": 7}
    monkeypatch.setattr(memdiag, "Path", lambda p: real(tmp_path / "nada"))
    assert memdiag.proc_status_kb() == {}


def test_settings_por_defecto_apagado():
    from app.core.config import Settings

    s = Settings.model_construct()
    assert Settings.model_fields["memory_diagnostics_enabled"].default is False
    assert Settings.model_fields["memory_diagnostics_token"].default is None
    assert s is not None
    with pytest.raises(Exception):
        Settings(memory_diagnostics_token="corto")


def test_main_monta_la_ruta_fuera_de_la_firma_y_con_gate(monkeypatch):
    import main as m

    c = TestClient(m.app)
    r = c.get("/api/admin/memory-diagnostics", headers=H)
    assert r.status_code == 404 and r.json() == {"detail": "Not found"}
    monkeypatch.setattr(
        route, "get_settings",
        lambda: SimpleNamespace(memory_diagnostics_enabled=True, memory_diagnostics_token=TOKEN),
    )
    assert c.get("/api/admin/memory-diagnostics").status_code == 403
    ok = c.get("/api/admin/memory-diagnostics", headers=H)
    assert ok.status_code == 200 and ok.json()["tracemalloc_enabled"] is False


def test_report_limita_top_aunque_se_llame_directo(monkeypatch):
    memdiag.start()
    monkeypatch.setattr(memdiag, "MAX_TOP", 2)
    keep = [bytearray(64) for _ in range(300)]
    out = memdiag.report(10_000)
    assert len(out["top_lines"]) == 2
    assert len(memdiag.report(0)["top_lines"]) == 1
    assert len(keep) == 300
