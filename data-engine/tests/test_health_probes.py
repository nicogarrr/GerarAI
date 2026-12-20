"""Readiness y health sin work bloqueante ni auto-envenenamiento.

Regresiones que fijan este fichero:
- /api/health es publico y lo consulta la orquestacion. Antes hacia un
  subprocess.run(git) (fork de 2 s), construia un APScheduler completo con 18
  jobs y ejecutaba SQL sincrono, todo en el event loop y en cada request.
- /health/ready compartia un unico ThreadPoolExecutor(4) entre 4 sondas: si
  Redis/Qdrant/el almacenamiento de objetos aceptaban la conexion y no
  respondian, los 4 hilos quedaban ocupados y la sonda de BD ya no encontraba
  ninguno -> 503 permanente con la base de datos sana.
- /health/ready no media el pool: un SELECT 1 sano con el pool retenido 278 s
  (A11, 11-dic-2026) seguia en 200 mientras el motor caia con 92x 503.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import main as main_module
from app.api.routes import health as health_module


@pytest.fixture(autouse=True)
def _sin_cache_de_readiness():
    """La ronda de readiness se cachea 5 s y la sonda de BD de /api/health
    2 s: sin reset, un test heredaria el resultado del anterior en vez de
    sondear con sus mocks."""
    main_module._reset_ready_cache_for_tests()
    health_module._reset_db_probe_cache_for_tests()
    yield
    main_module._reset_ready_cache_for_tests()
    health_module._reset_db_probe_cache_for_tests()


def test_health_db_probe_runs_off_the_event_loop(monkeypatch):
    """El handler async no debe ejecutar SQL síncrono en el loop."""
    import threading

    calls: list[str] = []
    seen: dict[str, int] = {}

    def _probe_database() -> str:
        seen["thread"] = threading.get_ident()
        calls.append("db")
        return "ok"

    monkeypatch.setattr(health_module, "_probe_database", _probe_database)
    result = asyncio.run(health_module.health())
    loop_thread = threading.get_ident()

    assert result["database"] == "ok"
    assert calls == ["db"]
    assert seen["thread"] != loop_thread, "la sonda de BD se ejecutó en el event loop"


def test_health_db_probe_is_cached_and_single_flight(monkeypatch):
    """Una ráfaga de /api/health paga UNA sonda por ventana de TTL, no una
    por petición (BPS-12: la ruta está exenta de rate limit)."""
    calls: list[str] = []

    def _probe() -> str:
        calls.append("db")
        return "ok"

    monkeypatch.setattr(health_module, "_probe_database", _probe)
    for _ in range(5):
        assert health_module._database_status() == "ok"
    assert calls == ["db"], "cada petición pagaba su propia sonda de BD"
    # Ventana expirada: se vuelve a sondear (el estado sigue siendo real).
    ts, value = health_module._db_probe_cache
    monkeypatch.setattr(
        health_module, "_db_probe_cache", (ts - health_module._DB_PROBE_TTL_S, value)
    )
    assert health_module._database_status() == "ok"
    assert calls == ["db", "db"]


def test_health_db_probe_serves_last_known_while_another_probe_runs(monkeypatch):
    """Con la sonda en curso (lock tomado) se sirve el último valor conocido
    en vez de encolar otro checkout; nunca un valor inventado."""
    calls: list[str] = []

    def _probe() -> str:
        calls.append("db")
        return "error:OperationalError"

    monkeypatch.setattr(health_module, "_probe_database", _probe)
    assert health_module._database_status() == "error:OperationalError"
    assert calls == ["db"]
    # Caducado pero con sonda en vuelo: el último estado REAL conocido.
    ts, value = health_module._db_probe_cache
    monkeypatch.setattr(
        health_module, "_db_probe_cache", (ts - health_module._DB_PROBE_TTL_S, value)
    )
    health_module._db_probe_lock.acquire()
    try:
        assert health_module._database_status() == "error:OperationalError"
        assert calls == ["db"], "la petición concurrente pagó otra sonda"
    finally:
        health_module._db_probe_lock.release()


def test_health_does_not_spawn_git_per_request(monkeypatch):
    """_git_version está cacheado: no se paga un fork por request."""
    health_module._git_version.cache_clear()
    monkeypatch.setenv("APP_VERSION", "main-testver")
    try:
        assert health_module._git_version() == "main-testver"
        # Segunda llamada servida desde cache aunque el env cambie.
        monkeypatch.delenv("APP_VERSION")
        assert health_module._git_version() == "main-testver"
    finally:
        health_module._git_version.cache_clear()


def test_health_scheduler_job_count_is_cached(monkeypatch):
    health_module._scheduler_job_count.cache_clear()
    calls: list[int] = []

    class _FakeScheduler:
        def get_jobs(self):
            calls.append(1)
            return [object(), object()]

    import app.workers.scheduler as scheduler_module

    original = scheduler_module.build_scheduler
    scheduler_module.build_scheduler = lambda background=False: _FakeScheduler()
    # El suite apaga los workers; este test necesita la rama activada.
    monkeypatch.setattr(
        health_module,
        "get_settings",
        lambda: SimpleNamespace(workers_enabled=True),
    )
    try:
        first = health_module._scheduler_status()
        second = health_module._scheduler_status()
    finally:
        scheduler_module.build_scheduler = original
        health_module._scheduler_job_count.cache_clear()

    assert first["jobs"] == 2
    assert second["jobs"] == 2
    assert len(calls) == 1, "el scheduler se reconstruyó en el segundo request"


def test_health_scheduler_external_is_unknown_not_stopped(monkeypatch):
    """F7: con WORKERS_ENABLED=false (scheduler en su servicio) no se afirma 'parado'."""
    monkeypatch.setattr(
        health_module,
        "get_settings",
        lambda: SimpleNamespace(workers_enabled=False),
    )
    status = health_module._scheduler_status()
    assert status["enabled"] is False
    assert status["running"] is None
    assert status["external"] is True
    assert "servicio aparte" in status["note"]


def test_prod_compose_passes_app_version_to_backend():
    """F7: sin APP_VERSION la API publica 'main-unknown' (la imagen no lleva git)."""
    from pathlib import Path

    compose = (Path(__file__).resolve().parents[2] / "docker-compose.prod.yml").read_text()
    # El compose puede declarar environment como lista o como mapa (anchors).
    assert (
        "APP_VERSION=${APP_VERSION:-}" in compose
        or "APP_VERSION: ${APP_VERSION:-}" in compose
    )


def test_required_probe_has_its_own_executor():
    """La BD no puede quedarse sin hilo por culpa de las sondas opcionales."""
    required = main_module._HEALTH_REQUIRED_EXECUTOR._max_workers
    optional = main_module._HEALTH_PROBE_EXECUTOR._max_workers
    assert required >= 1
    assert optional >= 1
    # Y el wiring lo usa de verdad.
    import inspect

    source = inspect.getsource(main_module._health_ready_once)
    assert "_HEALTH_REQUIRED_EXECUTOR" in source


def test_ready_reports_ready_even_when_optional_probes_hang(monkeypatch):
    """Tres sondas opcionales colgadas no pueden degradar a 503 la ruta.

    Se reproducen las condiciones reales: el await vence su deadline, pero el
    hilo de la sonda sigue vivo y ocupa el worker.
    """
    import threading

    started = threading.Event()
    release = threading.Event()

    def _hang(_settings) -> str:
        started.set()
        release.wait(timeout=10)
        return "ok"

    # This regression isolates executor starvation, not database latency.
    # Keep the required probe on its real executor and prove it ran off-loop.
    required_threads: list[int] = []
    caller_thread = threading.get_ident()

    def _healthy_database(_settings) -> str:
        required_threads.append(threading.get_ident())
        return "ok"

    monkeypatch.setattr(main_module, "_probe_database", _healthy_database)
    monkeypatch.setattr(main_module, "_probe_redis", _hang)
    monkeypatch.setattr(main_module, "_probe_qdrant", _hang)
    monkeypatch.setattr(main_module, "_probe_minio", _hang)
    monkeypatch.setattr(main_module, "_probe_queues", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_embeddings", lambda _s: "ok")
    # El resto de la ronda tambien doblado: sin esto pool/scheduler/schema/
    # llm corrian reales contra los settings falsos de abajo (schema contra
    # la BD, ausente en el contenedor del gate pre-deploy).
    monkeypatch.setattr(main_module, "_probe_pool", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_scheduler", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_schema", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_llm", lambda _s: "ok")

    settings = SimpleNamespace(
        redis_url="redis://127.0.0.1:6399/0",
        qdrant_url="http://127.0.0.1:6399",
        minio_endpoint="127.0.0.1:6399",
    )
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)

    try:
        checks = asyncio.run(_gather_ready(main_module))
    finally:
        release.set()

    assert checks["database"] == "ok"
    assert required_threads and required_threads[0] != caller_thread
    assert checks["redis"] == "error:TimeoutError"


async def _gather_ready(module):
    """Ejecuta el handler de readiness y devuelve el dict de checks interno."""
    import json

    from fastapi.responses import JSONResponse

    response = await module.health_ready()
    assert isinstance(response, JSONResponse)
    return json.loads(response.body)["checks"]


async def _gather_ready_full(module):
    """Como _gather_ready pero con el codigo HTTP y el estado agregado."""
    import json

    from fastapi.responses import JSONResponse

    response = await module.health_ready()
    assert isinstance(response, JSONResponse)
    body = json.loads(response.body)
    return response.status_code, body["status"], body["checks"]


def test_ready_pool_probe_ok_when_pool_has_capacity(monkeypatch):
    """La sonda de pool no abre conexiones: lee checkedout y las edades."""
    from types import SimpleNamespace

    settings = SimpleNamespace(db_pool_size=10, db_max_overflow=10)
    assert main_module._probe_pool(settings) == "ok"


@pytest.mark.parametrize(
    ("checkout_count", "age", "reason"),
    [(20, 1, "capacity"), (1, 61, "old_checkout"), (20, 61, "capacity+old_checkout")],
)
def test_ready_pool_probe_records_trigger_and_safe_bounded_locations(
    monkeypatch, caplog, checkout_count, age, reason,
):
    from types import SimpleNamespace

    from app.core import database, pool_probe

    monkeypatch.setattr(database.engine.pool, "checkedout", lambda: checkout_count)
    monkeypatch.setattr(pool_probe, "outstanding", lambda: [
        (age, "routes/radar.py:310:radar"), (1, ""), (1, "third"), (1, "fourth"),
    ])
    settings = SimpleNamespace(db_pool_size=10, db_max_overflow=10)
    with caplog.at_level("WARNING", logger="uvicorn.error.gerarai.pool"):
        assert main_module._probe_pool(settings) == "error:pool_pressure"

    records = [r for r in caplog.records if r.name == "uvicorn.error.gerarai.pool"]
    assert len(records) == 1
    message = records[0].getMessage()
    assert f"reason={reason} " in message
    assert "routes/radar.py:310:radar" in message
    assert "third" in message
    assert "fourth" not in message


def test_ready_reports_object_storage_not_minio(monkeypatch):
    """MinIO esta retirado (docs/MINIO_RETIREMENT.md): la clave del check es
    object_storage; la funcion _probe_minio se conserva por compatibilidad
    con los tests que la parchean."""
    monkeypatch.setattr(main_module, "_probe_database", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_redis", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_qdrant", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_minio", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_pool", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_queues", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_embeddings", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_llm", lambda _s: "ok")
    # La ronda de readiness incluye scheduler y schema (alembic en head,
    # #10106); sin doblarlas el agregado salia degraded aun con todas las
    # demas en ok (en el gate sin BD, schema no puede dar ok real).
    monkeypatch.setattr(main_module, "_probe_scheduler", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_schema", lambda _s: "ok")

    _, status, checks = asyncio.run(_gather_ready_full(main_module))

    assert status == "ready"
    assert checks["object_storage"] == "ok"
    assert checks["embeddings"] == "ok"
    assert checks["pool"] == "ok"
    assert checks["schema"] == "ok"
    assert "minio" not in checks


def test_ready_degrades_but_stays_200_on_pool_pressure(monkeypatch):
    """A11: con el pool retenido el estado ya no miente (degraded), pero el
    codigo sigue en 200: un 503 marcaria el contenedor unhealthy (el
    healthcheck Docker es este endpoint) y pararia los despliegues."""
    monkeypatch.setattr(main_module, "_probe_database", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_redis", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_qdrant", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_minio", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_pool", lambda _s: "error:pool_pressure")
    monkeypatch.setattr(main_module, "_probe_queues", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_embeddings", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_llm", lambda _s: "ok")
    # Scheduler/schema dobladas: el degraded debe venir solo del pool, no
    # de sondas reales (schema sin BD en el gate).
    monkeypatch.setattr(main_module, "_probe_scheduler", lambda _s: "ok")
    monkeypatch.setattr(main_module, "_probe_schema", lambda _s: "ok")

    code, status, checks = asyncio.run(_gather_ready_full(main_module))

    assert code == 200
    assert status == "degraded"
    assert checks["pool"] == "error:pool_pressure"


def _all_probes_ok(monkeypatch, **overrides):
    for probe in (
        "_probe_database", "_probe_redis", "_probe_qdrant", "_probe_minio",
        "_probe_pool", "_probe_queues", "_probe_embeddings", "_probe_llm",
        "_probe_scheduler", "_probe_schema",
    ):
        value = overrides.get(probe, "ok")
        monkeypatch.setattr(main_module, probe, lambda _s, v=value: v)


def test_ready_database_probe_timeout_degrades_but_stays_200(monkeypatch):
    """Timeout de la sonda de BD (deadline 1 s) bajo saturación CPU del
    host con Postgres sano (18-dic-2026: load 14,75, PG 67/200 sin
    locks) no es motor caído: degraded visible, código 200. Antes
    tiraba 503 y backend-status publicaba `down`."""
    _all_probes_ok(monkeypatch, _probe_database="error:TimeoutError")
    code, status, checks = asyncio.run(_gather_ready_full(main_module))
    assert code == 200
    assert status == "degraded"
    assert checks["database"] == "error:TimeoutError"


def test_ready_database_connection_error_still_503(monkeypatch):
    """Un error real de conexión sí es hard-required: 503."""
    _all_probes_ok(monkeypatch, _probe_database="error:OperationalError")
    code, status, checks = asyncio.run(_gather_ready_full(main_module))
    assert code == 503
    assert status == "degraded"
    assert checks["database"] == "error:OperationalError"


@pytest.mark.parametrize(
    "failing",
    ["_probe_redis", "_probe_qdrant", "_probe_minio", "_probe_queues", "_probe_embeddings"],
)
def test_ready_degrades_but_stays_200_on_optional_dependency_down(monkeypatch, failing):
    """A14: una opcional caída degrada el status agregado (antes decía
    ``ready`` con object_storage en error, medido en producción), pero el
    código sigue en 200: el healthcheck Docker mira el código y una
    opcional no debe marcar el contenedor unhealthy."""
    for probe in (
        "_probe_database",
        "_probe_redis",
        "_probe_qdrant",
        "_probe_minio",
        "_probe_pool",
        "_probe_queues",
        "_probe_embeddings",
        "_probe_llm",
        # Scheduler/schema tambien en ok: el degraded viene solo de la
        # opcional caida parametrizada, no de sondas reales sin BD.
        "_probe_scheduler",
        "_probe_schema",
    ):
        monkeypatch.setattr(
            main_module,
            probe,
            lambda _s, probe=probe: "error:URLError" if probe == failing else "ok",
        )

    code, status, checks = asyncio.run(_gather_ready_full(main_module))

    assert code == 200
    assert status == "degraded"
    assert "error:URLError" in checks.values()


@pytest.mark.parametrize("path", ["/api/health", "/health/live", "/", "/health/ready"])
def test_ops_endpoints_stay_reachable(path):
    from fastapi.testclient import TestClient

    client = TestClient(main_module.app)
    assert client.get(path).status_code in (200, 503)


def test_health_reports_degraded_with_schema_migration_issues(monkeypatch):
    """SELECT 1 responde pero el esquema esta a medio migrar: /api/health
    debe decir degraded y exponer las incidencias (clase, nunca mensaje)."""
    monkeypatch.setattr(health_module, "_probe_database", lambda: "ok")
    issues = [{"statement": "ALTER TABLE positions ADD COLUMN fx", "error": "OperationalError"}]
    monkeypatch.setattr(health_module, "schema_migration_issues", lambda: issues)

    result = asyncio.run(health_module.health())

    assert result["status"] == "degraded"
    assert result["schema"] == [{"error": "OperationalError"}]
    assert "ALTER TABLE" not in str(result)


def test_health_ok_when_schema_clean(monkeypatch):
    monkeypatch.setattr(health_module, "_probe_database", lambda: "ok")
    monkeypatch.setattr(health_module, "schema_migration_issues", lambda: [])

    result = asyncio.run(health_module.health())

    assert result["status"] == "ok"
    assert result["schema"] == []
    # A15: el techo por consulta efectivo (#8034) es observable desde fuera.
    assert isinstance(result["statement_timeout_ms"], int)
    assert result["statement_timeout_ms"] >= 0


def test_public_health_never_serializes_migration_sql_or_labels(monkeypatch):
    import json

    monkeypatch.setattr(health_module, "_probe_database", lambda: "ok")
    monkeypatch.setattr(health_module, "_scheduler_status", lambda *_args: {})
    monkeypatch.setattr(health_module, "_git_version", lambda: "main-test")
    issues = [
        {"statement": "ALTER TABLE private_table ADD sensitive_column TEXT", "error": "OperationalError"},
        {"statement": "/srv/private/migration.py: internal repair label", "error": "ProgrammingError"},
    ]
    monkeypatch.setattr(health_module, "schema_migration_issues", lambda: issues)
    result = asyncio.run(health_module.health())
    assert result["status"] == "degraded"
    assert result["schema"] == [{"error": "OperationalError"}, {"error": "ProgrammingError"}]
    assert "private" not in json.dumps(result)
    # Diagnostics remain available to internal callers, unchanged.
    assert health_module.schema_migration_issues() == issues


def test_queues_status_from_watchdog_result():
    """A15: el check de colas traduce el ultimo tick del watchdog, sin
    revelar que cola ni su profundidad."""
    import json

    now = 1_000_000.0
    ok = json.dumps({"ts": now - 60, "queues": 16, "stuck": []})
    assert main_module._queues_status(ok, now=now) == "ok"
    stuck = json.dumps({"ts": now - 60, "queues": 16, "stuck": [{"queue": "sec", "depth": 716}]})
    assert main_module._queues_status(stuck, now=now) == "error:queue_stuck"
    # Sin resultado o caducado no se afirma salud de las colas.
    assert main_module._queues_status(None, now=now) == "error:queue_watchdog_no_result"
    stale = json.dumps({"ts": now - 901, "queues": 16, "stuck": []})
    assert main_module._queues_status(stale, now=now) == "error:queue_watchdog_stale"
    assert main_module._queues_status("no-json", now=now) == "error:queue_watchdog_bad_result"
    malformed = json.dumps({"ts": now - 60, "queues": 16, "stuck": "sec"})
    assert main_module._queues_status(malformed, now=now) == "error:queue_watchdog_bad_result"
    # Redis devuelve bytes si el cliente no decodifica.
    assert main_module._queues_status(ok.encode(), now=now) == "ok"
    # A22: rafaga de dead-letter degrada; el acumulado sin crecimiento no.
    growth = json.dumps({"ts": now - 60, "queues": 16, "stuck": [],
                         "deadletter_growth": [{"queue": "sec", "growth": 15}]})
    assert main_module._queues_status(growth, now=now) == "error:queue_deadletter_growth"
    bad_growth = json.dumps({"ts": now - 60, "queues": 16, "stuck": [],
                             "deadletter_growth": "sec"})
    assert main_module._queues_status(bad_growth, now=now) == "error:queue_watchdog_bad_result"


def test_queues_status_ts_no_finito_o_futuro_no_afirma_ok():
    """r31: ts NaN/inf o futuro daba age no-caducada y afirmaba ok siempre."""
    import json

    now = 1_000_000.0
    for ts in (float("nan"), float("inf"), now + 3600):
        raw = json.dumps({"ts": ts, "queues": 16, "stuck": []})
        assert main_module._queues_status(raw, now=now) == \
            "error:queue_watchdog_bad_result"


def test_ready_concurrente_coalesce_en_una_ronda(monkeypatch):
    """r31: N llamadas concurrentes = una ronda de sondas, no N encoladas
    en executors pequenos perdiendo su deadline sin haber corrido."""
    import threading
    import time

    calls = []
    lock = threading.Lock()

    def _counting(name):
        def probe(_settings):
            with lock:
                calls.append(name)
            time.sleep(0.05)
            return "ok"
        return probe

    for probe in ("_probe_database", "_probe_redis", "_probe_qdrant",
                  "_probe_minio", "_probe_pool", "_probe_queues",
                  "_probe_embeddings", "_probe_llm",
                  "_probe_scheduler", "_probe_schema"):
        monkeypatch.setattr(main_module, probe, _counting(probe))

    async def _burst():
        return await asyncio.gather(
            *(main_module.health_ready() for _ in range(8)))

    responses = asyncio.run(_burst())
    assert all(r.status_code == 200 for r in responses)
    assert sorted(calls) == sorted(
        ["_probe_database", "_probe_redis", "_probe_qdrant", "_probe_minio",
         "_probe_pool", "_probe_queues", "_probe_embeddings", "_probe_llm",
         "_probe_scheduler", "_probe_schema"])
    # Cache corta tras completar (15-dic-2026): la llamada secuencial
    # inmediata sirve la misma ronda sin re-sondear; expirado el TTL,
    # la siguiente sondea fresco.
    asyncio.run(main_module.health_ready())
    assert len(calls) == 10
    expires_at, status_code, content = main_module._READY_CACHE
    main_module._READY_CACHE = (0.0, status_code, content)
    asyncio.run(main_module.health_ready())
    assert len(calls) == 20


def test_ready_cachea_tambien_el_fallo_y_expira(monkeypatch):
    """Con la BD caida, martillear readiness no martillea al motor: el
    503 se sirve de cache hasta el TTL y luego se vuelve a sondear."""
    calls = []

    def _db_caida(_settings):
        calls.append("database")
        return "error:OperationalError"

    for probe in ("_probe_redis", "_probe_qdrant", "_probe_minio",
                  "_probe_pool", "_probe_queues", "_probe_embeddings",
                  "_probe_scheduler", "_probe_llm", "_probe_schema"):
        monkeypatch.setattr(main_module, probe, lambda _settings: "ok")
    monkeypatch.setattr(main_module, "_probe_database", _db_caida)

    first = asyncio.run(main_module.health_ready())
    second = asyncio.run(main_module.health_ready())
    assert first.status_code == second.status_code == 503
    assert calls == ["database"]

    _expires_at, status_code, content = main_module._READY_CACHE
    main_module._READY_CACHE = (0.0, status_code, content)
    third = asyncio.run(main_module.health_ready())
    assert third.status_code == 503
    assert calls == ["database", "database"]


def _fake_model_cache(root, model, payload="model.onnx"):
    """Cache fastembed/HF minima: models--<org>--<nombre>/snapshots/x/<payload>."""
    snapshot = root / ("models--" + model.replace("/", "--")) / "snapshots" / "abc"
    snapshot.mkdir(parents=True)
    if payload:
        (snapshot / payload).write_bytes(b"weights")
    return root


def test_embedding_models_status_missing_present_and_incomplete(tmp_path, monkeypatch):
    """r33: sin pesos en cache el check degrada; el directorio solo no basta."""
    from app.services import hybrid_retrieval as hr

    hr.clear_model_cache()
    configured = tmp_path / "runtime-cache"
    baked = tmp_path / "baked-cache"
    configured.mkdir()
    baked.mkdir()
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(configured))
    monkeypatch.setattr(hr, "BAKED_FASTEMBED_CACHE_DIR", str(baked))

    required = [("dense", "sentence-transformers/all-MiniLM-L6-v2")]
    # Ni cache configurada ni horneada: con HF offline no puede aparecer.
    assert hr.embedding_models_status(required) == "error:embedding_model_missing"
    # Descarga interrumpida: directorio y snapshot sin ONNX no cuentan.
    _fake_model_cache(configured, "sentence-transformers/all-MiniLM-L6-v2", payload=None)
    assert hr.embedding_models_status(required) == "error:embedding_model_missing"
    # Pesos en la cache horneada (nombre canonico distinto, caso A22): ok.
    _fake_model_cache(baked, "Qdrant/all-MiniLM-L6-v2-onnx")
    assert hr.embedding_models_status(required) == "ok"
    # El sparse BM25 no lleva ONNX: tokenizer/vocab bastan.
    _fake_model_cache(configured, "Qdrant/bm25", payload="tokenizer.json")
    assert hr.embedding_models_status([("sparse", "Qdrant/bm25")]) == "ok"
    # Sin carriles encendidos no se exige nada.
    assert hr.embedding_models_status([]) == "ok"


def test_embedding_models_status_reranker_canonical_onnx_dir(tmp_path, monkeypatch):
    """r33 deploy: fastembed descarga BAAI/bge-reranker-v2-m3-int8 como
    onnx-community/bge-reranker-v2-m3-ONNX; la sonda buscaba "-int8" y daba
    degraded falso con los pesos (545 MB) presentes y cargando offline."""
    from app.services import hybrid_retrieval as hr

    hr.clear_model_cache()
    configured = tmp_path / "runtime-cache"
    configured.mkdir()
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(configured))
    monkeypatch.setattr(hr, "BAKED_FASTEMBED_CACHE_DIR", str(tmp_path / "baked"))
    required = [("rerank", "BAAI/bge-reranker-v2-m3-int8")]

    # Solo el directorio canonico, sin pesos: no basta.
    _fake_model_cache(
        configured, "onnx-community/bge-reranker-v2-m3-ONNX", payload=None
    )
    assert hr.embedding_models_status(required) == "error:embedding_model_missing"
    # Un .onnx vacio (descarga interrumpida) tampoco cuenta.
    snapshot = (
        configured
        / "models--onnx-community--bge-reranker-v2-m3-ONNX"
        / "snapshots"
        / "abc"
    )
    (snapshot / "model_int8.onnx").write_bytes(b"")
    assert hr.embedding_models_status(required) == "error:embedding_model_missing"
    # Pesos reales bajo el nombre canonico: ok, sin alias.
    (snapshot / "model_int8.onnx").write_bytes(b"weights")
    assert hr.embedding_models_status(required) == "ok"


def test_embedding_models_status_reranker_alias_and_wrong_variant(
    tmp_path, monkeypatch
):
    """El alias de cache creado en produccion sigue valiendo, y el modelo
    sin cuantizar no se acepta como sustituto del int8."""
    from app.services import hybrid_retrieval as hr

    hr.clear_model_cache()
    configured = tmp_path / "runtime-cache"
    configured.mkdir()
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(configured))
    monkeypatch.setattr(hr, "BAKED_FASTEMBED_CACHE_DIR", str(tmp_path / "baked"))
    required = [("rerank", "BAAI/bge-reranker-v2-m3-int8")]

    # Precision completa presente, int8 ausente: missing, no ready falso.
    _fake_model_cache(configured, "BAAI/bge-reranker-v2-m3")
    assert hr.embedding_models_status(required) == "error:embedding_model_missing"

    # Alias models--BAAI--...-int8 -> pesos fuera de la cache: ok.
    target = tmp_path / "elsewhere" / "snapshots" / "abc"
    target.mkdir(parents=True)
    (target / "model_int8.onnx").write_bytes(b"weights")
    (configured / "models--BAAI--bge-reranker-v2-m3-int8").symlink_to(
        tmp_path / "elsewhere", target_is_directory=True
    )
    assert hr.embedding_models_status(required) == "ok"


def test_embedding_models_status_cached_load_failure_degrades(tmp_path, monkeypatch):
    """r33: el warmup fallo y el fallo quedo cacheado: degraded aunque el
    disco se arregle despues; cargado en proceso es ok sin tocar disco."""
    from app.services import hybrid_retrieval as hr

    hr.clear_model_cache()
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(tmp_path))
    monkeypatch.setattr(hr, "BAKED_FASTEMBED_CACHE_DIR", str(tmp_path / "baked"))
    _fake_model_cache(tmp_path, "intfloat/multilingual-e5-large")
    required = [("dense", "intfloat/multilingual-e5-large")]
    try:
        assert hr.embedding_models_status(required) == "ok"
        hr._MODEL_FAILURES[("dense", object, "intfloat/multilingual-e5-large")] = (
            RuntimeError("offline")
        )
        assert (
            hr.embedding_models_status(required)
            == "error:embedding_model_load_failed"
        )
        hr.clear_model_cache()
        hr._MODEL_CACHE[("dense", object, "intfloat/multilingual-e5-large")] = object()
        monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(tmp_path / "vacia"))
        assert hr.embedding_models_status(required) == "ok"
    finally:
        hr.clear_model_cache()


def test_probe_embeddings_only_requires_enabled_lanes(monkeypatch):
    """r33: la sonda exige los modelos de los carriles encendidos, ni mas
    (falso degraded con RAG apagado) ni menos (ready falso con e5 ausente)."""
    seen = []
    import app.services.hybrid_retrieval as hr

    monkeypatch.setattr(
        hr, "embedding_models_status", lambda required: seen.append(list(required)) or "ok"
    )
    base = dict(
        rag_embedding_backend="fastembed",
        rag_dense_model="sentence-transformers/all-MiniLM-L6-v2",
        rag_hybrid_enabled=False,
        rag_sparse_model="Qdrant/bm25",
        rag_reranker_model="",
        knowledge_rag_enabled=False,
        news_rag_enabled=False,
        knowledge_rag_dense_model="intfloat/multilingual-e5-large",
        knowledge_rag_reranker_model="",
    )
    assert main_module._probe_embeddings(SimpleNamespace(**base)) == "ok"
    assert seen[-1] == [("dense", "sentence-transformers/all-MiniLM-L6-v2")]

    knowledge = dict(
        base,
        rag_hybrid_enabled=True,
        knowledge_rag_enabled=True,
        knowledge_rag_reranker_model="BAAI/bge-reranker-v2-m3-int8",
    )
    assert main_module._probe_embeddings(SimpleNamespace(**knowledge)) == "ok"
    assert seen[-1] == [
        ("dense", "sentence-transformers/all-MiniLM-L6-v2"),
        ("sparse", "Qdrant/bm25"),
        ("dense", "intfloat/multilingual-e5-large"),
        ("sparse", "Qdrant/bm25"),
        ("rerank", "BAAI/bge-reranker-v2-m3-int8"),
    ]

    # Backend legacy sentence-transformers y conocimiento apagado: nada que exigir.
    legacy = dict(base, rag_embedding_backend="sentence-transformers")
    assert main_module._probe_embeddings(SimpleNamespace(**legacy)) == "ok"
    assert seen[-1] == []


def test_database_probe_uses_dedicated_health_engine(monkeypatch):
    """La sonda de BD no compite por el pool de peticiones.

    Regresion 2026-12-15: con el pool saturado, el checkout de la sonda
    esperaba el pool_timeout (5 s), vencia el deadline de 1 s y readiness
    devolvia 503 con Postgres sano. La sonda debe ir al engine dedicado
    de salud (health_engine), cuya presion se reporta aparte en _probe_pool.
    """
    from contextlib import contextmanager

    from app.core import database as database_module

    statements = []

    class _Conn:
        dialect = SimpleNamespace(name="sqlite")

        def execute(self, statement):
            statements.append(str(statement))

    class _Engine:
        @contextmanager
        def connect(self):
            yield _Conn()

    monkeypatch.setattr(database_module, "health_engine", lambda: _Engine())
    assert main_module._probe_database(SimpleNamespace()) == "ok"
    assert statements == ["SELECT 1"]


def test_health_engine_pool_cubre_las_tres_sondas_concurrentes(monkeypatch):
    """El pool de salud no puede ser mas pequeno que sus consumidores.

    Regresion: /health/ready sondea database y schema en paralelo y
    /api/backend-status cruza /api/health (tercera sonda sobre el mismo
    health_engine) con /health/ready. Con pool 1+1 el tercer checkout
    esperaba el pool_timeout (0,5 s) y bajo carga salia
    error:TimeoutError: readiness degradaba la BD con Postgres sano.
    La capacidad debe cubrir a los tres consumidores mas los hilos que
    vencieron su deadline y aun retienen conexion.
    """
    from app.core import database as database_module

    captured = {}

    def _fake_create_engine(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(database_module, "_HEALTH_ENGINE", None)
    monkeypatch.setattr(
        database_module,
        "settings",
        SimpleNamespace(
            database_url="postgresql+psycopg://u:p@db:5432/x",
            db_pool_recycle=900,
        ),
    )
    monkeypatch.setattr(database_module, "create_engine", _fake_create_engine)
    database_module.health_engine()
    assert captured["pool_size"] >= 3
    assert captured["pool_size"] + captured["max_overflow"] >= 5
    assert captured["pool_timeout"] == 0.5


def test_scheduler_readiness_keeps_the_five_minute_future_boundary():
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 15, 19, 41, tzinfo=UTC)
    beats = dict.fromkeys(main_module._SCHEDULER_HEARTBEAT_MAX_AGE_SECONDS, now)
    beats["news_refresh"] = now + timedelta(minutes=5)
    assert main_module._scheduler_heartbeat_status(beats, now=now) == "ok"
    beats["news_refresh"] += timedelta(microseconds=1)
    assert main_module._scheduler_heartbeat_status(beats, now=now) == "error:heartbeat_stale_news_refresh"


def test_probe_schema_exige_alembic_en_head(monkeypatch):
    """Readiness no verificaba la revision: BD restaurada vieja = verde falso."""
    from app.core import database as database_module

    class _Conn:
        dialect = SimpleNamespace(name="sqlite")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, _statement):
            return SimpleNamespace(fetchall=lambda: [("0197_finance_horizons",)])

    class _Engine:
        def connect(self):
            return _Conn()

    monkeypatch.setattr(database_module, "health_engine", lambda: _Engine())
    monkeypatch.setattr(database_module, "schema_migration_issues", lambda: [])
    monkeypatch.setattr(
        main_module, "_alembic_heads", lambda: frozenset({"0197_finance_horizons"})
    )
    assert main_module._probe_schema(None) == "ok"

    monkeypatch.setattr(
        main_module, "_alembic_heads", lambda: frozenset({"0198_siguiente"})
    )
    assert main_module._probe_schema(None) == "error:alembic_not_head"

    monkeypatch.setattr(
        database_module,
        "schema_migration_issues",
        lambda: [{"error": "OperationalError"}],
    )
    assert main_module._probe_schema(None) == "error:migration_issues"
