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
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import SessionLocal, schema_migration_issues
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


def _scheduler_status() -> dict:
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
        return {
            "enabled": False,
            "running": None,
            "jobs": 0,
            "last_run_at": None,
            "external": True,
            "note": (
                "El scheduler corre en un servicio aparte; esta API no lo "
                "observa, no se puede afirmar que este parado ni activo."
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
    """SELECT 1 fuera del event loop; devuelve 'ok' o 'error:<Clase>'."""
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return "ok"
    except Exception as exc:  # noqa: BLE001 — surface dependency status
        return f"error:{type(exc).__name__}"


@router.get("/health")
async def health() -> dict:
    """Readiness: BD (SELECT 1), scheduler y versión."""
    database = await asyncio.to_thread(_probe_database)
    # El conteo de jobs y la versión ya vienen cacheados por proceso; aun
    # asi se resuelven en hilo para no hacer trabajo síncrono en el loop.
    scheduler, version = await asyncio.gather(
        asyncio.to_thread(_scheduler_status),
        asyncio.to_thread(_git_version),
    )
    # Esquema a medio migrar = degradado aunque SELECT 1 responda: la sonda
    # de BD no ve las columnas que faltan. Solo la CLASE del error se expone
    # (nunca texto de excepción, puede llevar SQL y rutas).
    schema_issues = schema_migration_issues()
    return {
        "status": "degraded" if database != "ok" or schema_issues else "ok",
        "database": database,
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
        def _anonymous_status() -> str:
            overall = get_data_source_registry().overall_status()
            if overall != "degraded" and _open_provider_brakes():
                overall = "degraded"
            return overall

        return {"overall_status": await asyncio.to_thread(_anonymous_status)}
    return await asyncio.to_thread(_data_sources_detail)
