"""Public health endpoint for the GerarAI data engine.

GET /api/health — sin firma (público): reporta estado de la BD, del
scheduler de workers y la versión del código. Pensado para orquestación
(load balancers, cron de monitoreo, deploy checks) que no tiene identidad
Research OS.

Como es público y lo consulta la orquestación, cada pieza cara va cacheada y
la sonda de BD corre en un hilo. Antes el handler era ``async def`` y hacía las
tres cosas en el event loop: un ``subprocess.run(git)`` por request (fork con
timeout de 2 s), un ``build_scheduler()`` completo (APScheduler con 18 jobs) y
un ``db.execute`` síncrono. Un barrido de sondas o un bucle contra este
endpoint serializaba el proceso entero.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import schema_migration_issues
from app.services.connectors.alpha_vantage import get_alpha_vantage_client
from app.services.data_source_health import get_data_source_registry

router = APIRouter(tags=["health"])

_REPO_ROOT = Path(__file__).resolve().parents[4]  # raíz del repo


@lru_cache(maxsize=1)
def _git_version() -> str:
    """Versión corta 'main-<sha>' del commit desplegado; 'main-unknown' si git no responde.

    Cacheado por proceso: el commit no cambia mientras el contenedor vive, y
    en la imagen de producción no hay git (el valor sale siempre de
    APP_VERSION, o 'main-unknown'), así que el fork se paga una sola vez.
    """
    pinned = (os.environ.get("APP_VERSION") or "").strip()
    if pinned:
        return pinned
    try:
        sha = (
            subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=_REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=2,
            )
            .stdout.strip()
        )
        return f"main-{sha}" if sha else "main-unknown"
    except Exception:  # noqa: BLE001 — el health nunca debe romperse por git
        return "main-unknown"


@lru_cache(maxsize=1)
def _scheduler_job_count() -> int:
    """Cuántos trabajos registraría el scheduler. Cacheado: solo depende del código.

    La construcción del APScheduler no se puede observar desde fuera, asi que
    se construye una vez y se cuenta. Antes se reconstruia en cada request.
    """
    from app.workers.scheduler import build_scheduler

    probe = build_scheduler(background=True)
    # Sin start() el probe no lanza hilos; no llamar shutdown() porque
    # APScheduler lanza SchedulerNotRunningError con un scheduler parado.
    return len(probe.get_jobs())


# Frescura por componente para /estado (14-dic-2026): la pagina decia
# «Operativo: todo responde» con la ingesta de noticias parada desde el
# 12-dic y las notificaciones desde el 11-dic, porque ningun componente
# miraba la ultima ejecucion real. Los latidos por job ya existen en Redis
# (scheduler_heartbeat, EVENT_JOB_EXECUTED): aqui se resumen por componente
# con un techo de edad acorde a su cadencia. Sin latido legible el estado es
# ``unknown`` (no consta), con latido viejo ``stale``: ninguno de los dos es
# «operativo», y la sonda web degrada el agregado en ambos casos.
_FRESHNESS_JOBS: dict[str, tuple[tuple[str, ...], float]] = {
    # Watchdogs cada 5 min: si el mas reciente pasa de 15 min, el
    # planificador externo no esta ejecutando (o Redis no deja verlo).
    "scheduler": (("queue_watchdog", "source_health_watchdog", "db_connection_watchdog"), 900.0),
    # rss 15 min, news/ticker 30 min, macro 1 h: techo 2 h sobre el mas nuevo.
    "news": (("rss_refresh", "news_refresh", "ticker_news_refresh", "macro_news_refresh"), 7_200.0),
    # Evaluacion 5 min, reconciliacion/recordatorios 10, in-app 15, outbox 20.
    "notifications": (
        (
            "alert_rule_evaluation",
            "alert_delivery_reconcile",
            "macro_event_reminders",
            "tracked_news_in_app",
            "insider_alert_outbox",
        ),
        3_600.0,
    ),
}


def _freshness_entry(last_runs, max_age_seconds: float, *, now: datetime) -> dict:
    """Resume los latidos de un componente: ok | stale | unknown + ultima vez."""
    seen = [run for run in last_runs if run is not None]
    if not seen:
        return {"state": "unknown", "last_run_at": None}
    # Un latido corrupto en el futuro no puede tapar evidencia válida de
    # otro job. Si todos son futuros, conservamos el diagnóstico stale.
    ages = [(run, (now - run).total_seconds()) for run in seen]
    usable = [(run, age) for run, age in ages if age >= -60]
    latest, age = min(usable or ages, key=lambda entry: entry[1])
    state = "ok" if -60 <= age <= max_age_seconds else "stale"
    return {"state": state, "last_run_at": latest.astimezone(UTC).isoformat()}


def _freshness_status(*, now: datetime | None = None) -> dict:
    """Frescura de scheduler/noticias/notificaciones desde los latidos Redis."""
    from app.services.scheduler_heartbeat import last_runs

    moment = now or datetime.now(UTC)
    job_ids = [job for jobs, _ in _FRESHNESS_JOBS.values() for job in jobs]
    try:
        heartbeats = last_runs(job_ids)
    except Exception:  # noqa: BLE001 - sin Redis no consta: unknown, no ok
        heartbeats = {}
    return {
        component: _freshness_entry(
            [heartbeats.get(job) for job in jobs], max_age, now=moment
        )
        for component, (jobs, max_age) in _FRESHNESS_JOBS.items()
    }


# El agregado ``providers`` promete precios y fundamentales (ver
# AGGREGATE_SOURCES en data_source_health), asi que solo degrada el
# freno 429 de un carril de fundamentales: sec (-> sec_edgar). Los
# frenos de carriles de noticias no lo tumban: gdelt, google-news y
# yahoo. Ojo con yahoo: ese freno NO es el carril de precios (chart
# API); solo lo alimentan los actores de noticias por ticker contra
# Yahoo Finance RSS (refresh_ticker_news y su universo/persistencia),
# igual que google-news. Una racha 429 del RSS pausaba noticias 30 min
# y marcaba TODO ``providers`` degradado con los precios sanos: el
# mismo falso degradado de gdelt (15-dic-2026) y google-news
# (16-dic-2026, freno abierto desde las 06:01 CET con el registro
# agregado healthy y noticias frescas). La caida real de precios de
# Yahoo no queda enmascarada: el conector chart registra
# ``yahoo_finance`` en el registro (AGGREGATE_SOURCES, compartido por
# Redis entre procesos) y su circuito abierto degrada el agregado por
# ``overall_status``. El componente ``news`` ya degrada si la ingesta
# real se queda stale y cada freno sigue visible en el detalle
# autenticado. Lista blanca, como AGGREGATE_SOURCES: un freno futuro
# de un carril suplementario no reintroduce el falso degradado; uno
# primario nuevo se anade aqui junto a su fuente en AGGREGATE_SOURCES.
_DEGRADING_BRAKE_PROVIDERS = frozenset({"sec"})


def _degrading_brakes() -> list:
    """Frenos abiertos de carriles de precios/fundamentales."""
    return [
        brake
        for brake in _open_provider_brakes()
        if brake.get("provider") in _DEGRADING_BRAKE_PROVIDERS
    ]


# Freno 429 -> fuente del registro que lo nombra en publico.
_BRAKE_SOURCE_KEYS = {"sec": "sec_edgar"}


def _providers_status() -> dict:
    """Proveedores de datos: estado y, si degrada, cuales y por que.

    Freno 429 abierto en un carril primario (Redis, cross-proceso) o
    registro degradado = ``degraded`` («con limites» no es operativo).
    Registro sano = ``ok``. Sin senal (el registro es memoria de este
    proceso y la ingesta corre en el scheduler) = ``unknown``: no se afirma
    lo que no se ha comprobado.

    ``affected`` nombra el proveedor y el motivo en llano
    (rate_limited | circuit_open | probing) para que la banda global y
    /estado digan algo accionable en vez de «con limitaciones» a secas.
    Sin TTL ni cuota: cuando se reabre el freno sigue siendo recon y
    vive solo en el detalle autenticado.
    """
    registry = get_data_source_registry()
    overall = registry.overall_status()
    brakes = _degrading_brakes()
    if overall == "degraded" or brakes:
        affected = {item["key"]: item for item in registry.aggregate_affected()}
        for brake in brakes:
            key = _BRAKE_SOURCE_KEYS.get(str(brake.get("provider")))
            if key and key in registry.sources:
                affected[key] = {
                    "key": key,
                    "name": registry.sources[key].name,
                    "reason": "rate_limited",
                }
        return {
            "state": "degraded",
            "affected": [affected[key] for key in sorted(affected)],
        }
    if overall == "healthy":
        return {"state": "ok", "affected": []}
    return {"state": "unknown", "affected": []}

def _scheduler_status(freshness: dict | None = None) -> dict:
    """Estado del scheduler de workers.

    La app arranca el scheduler dentro del lifespan (APScheduler en
    background) únicamente si WORKERS_ENABLED=true; no hay una instancia
    global observable desde este proceso, así que `running` refleja la
    config: si los workers están habilitados, el lifespan lo está
    ejecutando. `jobs` cuenta los trabajos registrados por build_scheduler.
    """
    settings = get_settings()
    if not settings.workers_enabled:
        # En produccion el scheduler corre en su propio servicio (cavaai-scheduler)
        # y esta API arranca con WORKERS_ENABLED=false: "enabled: false / running:
        # false" se leia como "no hay scheduler". Esta instancia no lo ejecuta y
        # no puede observarlo desde aqui: se declara tal cual (running: None =
        # desconocido, no "parado").
        # Observable por sus latidos: los watchdogs laten cada 5 min en
        # Redis. Latido fresco = ejecutando; latido viejo = parado de
        # verdad; sin latido = no consta (running None) y /estado degrada
        # el agregado en vez de decir «todo responde» sin comprobarlo.
        entry = (freshness or {}).get("scheduler") or {}
        state = entry.get("state")
        return {
            "enabled": False,
            "running": True if state == "ok" else False if state == "stale" else None,
            "jobs": 0,
            "last_run_at": entry.get("last_run_at"),
            "external": True,
            "note": (
                "El scheduler corre en un servicio aparte; su estado sale "
                "del latido de sus watchdogs en Redis."
            ),
        }
    try:
        return {
            "enabled": True,
            "running": True,
            "jobs": _scheduler_job_count(),
            "last_run_at": None,
        }
    except Exception as exc:  # noqa: BLE001 — reportar y seguir
        return {
            "enabled": True,
            "running": False,
            "jobs": 0,
            "last_run_at": None,
            # Solo el tipo de excepcion: este endpoint es publico y el texto
            # de un error de import/config puede traer rutas del host.
            "error": type(exc).__name__,
        }


def _probe_database() -> str:
    """SELECT 1 fuera del event loop; devuelve 'ok' o 'error:<Clase>'.

    Engine dedicado de salud: sacar la conexion del pool de peticiones
    hacia que un pool saturado convirtiera esta sonda en un timeout de
    checkout (5 s) con la BD sana; ver health_engine() en database.py.
    """
    try:
        from app.core.database import health_engine

        with health_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return "ok"
    except Exception as exc:  # noqa: BLE001 — surface dependency status
        return f"error:{type(exc).__name__}"


# Sonda de BD con frescura acotada y single-flight (BPS-12): /api/health
# está exento de rate limit y la orquestación lo consulta en ráfagas, así que
# cada petición pagaba un checkout + SELECT 1 contra la BD. Con una frescura
# de 2 s el estado sigue siendo real para orquestación y un barrido ya no
# golpea la BD por petición; si otra petición ya está sondeando se sirve el
# último valor conocido (a lo sumo TTL + duración de una sonda de viejo) en
# vez de encolar otro checkout. Solo la primera sonda del proceso se espera.
_DB_PROBE_TTL_S = float(os.environ.get("HEALTH_DB_PROBE_TTL_S", "2"))
_db_probe_lock = threading.Lock()
_db_probe_cache: tuple[float, str] | None = None


def _reset_db_probe_cache_for_tests() -> None:
    global _db_probe_cache
    _db_probe_cache = None


def _database_status() -> str:
    """Estado real de la BD con caché corta: una sonda por ventana de TTL."""
    global _db_probe_cache
    cached = _db_probe_cache
    if cached and time.monotonic() - cached[0] < _DB_PROBE_TTL_S:
        return cached[1]
    if _db_probe_lock.acquire(blocking=False):
        try:
            cached = _db_probe_cache
            if cached and time.monotonic() - cached[0] < _DB_PROBE_TTL_S:
                return cached[1]
            result = _probe_database()
            _db_probe_cache = (time.monotonic(), result)
            return result
        finally:
            _db_probe_lock.release()
    if cached is not None:
        return cached[1]
    with _db_probe_lock:  # primera sonda del proceso: esta sí se espera
        cached = _db_probe_cache
        if cached and time.monotonic() - cached[0] < _DB_PROBE_TTL_S:
            return cached[1]
        result = _probe_database()
        _db_probe_cache = (time.monotonic(), result)
        return result


@router.get("/health")
async def health() -> dict:
    """Readiness: BD (SELECT 1 cacheado unos segundos), scheduler y versión."""
    database = await asyncio.to_thread(_database_status)
    # El conteo de jobs y la versión ya vienen cacheados por proceso; aun
    # asi se resuelven en hilo para no hacer trabajo síncrono en el loop.
    # Frescura/proveedores leen Redis: tambien en hilo.
    freshness, providers, version = await asyncio.gather(
        asyncio.to_thread(_freshness_status),
        asyncio.to_thread(_providers_status),
        asyncio.to_thread(_git_version),
    )
    scheduler = await asyncio.to_thread(_scheduler_status, freshness)
    # Esquema a medio migrar = degradado aunque SELECT 1 responda: la sonda
    # de BD no ve las columnas que faltan. Solo la CLASE del error se expone
    # (nunca texto de excepción, puede llevar SQL y rutas).
    schema_issues = schema_migration_issues()
    return {
        # Scheduler parado conociendolo (latido viejo o build que falla)
        # degrada tambien aqui, no solo en la sonda web.
        "status": (
            "degraded"
            if database != "ok" or schema_issues or scheduler.get("running") is False
            else "ok"
        ),
        "database": database,
        "freshness": freshness,
        "providers": providers,
        # Techo por consulta activo en ESTE proceso (A15): el de #8034 vive
        # solo en el compose (DB_STATEMENT_TIMEOUT_MS, defecto 60000 en el
        # backend HTTP) y un override en el .env de produccion lo dejaria a
        # 0 sin que nada lo delatara desde fuera. Publicar el valor efectivo
        # permite verificar tras cada deploy que el techo A11 sigue puesto.
        # Es un entero de configuracion, no un dato.
        "statement_timeout_ms": int(getattr(get_settings(), "db_statement_timeout_ms", 0) or 0),
        "scheduler": scheduler,
        "version": version,
        "schema": [{"error": issue.get("error", "MigrationError")} for issue in schema_issues],
    }


DETAIL_TOKEN_HEADER = "x-data-sources-token"


async def _full_detail_access(request: Request) -> bool:
    """Quien puede ver el detalle de /api/data-sources.

    El estado agregado (healthy/degraded/unknown) es publico: lo consumen
    chequeos de orquestacion. El detalle (vendors, latencias, cuota del
    proveedor, frenos 429 con TTL) es recon util para un atacante (que
    fuente agotar y cuando), asi que exige una de dos credenciales:

    - token de ops (X-Data-Sources-Token, mismo patron que
      memory-diagnostics): presentado y valido -> detalle; presentado y
      NO valido -> 403 (un ops mal configurado se entera, no degrada en
      silencio);
    - identidad firmada Research OS valida: detalle; firma invalida ->
      401 (mismo contrato que el resto de rutas firmadas; no degrada a
      anonimo porque una firma presentada pero mala no es un anonimo).

    Sin ninguna credencial: anonimo -> estado binario.
    """
    from app.core.auth import get_research_principal
    from app.core.memdiag import token_ok

    given = request.headers.get(DETAIL_TOKEN_HEADER)
    if given is not None:
        if token_ok(get_settings().data_sources_token, given):
            return True
        raise HTTPException(status_code=403, detail="Forbidden")
    identity_headers = (
        "x-cavaai-user",
        "x-cavaai-tenant",
        "x-cavaai-timestamp",
        "x-cavaai-signature",
    )
    if all(request.headers.get(h) for h in identity_headers):
        await get_research_principal(
            request,
            x_cavaai_user=request.headers.get("x-cavaai-user"),
            x_cavaai_tenant=request.headers.get("x-cavaai-tenant"),
            x_cavaai_timestamp=request.headers.get("x-cavaai-timestamp"),
            x_cavaai_signature=request.headers.get("x-cavaai-signature"),
            x_cavaai_nonce=request.headers.get("x-cavaai-nonce"),
            x_cavaai_method=request.headers.get("x-cavaai-method"),
            x_cavaai_path=request.headers.get("x-cavaai-path"),
            x_cavaai_body_hash=request.headers.get("x-cavaai-body-hash"),
            x_cavaai_email=request.headers.get("x-cavaai-email"),
            x_cavaai_email_signature=request.headers.get("x-cavaai-email-signature"),
            x_cavaai_username=request.headers.get("x-cavaai-username"),
            x_cavaai_username_signature=request.headers.get("x-cavaai-username-signature"),
        )
        return True
    return False


def _open_provider_brakes() -> list:
    """Frenos por proveedor (429) abiertos. Solo lectura en Redis (cero
    llamadas HTTP); incluye los breakers legacy de gdelt y sec. Fail-open:
    lista vacía si Redis no responde, el freno nunca tumba el health."""
    try:
        from app.core.cache import _redis_client
        from app.services.provider_brake import open_brakes

        return open_brakes(_redis_client())
    except Exception:  # noqa: BLE001 - el estado del freno nunca tumba el health
        return []


def _data_sources_detail() -> dict:
    """Detalle operativo completo: vendors, latencias, cuota y frenos."""
    registry = get_data_source_registry()
    summary = registry.summary()
    # Alpha Vantage: presupuesto diario del free tier (25 req/día). El health
    # check es SOLO lectura local del contador: una sonda aquí nunca gasta
    # cuota del proveedor (cero llamadas HTTP).
    quota = get_alpha_vantage_client().quota_status()
    for source in summary["sources"]:
        if source["name"] == "Alpha Vantage":
            source["quota"] = quota
    summary["provider_brakes"] = _open_provider_brakes()
    # Cobertura internacional declarada (fuente oficial, acceso, estado
    # real de integración y licencia): lo no integrado se declara, no
    # se finge. Solo en el detalle autenticado, como el resto.
    from app.services.international_coverage import (
        INTERNATIONAL_COVERAGE,
        coverage_summary,
    )

    summary["international_coverage"] = {
        "summary": coverage_summary(),
        "markets": [dict(row) for row in INTERNATIONAL_COVERAGE],
    }
    return summary


_DATA_SOURCE_SNAPSHOT_TTL_S = 5.0
_data_source_snapshots: dict[bool, tuple[float, dict]] = {}
_data_source_flights: dict[tuple[asyncio.AbstractEventLoop, bool], asyncio.Task[dict]] = {}


async def _data_source_snapshot(*, detail: bool, collect: Callable[[], dict]) -> dict:
    hit = _data_source_snapshots.get(detail)
    if hit is not None and time.monotonic() - hit[0] < _DATA_SOURCE_SNAPSHOT_TTL_S:
        return hit[1]
    key = (asyncio.get_running_loop(), detail)
    task = _data_source_flights.get(key)
    if task is None:
        async def refresh() -> dict:
            try:
                result = await asyncio.to_thread(collect)
                _data_source_snapshots[detail] = (time.monotonic(), result)
                return result
            finally:
                _data_source_flights.pop(key, None)

        task = asyncio.create_task(refresh())
        _data_source_flights[key] = task
        # Retrieve errors even if every waiting client disconnected.
        task.add_done_callback(lambda completed: None if completed.cancelled() else completed.exception())
    return await asyncio.shield(task)


@router.get("/health/data-sources")
@router.get("/data-sources")
async def data_sources_health(request: Request) -> dict:
    """Estado, latencia y circuit breakers de las fuentes de datos externas.

    Anonimos: solo el estado agregado (healthy/degraded/unknown), para los
    chequeos de orquestacion. El detalle exige identidad firmada o el token
    de ops: vendors, cuota y frenos le dirian a un atacante que proveedor
    agotar y cuando.
    """
    # Todo el trabajo síncrono (registro, cuota, Redis) fuera del event
    # loop (P12): el handler es async y antes _data_sources_detail() y la
    # lectura de frenos corrían en el loop, serializando el proceso ante
    # un barrido de sondas igual que el /health que ya se corrigió.
    if not await _full_detail_access(request):
        # Sin summary(): el carril anonimo no serializa vendors ni estados.
        # El registry es memoria de ESTE proceso y la ingesta corre en el
        # scheduler (otro servicio): sin peticiones que registren fuentes
        # aquí, el agregado era siempre "unknown" en producción (A14,
        # 12-dic-2026, pese a #8013). Los frenos 429 viven en Redis y sí
        # son cross-proceso: un freno abierto degrada el agregado anónimo
        # sin revelar qué proveedor ni su TTL.
        def _anonymous_status() -> dict:
            overall = get_data_source_registry().overall_status()
            if overall != "degraded" and _degrading_brakes():
                overall = "degraded"
            return {"overall_status": overall}

        return await _data_source_snapshot(detail=False, collect=_anonymous_status)
    return await _data_source_snapshot(detail=True, collect=_data_sources_detail)
