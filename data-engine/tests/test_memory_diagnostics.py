"""Diagnostico de memoria: gate (404/403), salida sin valores y degradacion."""
from __future__ import annotations

import tracemalloc
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.routes import memory_diagnostics as route
from app.core import memdiag

_REAL_HEADROOM = memdiag.cgroup_headroom_bytes
TOKEN = "t" * 40
H = {"X-Memory-Diagnostics-Token": TOKEN}


async def _noop(request):
    return None


def _client(monkeypatch, *, enabled=True, token=TOKEN, limiter=True):
    monkeypatch.setattr(
        route, "get_settings",
        lambda: SimpleNamespace(memory_diagnostics_enabled=enabled, memory_diagnostics_token=token),
    )
    if limiter:
        monkeypatch.setattr(route, "enforce_diagnostics_rate_limit", _noop)
    app = FastAPI()
    app.include_router(route.router, prefix="/api")
    return TestClient(app)


@pytest.fixture(autouse=True)
def _headroom_ok(monkeypatch):
    monkeypatch.setattr(memdiag, "cgroup_headroom_bytes", lambda: 10**12)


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


def test_top_invalido_con_gate_abierto_se_acota_sin_422(monkeypatch):
    memdiag.start()
    c = _client(monkeypatch)
    for q in ("top=0", "top=51", "top=abc", "top=999", "top=-4", "top="):
        r = c.get(f"/api/admin/memory-diagnostics?{q}", headers=H)
        assert r.status_code == 200, q
        assert len(r.json()["top_lines"]) <= memdiag.MAX_TOP


def test_404_indistinguible_de_ruta_inexistente_con_cualquier_top(monkeypatch):
    c = _client(monkeypatch, enabled=False)
    ref = c.get("/api/no-existe-esta-ruta")
    assert ref.status_code == 404
    for q in ("", "?top=0", "?top=abc", "?top=999", "?top=51"):
        r = c.get("/api/admin/memory-diagnostics" + q)
        assert r.status_code == 404, q
        assert r.json() == ref.json() == {"detail": "Not Found"}
        r2 = c.get("/api/admin/memory-diagnostics" + q, headers=H)
        assert r2.status_code == 404 and r2.json() == ref.json()


@pytest.mark.parametrize("flag", ["0", "false", "False", "no", "", "  ", "basura", None, 0])
def test_flag_no_verdadera_es_404(monkeypatch, flag):
    r = _client(monkeypatch, enabled=flag).get("/api/admin/memory-diagnostics", headers=H)
    assert r.status_code == 404


@pytest.mark.parametrize("flag", ["1", "true", "True", " YES ", "on", True])
def test_flag_verdadera_abre_el_gate(monkeypatch, flag):
    r = _client(monkeypatch, enabled=flag).get("/api/admin/memory-diagnostics", headers=H)
    assert r.status_code == 200


def test_token_corto_o_vacio_cierra_el_gate(monkeypatch):
    for tok in ("corto", "t" * 31, "", None, 12345):
        r = _client(monkeypatch, token=tok).get("/api/admin/memory-diagnostics", headers={"X-Memory-Diagnostics-Token": str(tok)})
        assert r.status_code == 404
    assert _client(monkeypatch, token="t" * 32).get(
        "/api/admin/memory-diagnostics", headers={"X-Memory-Diagnostics-Token": "t" * 32}
    ).status_code == 200


def test_parse_top():
    assert memdiag.parse_top(None) == 20
    assert memdiag.parse_top("abc") == 20
    assert memdiag.parse_top("") == 20
    assert memdiag.parse_top("0") == 1
    assert memdiag.parse_top("-5") == 1
    assert memdiag.parse_top(" 7 ") == 7
    assert memdiag.parse_top("999") == memdiag.MAX_TOP
    assert memdiag.parse_top("50") == 50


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
    monkeypatch.setattr(memdiag, "cgroup_headroom_bytes", _REAL_HEADROOM)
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


def test_variables_de_diagnostico_vacias_o_cortas_no_tumban_settings():
    from app.core.config import Settings

    assert Settings.model_fields["memory_diagnostics_enabled"].default is None
    assert Settings.model_fields["memory_diagnostics_token"].default is None
    for enabled, token in (("", ""), ("basura", "corto"), ("true", "x" * 5), (None, None)):
        s = Settings(memory_diagnostics_enabled=enabled, memory_diagnostics_token=token)
        assert memdiag.gate_open(s) is False
    assert memdiag.gate_open(Settings(memory_diagnostics_enabled="true", memory_diagnostics_token="t" * 32)) is True


def test_rate_limit_cubo_propio(monkeypatch):
    import asyncio
    from types import SimpleNamespace as NS

    from app.core import rate_limit as rl

    cfg = rl.get_settings()
    monkeypatch.setattr(rl, "get_settings", lambda: NS(
        rate_limit_enabled=True, is_local_environment=True, is_production=False,
        redis_url=None, forwarded_allow_ips=getattr(cfg, "forwarded_allow_ips", ""),
    ))
    monkeypatch.setattr(rl, "public_client_ip", lambda request, settings: "1.2.3.4")
    seen = []

    async def fake_hit(key, **kw):
        seen.append(key)
        return 1, 1, False

    monkeypatch.setattr(rl, "_record_hit", fake_hit)
    req = NS(headers={}, client=NS(host="1.2.3.4"), method="GET", url=NS(path="/x"))
    asyncio.run(rl.enforce_public_ip_rate_limit(req))
    asyncio.run(rl.enforce_diagnostics_rate_limit(req))
    assert len(seen) == 2 and seen[0] != seen[1]
    assert rl.DIAGNOSTICS_LIMIT_PER_MINUTE <= 10

    async def over(key, **kw):
        return rl.DIAGNOSTICS_LIMIT_PER_MINUTE + 1, 7, False

    monkeypatch.setattr(rl, "_record_hit", over)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as e:
        asyncio.run(rl.enforce_diagnostics_rate_limit(req))
    assert e.value.status_code == 429
    # el cubo del ICS sigue con su propio limite
    async def feed_ok(key, **kw):
        return rl.DIAGNOSTICS_LIMIT_PER_MINUTE + 1, 7, False

    monkeypatch.setattr(rl, "_record_hit", feed_ok)
    asyncio.run(rl.enforce_public_ip_rate_limit(req))


def test_main_monta_la_ruta_fuera_de_la_firma_y_con_gate(monkeypatch):
    import main as m

    c = TestClient(m.app)
    r = c.get("/api/admin/memory-diagnostics", headers=H)
    assert r.status_code == 404 and r.json() == {"detail": "Not Found"}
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


def test_start_usa_un_solo_frame():
    memdiag.start()
    assert tracemalloc.get_traceback_limit() == 1


def test_token_ok_usa_comparacion_en_tiempo_constante(monkeypatch):
    import hmac

    calls = []
    real = hmac.compare_digest
    monkeypatch.setattr(hmac, "compare_digest", lambda a, b: calls.append((type(a), type(b))) or real(a, b))
    assert memdiag.token_ok("a" * 40, "a" * 40) is True
    assert calls == [(bytes, bytes)]


def _real_limiter(monkeypatch):
    from app.core import rate_limit as rl

    monkeypatch.setattr(rl, "get_settings", lambda: SimpleNamespace(
        rate_limit_enabled=True, is_local_environment=True, is_production=False, redis_url=None))
    monkeypatch.setattr(rl, "public_client_ip", lambda request, settings: "9.9.9.9")
    rl._local_hits.clear() if hasattr(rl, "_local_hits") else None


def test_gate_cerrado_nunca_da_429_aunque_se_supere_el_limite(monkeypatch):
    from app.core import rate_limit as rl

    _real_limiter(monkeypatch)
    calls = []

    async def count(request):
        calls.append(1)
        raise HTTPException(status_code=429, detail="Rate limit exceeded")

    monkeypatch.setattr(route, "enforce_diagnostics_rate_limit", count)
    c = _client(monkeypatch, enabled=False, limiter=False)
    codes = {c.get("/api/admin/memory-diagnostics", headers=H).status_code for _ in range(rl.DIAGNOSTICS_LIMIT_PER_MINUTE + 5)}
    assert codes == {404}
    assert calls == []


def test_gate_abierto_cuenta_y_da_429_al_superar(monkeypatch):
    from app.core import rate_limit as rl

    _real_limiter(monkeypatch)
    n = []

    async def over(key, **kw):
        n.append(key)
        return len(n), 5, False

    monkeypatch.setattr(rl, "_record_hit", over)
    c = _client(monkeypatch, limiter=False)
    codes = [c.get("/api/admin/memory-diagnostics", headers=H).status_code for _ in range(rl.DIAGNOSTICS_LIMIT_PER_MINUTE + 2)]
    assert codes[: rl.DIAGNOSTICS_LIMIT_PER_MINUTE] == [200] * rl.DIAGNOSTICS_LIMIT_PER_MINUTE
    assert codes[rl.DIAGNOSTICS_LIMIT_PER_MINUTE:] == [429, 429]
    # un token malo tambien cuenta (anti fuerza bruta)
    n.clear()
    assert c.get("/api/admin/memory-diagnostics").status_code in (403, 429)
    assert len(n) == 1


def test_app_real_gate_cerrado_14_peticiones_siempre_404(monkeypatch):
    import main as m
    from app.core import rate_limit as rl

    _real_limiter(monkeypatch)
    c = TestClient(m.app)
    codes = [c.get("/api/admin/memory-diagnostics").status_code for _ in range(14)]
    ref = [c.get("/api/no-existe-esta-ruta").status_code for _ in range(14)]
    assert codes == ref == [404] * 14
    assert rl.DIAGNOSTICS_LIMIT_PER_MINUTE < 14


def test_sin_limite_legible_no_hace_snapshot(monkeypatch):
    memdiag.start()
    monkeypatch.setattr(memdiag, "cgroup_headroom_bytes", lambda: None)
    taken = []
    monkeypatch.setattr(tracemalloc, "take_snapshot", lambda: taken.append(1))
    out = memdiag.report(5)
    assert out["snapshot_skipped"] == "headroom_unknown"
    assert taken == [] and "top_lines" not in out and "top_files" not in out
    assert out["tracemalloc_enabled"] is True and "traced_current_bytes" in out


@pytest.mark.parametrize("max_content", ["max", "", "abc", None])
def test_memory_max_ilegible_o_max_da_headroom_none(monkeypatch, tmp_path, max_content):
    cur = tmp_path / "current"
    cur.write_text("100\n")
    mx = tmp_path / "max"
    if max_content is not None:
        mx.write_text(max_content + "\n")
    files = {"/sys/fs/cgroup/memory.max": mx, "/sys/fs/cgroup/memory.current": cur}
    real = memdiag.Path
    monkeypatch.setattr(memdiag, "Path", lambda p: real(files[p]) if p in files else real(p))
    monkeypatch.setattr(memdiag, "cgroup_headroom_bytes", _REAL_HEADROOM)
    assert memdiag.cgroup_headroom_bytes() is None


def test_memory_max_numerico_da_margen_real(monkeypatch, tmp_path):
    cur = tmp_path / "current"
    cur.write_text("100\n")
    mx = tmp_path / "max"
    mx.write_text("1000\n")
    files = {"/sys/fs/cgroup/memory.max": mx, "/sys/fs/cgroup/memory.current": cur}
    real = memdiag.Path
    monkeypatch.setattr(memdiag, "Path", lambda p: real(files[p]) if p in files else real(p))
    monkeypatch.setattr(memdiag, "cgroup_headroom_bytes", _REAL_HEADROOM)
    assert memdiag.cgroup_headroom_bytes() == 900
