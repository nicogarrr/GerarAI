"""FastAPI bootstrap for the GerarAI data engine."""

import asyncio
import logging
import math
import threading
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import DataError as SQLAlchemyDataError
from sqlalchemy.exc import TimeoutError as SQLAlchemyPoolTimeoutError
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.router import api_router as research_api_router
from app.api.routes.health import router as health_router
from app.core.auth import get_research_principal
from app.core.config import get_settings
from app.core.csrf import CSRFMiddleware
from app.core.database import SessionLocal, init_db
from app.core.i18n import bind_request_language
from app.core.llm_tenant_scope import bind_llm_cache_tenant
from app.core.rate_limit import AuthFailureLimitMiddleware, enforce_rate_limit
from app.core.raw_body import RawBodyMiddleware
from app.llm.factory import validate_llm_configuration
from app.llm.model_aliases import configure_model_aliases
from app.seed import apply_master_taxonomy_to_stubs, ensure_company_master
from app.services.tenant_llm_settings_service import bind_tenant_llm_settings

try:  # preload optional probe modules during process startup, not in a request
    import urllib.request  # noqa: F401

    import redis  # noqa: F401
except Exception:  # noqa: BLE001 — readiness reports the unavailable dependency
    pass


def _start_embedder_warmup(settings) -> None:
    """Precarga el embedder en un hilo: sin bloquear el arranque y fail-open."""
    import threading

    def _run() -> None:
        from app.services.hybrid_retrieval import warm_models

        ready = warm_models(
            str(getattr(settings, "rag_dense_model", "") or "sentence-transformers/all-MiniLM-L6-v2")
        )
        if not ready:
            # fastembed no pudo cargar (p. ej. HF_HUB_OFFLINE=1 sin su modelo en cache):
            # las busquedas caeran al fallback sentence-transformers, asi que se
            # precalienta ese para que la primera consulta no pague ~9 s de carga.
            try:
                from app.services.rag import RAGIndex

                RAGIndex.warm_fallback()
            except Exception as exc:  # noqa: BLE001 - el warmup jamas rompe el arranque
                import logging

                logging.getLogger(__name__).warning(
                    "fallback embedder warmup skipped (%s: %s)", type(exc).__name__, exc
                )

    threading.Thread(target=_run, name="embedder-warmup", daemon=True).start()


def _start_pdf_warmup() -> None:
    """Precalienta matplotlib en un hilo: el import es perezoso desde que el
    arranque dejó de pagarlo (~4 s en frío por el escaneo de fuentes de
    font_manager); sin este hilo, el primer PDF de un contenedor recién
    desplegado pagaría esos ~4 s dentro de la petición y podría cruzar el
    presupuesto de <5 s de la descarga. Fail-open: si falla, el primer PDF lo
    paga, como antes de este cambio lo pagaba el arranque."""
    import threading

    def _run() -> None:
        try:
            import matplotlib.pyplot  # noqa: F401 - solo precalienta import y fuentes
        except Exception as exc:  # noqa: BLE001 - el warmup jamas rompe el arranque
            import logging

            logging.getLogger(__name__).warning(
                "pdf matplotlib warmup skipped (%s: %s)", type(exc).__name__, exc
            )

    threading.Thread(target=_run, name="pdf-matplotlib-warmup", daemon=True).start()


# Warmups no criticos para la primera pantalla, escalonados tras el arranque:
# medido 2026-12-15 tras un swap, embedder + matplotlib (reconstruye la cache
# de fuentes en /tmp en cada contenedor: HOME no escribible) + themes +
# common_sessions + rutas arrancaban a la vez en t=0 y el primer
# /health/ready tardo 9,3 s compitiendo con ellos. Lo del camino de peticion
# (embedder, common_sessions, rutas) sigue inmediato; PDF y themes esperan.
_PDF_WARMUP_DELAY_SECONDS = 45.0
_THEMES_WARMUP_DELAY_SECONDS = 25.0


def _start_delayed(delay_seconds: float, fn, name: str) -> threading.Timer:
    """Ejecuta ``fn`` tras ``delay_seconds`` en un Timer daemon (fail-open)."""

    def _run() -> None:
        try:
            fn()
        except Exception:  # noqa: BLE001 - un warmup jamas rompe el proceso
            logging.getLogger(__name__).warning("Warmup diferido %s fallido", name, exc_info=True)

    timer = threading.Timer(delay_seconds, _run)
    timer.name = name
    timer.daemon = True
    timer.start()
    return timer


@asynccontextmanager
async def lifespan(_: FastAPI):
    from app.core.db_admission import request_gate

    request_gate()  # Initialize and warn about degraded tiny pools at startup.
    settings = get_settings()
    # Threadpool síncrono (endpoints def + get_db) acotado al pool de BD:
    # con el defecto de AnyIO (40) y lecturas fuera de la cola de admisión,
    # las peticiones que sobran esperaban conexión dentro del pool hasta
    # el pool_timeout y el exceso de hilos CPU retrasaba las sondas de
    # salud de 1 s (down falso con Postgres sano). Ver sync_threadpool.py.
    from app.core.sync_threadpool import apply_sync_threadpool_limit

    apply_sync_threadpool_limit(settings)
    if "app_env" not in settings.model_fields_set:
        # app_env tiene default "local": sin APP_ENV explicito la API arrancaba
        # con auth firmada/rate limit/nonce en modo local (fail-open). El API
        # exige declararlo; los workers no pasan por aqui.
        raise RuntimeError("APP_ENV is not set: refusing to start the API with the implicit 'local' default")
    if settings.app_env.lower() != "test":
        from app.core.database import engine as _engine
        from app.core.pool_probe import install as _install_pool_probe

        _install_pool_probe(_engine)
        from app.core.slow_query import install as _install_slow_query

        _install_slow_query(_engine)
    if settings.app_env.lower() == "test":
        # Tests use an isolated disposable schema. Runtime environments migrate
        # with Alembic before the process starts.
        init_db()
    with SessionLocal() as db:
        configure_model_aliases(db)
    validate_llm_configuration(settings)
    from app.core import memdiag

    if memdiag.gate_open(settings):
        memdiag.start()
    if settings.app_env.lower() != "production":
        ensure_company_master()
    else:
        with SessionLocal() as db:
            apply_master_taxonomy_to_stubs(db)
            db.commit()

    # Schedule the worker jobs (Dramatiq enqueues) in the background without
    # blocking startup. Flagged off in tests via WORKERS_ENABLED=false.
    scheduler = None
    if settings.workers_enabled:
        from app.workers.scheduler import build_scheduler

        scheduler = build_scheduler(background=True)
        scheduler.start()

    if settings.app_env.lower() == "production":
        _start_embedder_warmup(settings)
        _start_delayed(_PDF_WARMUP_DELAY_SECONDS, _start_pdf_warmup, "pdf-warmup-delay")
        if settings.cache_prewarm_top_n > 0:
            from app.core.cache_prewarm import start_cache_prewarm

            start_cache_prewarm(
                SessionLocal,
                top_n=settings.cache_prewarm_top_n,
                delay_seconds=settings.cache_prewarm_delay_seconds,
            )
        # Cestas de mercado en el mismo single-flight que las peticiones:
        # el primer usuario no paga las descargas tras reiniciar un proceso.
        from app.api.routes.market import start_themes_warmup

        _start_delayed(_THEMES_WARMUP_DELAY_SECONDS, start_themes_warmup, "themes-warmup-delay")
        # common_sessions (market_prices GROUP BY date, 0,8-11 s en frio) la
        # comparten /api/news, /api/market/changes y quotes_for: un calculo en
        # hilo al arrancar, con statement_timeout; fallo = solo log.
        from app.services.market_change import start_common_sessions_prewarm

        start_common_sessions_prewarm()

    if settings.app_env.lower() != "test":
        # Lo vivo tras el arranque (modulos, ORM, esquemas) ya no lo recorre el
        # GC en cada peticion: /portfolio/intelligence 1,72 -> 1,49 s con 300
        # posiciones. En tests no: el proceso de pytest arranca muchas apps.
        from app.core.gc_tuning import freeze_startup_heap

        freeze_startup_heap()

    if settings.app_env.lower() != "test":
        # FastAPI construye cada ruta perezosamente en la primera peticion que
        # la recorre (cientos de ms tras cada arranque). Se adelanta en un hilo
        # de fondo; en tests no, porque cada TestClient arrancaria otro hilo.
        from app.core.route_warmup import start_route_warmup

        start_route_warmup(app)

    yield

    if scheduler is not None:
        scheduler.shutdown(wait=False)
    # Los executores de sonda son de nivel de modulo: sin apagarlos, un
    # TestClient que abre y cierra muitas veces deja hilos vivos por proceso.
    # wait=False porque pueden tener sondas colgadas.
    _HEALTH_REQUIRED_EXECUTOR.shutdown(wait=False)
    _HEALTH_PROBE_EXECUTOR.shutdown(wait=False)
    _HEALTH_LLM_EXECUTOR.shutdown(wait=False)
    # Cliente Yahoo compartido de /api/market/quote y /candles (keep-alive).
    from app.api.routes.market import close_shared_yahoo_client
    from app.services.byok_quote_service import aclose_shared_byok_client

    close_shared_yahoo_client()
    await aclose_shared_byok_client()


_app_env = get_settings().app_env.strip().lower()
_EXPOSE_SCHEMA = _app_env in {"local", "test", "ci", "dev", "development"}

# /docs, /redoc y /openapi.json se montan SIN firma porque cuelgan de app, no
# del research router. Publicar el esquema completo de las 188 rutas firmadas es
# un plano gratis para quien intente reutilizar una firma capturada. Solo se
# exponen en entornos locales; data-engine/scripts/export_openapi.py sigue
# generando el JSON via app.openapi() sin necesidad de HTTP.
app = FastAPI(
    title="GerarAI Research Engine",
    version="0.8.0",
    lifespan=lifespan,
    docs_url="/docs" if _EXPOSE_SCHEMA else None,
    redoc_url="/redoc" if _EXPOSE_SCHEMA else None,
    openapi_url="/openapi.json" if _EXPOSE_SCHEMA else None,
)

app.add_middleware(CSRFMiddleware)
app.add_middleware(
    RawBodyMiddleware,
    # Sin cabecera de firma el request no puede pasar la auth: tope de 1MB
    # en vez de bufferizar 10-16MB antes de rechazarlo.
    max_unsigned_body_bytes=1024 * 1024,
    # Errores del navegador: publica y sin firma, 8KB (mas -> 413 sin bufferizar).
    max_body_bytes_cap_by_path={"/api/client-errors": 8 * 1024},
    max_body_bytes_by_prefix={
        # La ruta de subida valida contra MAX_DOCUMENT_BYTES (15MB); el
        # middleware le deja pasar hasta 16MB para que sea ella quien
        # responda con su error de validacion, no un 413 generico.
        "/api/knowledge/documents/upload": 16 * 1024 * 1024,
        # Subida de tesis de comunidad: misma regla (la ruta valida 15MB).
        "/api/community-theses/upload": 16 * 1024 * 1024,
        "/api/community-theses/": 16 * 1024 * 1024,
        # Misma regla para la ingesta de fuentes: la ruta valida el fichero
        # decodificado contra MAX_DOCUMENT_BYTES (15MB) y el middleware deja
        # margen de ~1MB para el overhead multipart (boundaries + headers).
        "/api/sources/documents/ingest-file": 16 * 1024 * 1024,
        # Importaciones de cartera (MAX_IBKR_IMPORT_BYTES=15MB, MAX_IMPORT_BYTES=10MB + multipart).
        "/api/portfolio/import/ibkr/xml": 16 * 1024 * 1024,
        "/api/portfolio/import/ibkr/csv": 16 * 1024 * 1024,
        "/api/portfolio/import/file": 11 * 1024 * 1024,
    },
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-CavaAI-Tenant",
        "X-CavaAI-User",
        "X-CavaAI-Timestamp",
        "X-CavaAI-Nonce",
        "X-CavaAI-Method",
        "X-CavaAI-Path",
        "X-CavaAI-Body-Hash",
        "X-CavaAI-Signature",
        "X-CSRF-Token",
        "X-CSRFToken",
        "X-XSRF-Token",
    ],
)
# #E5: latencia por endpoint. ASGI puro (no BaseHTTPMiddleware, que paga una
# tarea extra por request), etiqueta por PLANTILLA de ruta y agrega por ventana
# en un hilo daemon. Se autodesactiva con APP_ENV=test para no escribir en la BD
# de la sesion de tests. El coste que se anade a cada request se mide y se expone
# en `overhead_*`.
app.add_middleware(AuthFailureLimitMiddleware)
if get_settings().app_env.lower() != "test":
    from app.core.pool_probe import SlowRequestMiddleware

    app.add_middleware(SlowRequestMiddleware)

private_dependencies = [
    Depends(get_research_principal),
    Depends(enforce_rate_limit),
    # Idioma de generacion de la peticion (i18n): va el primero de los
    # "binds" para que get_db y los servicios lo vean ya fijado.
    Depends(bind_request_language),
    Depends(bind_llm_cache_tenant),
    Depends(bind_tenant_llm_settings),
]


async def _detail_response(
    request: Request,
    status: int,
    detail: str,
    *,
    public_code: str,
    headers: Mapping[str, str] | None = None,
    request_id: str | None = None,
) -> JSONResponse:
    """Conserva el detalle privado o el contrato de v1, sin descontar dos veces."""
    if not request.url.path.startswith("/api/v1/"):
        return JSONResponse(status_code=status, content={"detail": detail}, headers=headers)

    from app.services import public_api

    ref = request_id or public_api.new_request_id()
    measured = getattr(request.state, "public_api_rate_headers", None)
    if measured is None and status in {404, 405, 422}:
        # FastAPI puede resolver el método, la ruta o validar los parámetros
        # antes de entrar en _serve. Aún no se ha medido ningún presupuesto.
        limit = (public_api.OPENAPI_IP_RATE_LIMIT if request.url.path == "/api/v1/openapi.json"
                 else public_api.IP_RATE_LIMIT)
        try:
            measured = await public_api.enforce_limits(request, None, ip_limit=limit)
        except public_api.PublicApiError as exc:
            return public_api.error_response(exc, ref)
    error = public_api.PublicApiError(
        status, public_code, detail, headers={**(measured or {}), **(headers or {})},
    )
    return public_api.error_response(error, ref)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Cierre de red para excepciones no capturadas.

    Sin esto, cualquier error que se escape de un handler devolvía el
    ``{"detail": "Internal Server Error"}`` pelado de FastAPI, sin id de
    correlación: era imposible casar un reporte de usuario con el log.
    """
    from app.core.errors import safe_detail

    detail = safe_detail(exc, 500)
    ref = detail.rsplit("ref: ", 1)[-1].rstrip(")")
    # nosemgrep: gerarai-broad-except-pass -- el seguimiento de errores nunca cambia la respuesta 500
    try:
        from app.core.error_reporting import report_exception

        report_exception(
            exc,
            ref=ref,
            method=request.method,
            path=request.url.path,
        )
    except Exception:  # noqa: BLE001
        pass
    return await _detail_response(request, 500, detail, public_code="internal_error", request_id=ref)


async def db_value_out_of_range_handler(request: Request, exc: Exception) -> JSONResponse:
    """Entero o valor que la BD no puede representar (p. ej. ``offset=2**63``).

    Sin esto llegaba al handler genérico y devolvía 500: SQLite lanza
    OverflowError al enlazar el parámetro y Postgres DataError («bigint out of
    range»). Es entrada inválida del cliente, así que 422. Un OverflowError que
    no viene de la BD se trata como cualquier excepción no controlada (500).
    """
    from app.core.errors import MSG_VALUE_OUT_OF_RANGE, is_db_value_out_of_range

    if is_db_value_out_of_range(exc):
        return await _detail_response(
            request, 422, MSG_VALUE_OUT_OF_RANGE, public_code="validation_error",
        )
    return await unhandled_exception_handler(request, exc)


def _finite_json(value):
    """NaN/±Infinity -> texto, recursivo: JSON estricto no los admite."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _finite_json(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_finite_json(item) for item in value]
    return value


async def request_validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 de validación que siempre se puede serializar.

    El cuerpo JSON admite ``NaN``/``Infinity`` (``json.loads`` los acepta) y el
    422 por defecto de FastAPI devuelve el ``input`` rechazado: al serializarlo
    con ``allow_nan=False`` reventaba con ValueError y la petición acababa en
    500. Los cuerpos binarios rechazados también pueden contener bytes que no
    son UTF-8: se muestran con reemplazo, sin cambiar el cuerpo usado por auth.
    Mismo contenido que el 422 por defecto para entradas válidas en UTF-8.
    """
    errors = jsonable_encoder(
        exc.errors(), custom_encoder={bytes: lambda value: value.decode("utf-8", errors="replace")}
    )
    if request.url.path.startswith("/api/v1/"):
        # Contrato público: mismo envoltorio que el resto de la API v1
        # (docs/api-publica.md y /developers prometen validation_error).
        # El detalle por campo va en el mensaje, sin filtrar el input.
        fields = ", ".join(
            ".".join(str(part) for part in error.get("loc", []) if part != "query")
            for error in errors
        )
        return await _detail_response(
            request, 422,
            f"Parámetros no válidos: {fields}." if fields else "Parámetros no válidos.",
            public_code="validation_error",
        )
    return JSONResponse(status_code=422, content={"detail": _finite_json(errors)})


async def public_api_http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """404/405 de /api/v1 con el envoltorio estándar; el resto, como siempre."""
    if request.url.path.startswith("/api/v1/") and exc.status_code in (404, 405):
        code = "not_found" if exc.status_code == 404 else "method_not_allowed"
        message = (
            "Ruta de API no encontrada. La documentación está en /developers."
            if exc.status_code == 404
            else "La API pública v1 es de solo lectura: usa GET."
        )
        return await _detail_response(
            request, exc.status_code, message, public_code=code, headers=exc.headers,
        )
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail},
                        headers=exc.headers)


app.add_exception_handler(RequestValidationError, request_validation_error_handler)
app.add_exception_handler(StarletteHTTPException, public_api_http_exception_handler)
app.add_exception_handler(OverflowError, db_value_out_of_range_handler)
app.add_exception_handler(SQLAlchemyDataError, db_value_out_of_range_handler)


async def db_pool_timeout_handler(request: Request, exc: Exception) -> JSONResponse:
    """Pool de BD saturado: 503 reintentable, no 500 tras 30 s de espera.

    sqlalchemy.exc.TimeoutError salta cuando una peticion agota
    db_pool_timeout esperando conexion (5 s en el proceso HTTP). Antes
    caia en el handler generico: 500 «Internal server error» cuando el
    cliente web ya habia declarado su propio timeout (8/15 s) y reintentado
    apilando otra peticion sobre el pool saturado. Es saturacion temporal,
    no un fallo del motor: 503 con Retry-After corto, que el cliente web
    honra con un unico reintento dentro de su presupuesto
    (lib/research/client.ts). Sin detalle interno en la respuesta.
    """
    logging.getLogger("gerarai.db_pool").warning(
        "db_pool_timeout path=%s", request.url.path
    )
    return await _detail_response(
        request, 503, "Database busy; try again shortly.", public_code="engine_unavailable",
        headers={"Retry-After": "2"},
    )


app.add_exception_handler(SQLAlchemyPoolTimeoutError, db_pool_timeout_handler)


async def upstream_network_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Proveedor externo caído o inaccesible (Yahoo, FRED, SEC, Finnhub...).

    Varios handlers solo capturaban RuntimeError y la excepción de red del
    cliente HTTP (httpx, requests, curl_cffi de yfinance) llegaba al handler
    genérico: 500 «Internal server error», como si fallara el motor. Es un
    fallo del proveedor: 502 con id de correlación y sin el texto crudo (que
    puede llevar la URL con la api key; safe_detail lo redacta en el log).
    """
    from app.core.errors import safe_detail

    detail = safe_detail(exc, 502)
    return await _detail_response(
        request, 502, detail, public_code="engine_unavailable",
        request_id=detail.rsplit("ref: ", 1)[-1].rstrip(")"),
    )


def _upstream_network_errors() -> list[type[Exception]]:
    import httpx
    import requests

    errors: list[type[Exception]] = [httpx.HTTPError, requests.RequestException]
    try:
        from curl_cffi.requests.exceptions import RequestException as CurlRequestException
    except ImportError:  # pragma: no cover - curl_cffi llega con yfinance
        pass
    else:
        errors.append(CurlRequestException)
    return errors


for _upstream_error in _upstream_network_errors():
    app.add_exception_handler(_upstream_error, upstream_network_error_handler)


async def job_queue_unavailable_handler(request: Request, exc: Exception) -> JSONResponse:
    """Redis (cola de trabajos) caído al encolar: 503 explícito, no 500 genérico.

    Los endpoints «-async»/«refresh» encolan con Dramatiq; con Redis caído el
    ``.send()`` lanzaba ``redis.exceptions.ConnectionError`` y la petición
    acababa en un 500 «Internal server error» sin causa. No se ha encolado
    nada, así que es un 503 reintentable y queda en el log con ruta y causa.
    """
    logging.getLogger("gerarai.job_queue").warning(
        "job_queue_unavailable path=%s cause=%s", request.url.path, type(exc).__name__
    )
    return await _detail_response(
        request, 503, "Background job queue unavailable; nothing was queued. Try again shortly.",
        public_code="engine_unavailable",
        headers={"Retry-After": "30"},
    )


class SecurityHeadersMiddleware:
    """Agrega cabeceras de seguridad estandar a todas las respuestas HTTP.

    ASGI puro (antes ``@app.middleware("http")``, que es BaseHTTPMiddleware):
    mismas cabeceras con la misma semantica de ``setdefault`` y en la misma
    posicion de la pila (la mas externa de las propias), sin la tarea y los
    canales extra por peticion ni el reenvio del cuerpo por un canal en memoria.
    """

    _HEADERS = (
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        ("Referrer-Policy", "strict-origin-when-cross-origin"),
        ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
    )

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self._HEADERS:
                    headers.setdefault(name, value)
                # Uvicorn maps HTTPS from its configured trusted proxies into
                # the ASGI scheme. Do not trust raw forwarded headers here.
                if scope.get("scheme") == "https":
                    headers.setdefault("Strict-Transport-Security", "max-age=31536000")
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(SecurityHeadersMiddleware)


try:
    import redis.exceptions as _redis_exceptions
except ImportError:  # pragma: no cover - redis llega con dramatiq
    pass
else:
    for _queue_error in (_redis_exceptions.ConnectionError, _redis_exceptions.TimeoutError):
        app.add_exception_handler(_queue_error, job_queue_unavailable_handler)

# /api/health es público (sin firma): lo montamos fuera del research API
# para que orquestación/monitoreo pueda consultarlo sin identidad.
app.include_router(health_router, prefix="/api")


@app.get("/api/csrf-token", tags=["auth"])
def get_csrf_token() -> dict[str, str]:
    """Obtiene un token CSRF para peticiones mutantes sin firma Research OS."""
    from app.core.csrf import generate_csrf_token

    return {"csrf_token": generate_csrf_token()}


from app.api.routes.telegram_link import relay_router  # noqa: E402

app.include_router(relay_router)

# Lectura de Asistenta (HMAC metodo+ruta, flag apagado por defecto): fuera
# de private_dependencies como el relay de vinculacion; su auth es la firma.
from app.api.routes.asistenta_lectura import router as asistenta_lectura_router  # noqa: E402

app.include_router(asistenta_lectura_router)

# MCP de solo lectura (Bearer propio, flag apagado por defecto): fuera de
# private_dependencies como la lectura de Asistenta; su auth es el token.
from app.api.routes.mcp_readonly import router as mcp_readonly_router  # noqa: E402

app.include_router(mcp_readonly_router)

# API publica v1 (claves por usuario, solo lectura): fuera de
# private_dependencies como MCP/Asistenta; su auth es la clave Bearer del
# usuario con scopes y limite por clave/IP (app/services/public_api.py).
# La gestion de claves si va dentro del router privado (/settings/api-keys).
from app.api.routes.public_api import public_router as public_api_router  # noqa: E402

app.include_router(public_api_router)

# Feed ICS publico (token en la URL, sin identidad firmada): fuera de
# private_dependencies, con limite por IP. Las rutas /api/calendar/feed
# GET/POST/DELETE siguen autenticadas dentro de research_api_router.
from app.api.routes.calendar import public_router as calendar_public_router  # noqa: E402
from app.core.rate_limit import enforce_public_ip_rate_limit  # noqa: E402

app.include_router(
    calendar_public_router,
    prefix="/api/calendar",
    tags=["calendar"],
    dependencies=[Depends(enforce_public_ip_rate_limit)],
)

# Enlace publico de tesis (token en la URL, sin identidad firmada): limite
# por IP en cubo propio (no comparte presupuesto con el feed ICS). El
# resto de /api/thesis sigue autenticado.
from app.api.routes.thesis import public_router as thesis_public_router  # noqa: E402
from app.core.rate_limit import enforce_public_thesis_rate_limit  # noqa: E402

app.include_router(
    thesis_public_router,
    prefix="/api/thesis",
    tags=["thesis"],
    dependencies=[Depends(enforce_public_thesis_rate_limit)],
)

# Lista compartible publica por token (P6): mismo patron que la tesis
# publica; el resto de /api/community sigue autenticado.
from app.api.routes.shared_lists import public_router as shared_list_public_router  # noqa: E402

app.include_router(
    shared_list_public_router,
    prefix="/api/community",
    tags=["community"],
    dependencies=[Depends(enforce_public_thesis_rate_limit)],
)

# Conteos publicos de la comunidad (pagina /comunidad-de-tesis): solo
# cifras agregadas sin identidad, con limite por IP en cubo propio. Va
# antes del router privado para que /public-summary no caiga en
# /api/community-theses/{publication_id}.
from app.api.routes.community_theses import public_router as community_public_router  # noqa: E402
from app.core.rate_limit import enforce_public_community_rate_limit  # noqa: E402

app.include_router(
    community_public_router,
    prefix="/api/community-theses",
    tags=["community"],
    dependencies=[Depends(enforce_public_community_rate_limit)],
)

# Diagnostico de memoria: fuera de la firma Research OS (lo invoca el operador
# dentro del contenedor) pero con flag apagada = 404, token propio y limite por IP.
from app.api.routes.memory_diagnostics import router as memory_diagnostics_router  # noqa: E402

app.include_router(
    memory_diagnostics_router,
    prefix="/api",
)

# Errores del front (POST /api/client-errors): publica, sin firma ni datos de
# vuelta; su propio limite por IP hash y global dentro de la ruta.
from app.api.routes.client_errors import router as client_errors_router  # noqa: E402

app.include_router(client_errors_router, prefix="/api", tags=["client-errors"])

app.include_router(
    research_api_router,
    prefix="/api",
    dependencies=private_dependencies,
)

# Honeypot (pentest fase 2): superficies falsas con canarios, solo en
# produccion (en local/test no se montan: fail-closed). Aislado de datos
# reales por construccion (fixtures estaticos, sin BD).
if getattr(get_settings(), "app_env", "local").lower() in {"production", "prod"}:
    from app.api.routes.honeypot import router as honeypot_router  # noqa: E402

    app.include_router(honeypot_router)


class RootOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str
    service: str


class HealthLiveOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str


class HealthReadyOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str
    checks: dict[str, str]
    # Build desplegado (main-<sha>): el frontend lo cruza con su propio
    # SHA en /api/readiness; un swap a medias no puede salir «ready».
    version: str | None = None


@app.get("/", response_model=RootOut)
async def root():
    return {"status": "ok", "service": "GerarAI Research Engine"}


@app.get("/health", response_model=HealthLiveOut)
@app.get("/health/live", response_model=HealthLiveOut)
async def health_live():
    """Liveness — process is up. Does not check dependencies."""
    return {"status": "ok"}


HEALTH_READY_TIMEOUT_SECONDS = 1.0
# Dos executors y no uno. La BD es la unica dependencia hard-required: si
# comparte pool con Redis/Qdrant/MinIO, tres sondas opcionales que se quedan
# colgadas (aceptan la conexion y nunca responden) consumian los 4 hilos y la
# sonda de BD ya nofindaba ninguno -> checks["database"] != "ok" -> 503
# permanente con la base de datos perfectamente sana, y sin reaper que lo
# desbloquee. asyncio.wait_for cancela la espera, no el hilo.
_HEALTH_REQUIRED_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="gerarai-health-required")
# Un executor dedicado evita que ``asyncio.run``/el cierre de un test espere a
# los hilos de sondas que vencieron su timeout. Las sondas conservan su propio
# timeout de red y los hilos remanentes terminan solos al concluir.
# 8 hilos para 7 sondas opcionales (redis, qdrant, object_storage, pool,
# queues, embeddings, scheduler): ninguna puede quedarse en cola detras de sondas
# colgadas y perder su deadline de 1 s sin haber corrido (la de pool es la
# senal A11).
_HEALTH_PROBE_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="gerarai-health-probe")
# La sonda LLM es barata (config + bridge local) pero hard-required: un pool
# propio evita que sondas opcionales colgadas la dejen sin hilo y conviertan
# un backend sano en 503.
_HEALTH_LLM_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gerarai-health-llm")


def _probe_database(_settings) -> str:
    """Comprueba la BD sin convertir errores de infraestructura en 500.

    Usa el engine dedicado de salud, no el pool de peticiones: con el pool
    saturado por trafico, el checkout esperaba el pool_timeout (5 s), la
    sonda vencia su deadline de 1 s y readiness devolvia 503 (contenedor
    unhealthy) con Postgres sano. La presion del pool de peticiones se
    reporta aparte en _probe_pool como degraded sin 503.
    """
    from sqlalchemy import text

    from app.core.database import health_engine

    with health_engine().connect() as conn:
        # statement_timeout acota la sonda a nivel de servidor. Sin el, un
        # lock de Postgres puede dejar el hilo bloqueado indefinidamente y
        # Slottear el executor dedicado para siempre. En SQLite no aplica.
        if conn.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL statement_timeout = '1s'"))
        conn.execute(text("SELECT 1"))
    return "ok"


_ALEMBIC_HEADS: "frozenset[str] | None" = None


def _alembic_heads() -> "frozenset[str]":
    """Revisiones head del código desplegado, cacheadas por proceso."""
    global _ALEMBIC_HEADS
    if _ALEMBIC_HEADS is None:
        from pathlib import Path

        from alembic.config import Config
        from alembic.script import ScriptDirectory

        root = Path(__file__).resolve().parent
        config = Config(str(root / "alembic.ini"))
        config.set_main_option("script_location", str(root / "alembic"))
        _ALEMBIC_HEADS = frozenset(ScriptDirectory.from_config(config).get_heads())
    return _ALEMBIC_HEADS


def _probe_schema(_settings) -> str:
    """Alembic en head: la BD está en la revisión que el código espera.

    El entrypoint corre ``alembic upgrade head`` antes de uvicorn, pero
    readiness no lo verificaba: una BD restaurada a una revisión vieja, un
    worker con código nuevo contra esquema viejo o un upgrade a medias se
    veían como errores de usuario con readiness verde. También degradan
    los issues de migración registrados por init_db (schema_migration_issues),
    que /api/health ya exponía pero readiness ignoraba.
    """
    from sqlalchemy import text

    from app.core.database import health_engine, schema_migration_issues

    if schema_migration_issues():
        return "error:migration_issues"
    heads = _alembic_heads()
    if not heads:
        return "error:no_heads"
    with health_engine().connect() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL statement_timeout = '1s'"))
        rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
    current = {str(row[0]) for row in rows}
    if not current:
        return "error:no_alembic_version"
    if current != set(heads):
        return "error:alembic_not_head"
    return "ok"


# Presión de pool (A11, 11-dic-2026): una conexión retenida 278 s tumbó el
# motor con 92× 503 mientras /health/ready seguía en 200, porque la sonda de
# BD solo abre una conexión y no mide la capacidad del pool. La propia sonda
# de pool (app/core/pool_probe.py, umbral 10) ya considera presión 10
# conexiones fuera; aquí se degrada con una conexión retenida más de 60 s o
# con el pool lleno (checkedout == pool_size + max_overflow).
_POOL_PRESSURE_MAX_HELD_SECONDS = 60.0


def _probe_pool(settings) -> str:
    """Capacidad del pool de BD: conexiones fuera y retenciones largas.

    No abre una conexión nueva para medir (eso sumaría presión): lee el
    estado del pool y las edades que ya registra pool_probe. Fail-open: sin
    sonda instalada (tests) o ante cualquier error, se reporta el fallo sin
    romper la ruta; la BD sigue siendo la única sonda que tira 503.
    """
    import logging

    from app.core.database import engine

    try:
        checked_out = engine.pool.checkedout()
        capacity = None
        try:
            capacity = int(settings.db_pool_size) + int(settings.db_max_overflow)
        except Exception:  # noqa: BLE001 — settings de test sin esos campos
            capacity = None
        held = []
        try:
            from app.core.pool_probe import outstanding as _pool_outstanding

            held = _pool_outstanding()
        except Exception:  # noqa: BLE001 — sin sonda instalada no hay edades
            held = []
    except Exception as exc:  # noqa: BLE001 — el pool nunca tumba readiness
        return f"error:{type(exc).__name__}"
    oldest_held_s = held[0][0] if held else 0.0
    at_capacity = capacity is not None and checked_out >= capacity
    old_checkout = oldest_held_s > _POOL_PRESSURE_MAX_HELD_SECONDS
    if at_capacity or old_checkout:
        reason = "capacity+old_checkout" if at_capacity and old_checkout else (
            "capacity" if at_capacity else "old_checkout"
        )
        # Uvicorn gestiona este logger aun cuando el root de la aplicacion
        # no tiene handler. pool_probe solo conserva frames del propio codigo.
        logging.getLogger("uvicorn.error.gerarai.pool").warning(
            "db pool pressure in readiness: reason=%s checked_out=%s capacity=%s "
            "oldest_held_s=%.0f oldest_checkouts=%s",
            reason,
            checked_out,
            capacity if capacity is not None else "?",
            oldest_held_s,
            " | ".join(f"{age:.0f}s {frame or '?'}" for age, frame in held[:3]) or "-",
        )
        return "error:pool_pressure"
    return "ok"


def _probe_redis(settings) -> str:
    """Redis es opcional en SQLite local, pero su estado se reporta siempre."""
    import redis

    from app.core.redis_retry import no_retry

    client = redis.from_url(
        settings.redis_url,
        socket_connect_timeout=HEALTH_READY_TIMEOUT_SECONDS,
        socket_timeout=HEALTH_READY_TIMEOUT_SECONDS,
        retry=no_retry(),
    )
    client.ping()
    return "ok"


def _probe_qdrant(settings) -> str:
    """Qdrant liveness; un 4xx/5xx nunca se considera una respuesta sana.

    Unificado con docker-compose (GET /healthz vía bash /dev/tcp).
    /readyz exigía colecciones/shards listos y marcaba degraded en
    arranques fríos aunque Qdrant ya aceptaba tráfico.
    """
    import urllib.request

    with urllib.request.urlopen(
        f"{settings.qdrant_url.rstrip('/')}/healthz",
        timeout=HEALTH_READY_TIMEOUT_SECONDS,
    ) as resp:
        return "ok" if resp.status < 500 else f"error:status_{resp.status}"


def _probe_minio(settings) -> str:
    """Almacenamiento de objetos (S3): el bucket existe CON las claves dadas.

    El nombre de la función es histórico: MinIO está retirado de producción
    (docs/MINIO_RETIREMENT.md) y el endpoint configurado es Garage; la clave
    del check es ``object_storage`` por ese mismo motivo.

    Antes bastaba cualquier respuesta HTTP <500: un 403 por claves viejas
    contaba como "ok" (la clase exacta del incidente Garage de A16/A17:
    contenedores con claves que ya no valían y readiness en verde). Ahora se
    hace un HEAD autenticado del bucket (``bucket_exists``, el mismo que usa
    DocumentStore): claves rechazadas o bucket ausente degradan el check.
    Solo se expone la clase del error, nunca su texto ni las claves.
    """
    import urllib3
    from minio import Minio

    endpoint = settings.minio_endpoint
    secure = endpoint.startswith("https://")
    endpoint = endpoint.replace("http://", "").replace("https://", "")
    try:
        client = Minio(
            endpoint,
            access_key=getattr(settings, "minio_access_key", "") or None,
            secret_key=getattr(settings, "minio_secret_key", "") or None,
            secure=secure,
            region=getattr(settings, "minio_region", "") or None,
            http_client=urllib3.PoolManager(
                timeout=urllib3.Timeout(
                    connect=HEALTH_READY_TIMEOUT_SECONDS,
                    read=HEALTH_READY_TIMEOUT_SECONDS,
                ),
                retries=False,
            ),
        )
        bucket = getattr(settings, "minio_bucket", "") or "research"
        return "ok" if client.bucket_exists(bucket) else "error:bucket_missing"
    except Exception as exc:  # noqa: BLE001 — readiness reports the failure class
        return f"error:{type(exc).__name__}"


# El watchdog de colas corre en el scheduler cada 5 min y publica su ultimo
# resultado en Redis con TTL de 15 min (queue_watchdog.tick_result). La sonda
# solo LEE ese resultado: muestrear las 16 colas aqui convertiria readiness
# en carga sobre Redis y duplicaria la logica de atasco.
_QUEUE_WATCHDOG_MAX_AGE_SECONDS = 900.0


def _queues_status(raw, *, now: float | None = None) -> str:
    """Traduce el ultimo resultado del watchdog de colas a un check.

    Sin resultado (scheduler/watchdog parado o Redis vaciado) o con el
    resultado caducado no se afirma salud: es ``error:...`` y degrada el
    status agregado sin tirar 503, como el resto de opcionales. Una cola
    atascada segun el watchdog (cabeza vieja y profundidad que no decrece)
    es ``error:queue_stuck``; no se revela que cola ni su profundidad.
    """
    import json
    import time

    if raw is None:
        return "error:queue_watchdog_no_result"
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    try:
        result = json.loads(raw)
        ts = float(result["ts"])
        stuck = result["stuck"]
    except (ValueError, KeyError, TypeError):
        return "error:queue_watchdog_bad_result"
    age = (now if now is not None else time.time()) - ts
    # ts NaN/inf (JSON los acepta) o futuro: la comparacion de caducidad
    # daba False y un resultado corrupto o de un reloj adelantado afirmaba
    # "ok" para siempre. Sin edad medida y plausible no se afirma salud.
    if not math.isfinite(age) or age < -60:
        return "error:queue_watchdog_bad_result"
    if age > _QUEUE_WATCHDOG_MAX_AGE_SECONDS:
        return "error:queue_watchdog_stale"
    if not isinstance(stuck, list):
        return "error:queue_watchdog_bad_result"
    if stuck:
        return "error:queue_stuck"
    # Rafaga de dead-letter entre ticks (A22): la XQ acumulada no degrada,
    # su crecimiento si; es el oyente externo de un actor rompiendose.
    growth = result.get("deadletter_growth", [])
    if not isinstance(growth, list):
        return "error:queue_watchdog_bad_result"
    if growth:
        return "error:queue_deadletter_growth"
    return "ok"


def _probe_queues(settings) -> str:
    """Colas Dramatiq visibles desde fuera (A15): ultimo tick del watchdog.

    Hasta ahora un backlog atascado (p. ej. sec=716 en el deploy de A14)
    solo se veia mirando Redis a mano o esperando la alerta in-app; ningun
    endpoint lo exponia. Esto lo resume en readiness sin revelar colas,
    profundidades ni edades.
    """
    import redis

    from app.core.redis_retry import no_retry
    from app.services.queue_watchdog import QUEUE_WATCHDOG_RESULT_KEY

    client = redis.from_url(
        settings.redis_url,
        socket_connect_timeout=HEALTH_READY_TIMEOUT_SECONDS,
        socket_timeout=HEALTH_READY_TIMEOUT_SECONDS,
        retry=no_retry(),
    )
    return _queues_status(client.get(QUEUE_WATCHDOG_RESULT_KEY))


_GO_QUOTA_REFRESH_LOCK = threading.Lock()
_GO_QUOTA_REFRESHING = False


def _refresh_go_quota_in_background(settings) -> None:
    """Relee /usage de Go fuera del deadline de readiness (cache 15 min).

    La primera lectura puede tardar hasta 5 s y readiness corta a 1 s: si
    la sonda esperase, el check LLM saldria ``error:TimeoutError`` y el
    contenedor pasaria a 503 por una cuota agotada, que es degradacion del
    producto, no caida del motor. Se refresca en un hilo daemon con
    single-flight y la sonda declara con lo ultimo conocido.
    """
    global _GO_QUOTA_REFRESHING
    with _GO_QUOTA_REFRESH_LOCK:
        if _GO_QUOTA_REFRESHING:
            return
        _GO_QUOTA_REFRESHING = True

    def _run() -> None:
        global _GO_QUOTA_REFRESHING
        try:
            from app.llm.opencode_usage import fetch_cached_go_weekly_resets_at

            fetch_cached_go_weekly_resets_at(
                settings.chat_go_subscription_base_url,
                (settings.opencode_go_api_key or "").strip(),
                session=getattr(settings, "opencode_go_session", None),
            )
        except Exception:  # noqa: BLE001 - el refresco nunca rompe readiness
            pass
        finally:
            with _GO_QUOTA_REFRESH_LOCK:
                _GO_QUOTA_REFRESHING = False

    threading.Thread(target=_run, name="gerarai-go-quota-refresh", daemon=True).start()


def _llm_quota_degraded(settings) -> bool:
    """Cuota de IA agotada conocida: breaker abierto o renovacion futura.

    Solo lecturas locales (breakers en memoria y cache de /usage); si la
    cache caduco se pide un refresco en segundo plano. Sin esto readiness
    decia ``llm: ok`` con la cuota del Cerebro agotada hasta la renovacion
    mensual y /estado pintaba «Inteligencia artificial: Operativo».

    La cadena activa manda: si un candidato puede responder (Gemini unico
    o respaldo Gemini con la cuota de OpenCode Go agotada) NO hay
    ``degraded:quota``; un breaker viejo de un proveedor fuera de la
    cadena tampoco degrada. Con LLM_PROVIDER=gemini ni se consulta la
    cuota de Go (ni cache ni refresco en segundo plano).
    """
    try:
        from app.services.llm_availability import availability

        chat = availability("chat", settings)
        if chat.get("can_start"):
            return False
        if chat.get("state") == "paused" and chat.get("reason") in ("quota", "payment"):
            return True
        if chat.get("state") == "off":
            return False
    except Exception:  # noqa: BLE001 - seguir con la cache de Go
        pass
    if getattr(settings, "gemini_only", False):
        return False
    if not getattr(settings, "chat_go_subscription_enabled", False):
        return False
    if not (getattr(settings, "opencode_go_api_key", "") or "").strip():
        return False
    from app.llm.opencode_usage import (
        go_quota_cache_fresh,
        last_known_go_quota_resets_at,
    )

    if not go_quota_cache_fresh():
        _refresh_go_quota_in_background(settings)
    return last_known_go_quota_resets_at() is not None


def _probe_llm(settings) -> str:
    """Configuracion LLM y cuota conocida, sin generar ni gastar tokens.

    Un proveedor deshabilitado o una config incoherente (sin clave, modelo no
    aprobado, URL invalida) devuelve ``error:<motivo>`` (hard-required). Si
    la URL apunta al bridge local, se sondea su ``/health`` con timeout
    corto. Con la config sana pero la cuota agotada devuelve
    ``degraded:quota``: el motor sirve el resto del producto, asi que
    degrada el estado publico sin tirar 503 ni marcar el contenedor
    unhealthy.
    """
    from app.llm.readiness import bridge_health_url, llm_configuration_issue

    issue = llm_configuration_issue(settings)
    if issue:
        return f"error:{issue}"
    health_url = (
        None
        if getattr(settings, "gemini_only", False)
        else bridge_health_url(getattr(settings, "opencode_go_base_url", ""))
    )
    if health_url:
        import urllib.error
        import urllib.request

        try:
            with urllib.request.urlopen(health_url, timeout=HEALTH_READY_TIMEOUT_SECONDS) as resp:
                if resp.status >= 500:
                    return f"error:status_{resp.status}"
        except urllib.error.HTTPError as exc:
            if exc.code >= 500:
                return f"error:status_{exc.code}"
        except Exception as exc:  # noqa: BLE001 — readiness reports the failure class
            return f"error:{type(exc).__name__}"
    try:
        if _llm_quota_degraded(settings):
            return "degraded:quota"
    except Exception:  # noqa: BLE001 - no saber la cuota no es estar operativo
        return "degraded:quota_unverified"
    return "ok"


# Latidos que prueban que las tareas programadas corren de verdad: el
# watchdog de colas (5 min), la ingesta de noticias seguida (2 h) y las
# notificaciones de noticias en la app (15 min). Umbrales con margen sobre
# la cadencia para jitter (news_refresh suma hasta 10 min) y una parada
# breve de despliegue: con el umbral igual al intervalo, readiness
# degradaba en cada ciclo antes del siguiente tick aunque todo corriera.
# Pasado el umbral el estado publico degrada en vez de decir «Operativo»
# con tareas sin comprobar o ingestas viejas; la muerte del scheduler la
# sigue cazando queue_watchdog en 20 min.
_SCHEDULER_HEARTBEAT_MAX_AGE_SECONDS = {
    "queue_watchdog": 20 * 60,
    "news_refresh": 3 * 60 * 60,
    "tracked_news_in_app": 60 * 60,
}


def _scheduler_heartbeat_status(last_runs: dict, *, now=None) -> str:
    """Traduce latidos a check: sin latido, ilegible, futuro o viejo degrada."""
    from datetime import UTC, datetime

    from app.services.scheduler_heartbeat import HEARTBEAT_FUTURE_TOLERANCE

    current = now or datetime.now(UTC)
    for job_id, max_age in _SCHEDULER_HEARTBEAT_MAX_AGE_SECONDS.items():
        seen = last_runs.get(job_id)
        if seen is None:
            return f"error:heartbeat_missing_{job_id}"
        age = current - seen
        if age < -HEARTBEAT_FUTURE_TOLERANCE or age.total_seconds() > max_age:
            return f"error:heartbeat_stale_{job_id}"
    return "ok"


def _probe_scheduler(settings) -> str:
    """Tareas programadas observables desde la API via latidos en Redis.

    El scheduler corre en otro servicio y /api/health solo podia decir
    ``running: null``; el listener de latidos ya escribia cada job que
    termina bien, pero nadie lo cruzaba con readiness, asi que /estado
    decia «Operativo» con «Tareas programadas: Sin comprobar».
    """
    from app.services.scheduler_heartbeat import last_runs

    beats = last_runs(
        list(_SCHEDULER_HEARTBEAT_MAX_AGE_SECONDS),
        redis_url=settings.redis_url,
    )
    return _scheduler_heartbeat_status(beats)


def _probe_embeddings(settings) -> str:
    """Modelos fastembed que la configuracion activa necesita, en disco o cargados.

    Hueco r33: un modelo ausente de la cache (p. ej. e5-large o el
    reranker, no horneados, con la cache de runtime en el volumen
    /data/fastembed-cache y HF_HUB_OFFLINE=1) degradaba el RAG en
    silencio —warmup fail-open, fallo cacheado, fallback torch o pata
    omitida— con readiness 7/7. La sonda no carga modelos (segundos y
    RAM, fuera del deadline): comprueba presencia de pesos en la cache
    configurada u horneada y el fallo de carga ya cacheado en este
    proceso (ver hybrid_retrieval.embedding_models_status).

    Solo se exigen los modelos de los carriles encendidos: con el backend
    denso en sentence-transformers y los RAG de conocimiento/noticias
    apagados no se exige ningun modelo fastembed. Es una sonda opcional:
    degrada el status agregado sin tirar 503 (la app sirve sin RAG; un
    503 marcaria el contenedor unhealthy y pararia despliegues).
    """
    from app.services.hybrid_retrieval import (
        DEFAULT_DENSE_MODEL,
        DEFAULT_SPARSE_MODEL,
        embedding_models_status,
    )

    required: list[tuple[str, str]] = []
    backend = str(getattr(settings, "rag_embedding_backend", "fastembed") or "fastembed")
    if backend.strip().lower() != "sentence-transformers":
        required.append(
            ("dense", str(getattr(settings, "rag_dense_model", "") or DEFAULT_DENSE_MODEL))
        )
        if getattr(settings, "rag_hybrid_enabled", False):
            required.append(
                ("sparse", str(getattr(settings, "rag_sparse_model", "") or DEFAULT_SPARSE_MODEL))
            )
        reranker = str(getattr(settings, "rag_reranker_model", "") or "").strip()
        if reranker:
            required.append(("rerank", reranker))
    knowledge_on = bool(getattr(settings, "knowledge_rag_enabled", False))
    if knowledge_on or getattr(settings, "news_rag_enabled", False):
        # LocalEmbedder compartido (conocimiento y noticias): denso propio
        # + sparse de rag_sparse_model (knowledge_rag/runtime.make_embedder).
        required.append(
            ("dense", str(getattr(settings, "knowledge_rag_dense_model", "") or ""))
        )
        required.append(
            ("sparse", str(getattr(settings, "rag_sparse_model", "") or DEFAULT_SPARSE_MODEL))
        )
        if knowledge_on:
            reranker = str(
                getattr(settings, "knowledge_rag_reranker_model", "") or ""
            ).strip()
            if reranker:
                required.append(("rerank", reranker))
    return embedding_models_status(required)


async def _run_health_probe(name: str, probe, settings, executor=None) -> tuple[str, str]:
    """Ejecuta una sonda en un hilo y la corta al deadline compartido."""
    try:
        loop = asyncio.get_running_loop()
        future = loop.run_in_executor(executor or _HEALTH_PROBE_EXECUTOR, probe, settings)
        result = await asyncio.wait_for(
            future,
            timeout=HEALTH_READY_TIMEOUT_SECONDS,
        )
        return name, str(result)
    except TimeoutError:
        return name, "error:TimeoutError"
    except Exception as exc:  # noqa: BLE001 — reportar y continuar
        return name, f"error:{type(exc).__name__}"


# Single-flight de readiness: el healthcheck de Docker, el vigilante de
# despliegue y cualquier monitor externo pueden coincidir; sin coalescer,
# cada llamada concurrente encolaba su propia ronda de 9 sondas en
# executors de 1-8 hilos y las rondas encoladas perdian su deadline de 1 s
# sin haber corrido (error:TimeoutError con las dependencias sanas, justo
# bajo contencion). Las llamadas concurrentes comparten UNA ronda.
#
# Cache corta tras completar (15-dic-2026): sin ella, las llamadas
# SECUENCIALES (healthcheck Docker cada 15 s + las dos sondas del frontend
# con claves de cache distintas + vigilante de despliegue) repetian la
# ronda completa cada pocos segundos: conexion a BD, tres clientes Redis
# nuevos (ping, colas, latidos), HTTP a Qdrant y al bridge LLM, HEAD
# autenticado a Garage y escaneo de pesos de embeddings, todo en hilos
# compitiendo por el GIL con el trafico real. Con el backend saturado de
# CPU eso producia TimeoutError en sondas baratas (queues, un GET a Redis
# sano) y 503 intermitentes al healthcheck: la sonda empeoraba la caida
# que media. El resultado (tambien el fallo: martillear a un motor que se
# recupera no lo ayuda, mismo criterio que la cache del frontend) se
# sirve hasta 5 s; la verdad se retrasa como mucho ese TTL, igual que ya
# hacia la cache publica de 5 s del frontend.
_READY_INFLIGHT: "asyncio.Task[tuple[int, dict]] | None" = None
_READY_CACHE_TTL_SECONDS = 5.0
# (expira_en_monotonic, codigo HTTP, cuerpo) de la ultima ronda completada.
_READY_CACHE: "tuple[float, int, dict] | None" = None


def _reset_ready_cache_for_tests() -> None:
    """Solo para tests: cada caso parte sin ronda cacheada ni en vuelo."""
    global _READY_INFLIGHT, _READY_CACHE
    _READY_INFLIGHT = None
    _READY_CACHE = None


@app.get("/health/ready", response_model=HealthReadyOut, responses={503: {"model": HealthReadyOut}})
async def health_ready():
    """Readiness concurrente: la BD es la única dependencia hard-required local.

    Redis, Qdrant y el almacenamiento de objetos se sondean simultáneamente,
    con un timeout de un segundo. Una dependencia caída se informa en la
    respuesta, pero no mantiene bloqueada la ruta ni convierte un backend
    SQLite sano en 503. El pool de BD también se sondea: un SELECT 1 sano no
    dice si el pool tiene capacidad (A11: pool retenido 278 s con readiness
    en 200); con presión de pool el estado pasa a ``degraded`` pero el código
    sigue en 200 — la presión es transitoria y se autocompone, y un 503 aquí
    marcaría el contenedor como unhealthy (el healthcheck Docker es este
    endpoint) y pararía los despliegues que esperan a healthy.

    El ``status`` agregado es honesto (A14): ``ready`` solo si TODOS los
    checks están ``ok``. Antes una dependencia opcional caída (p. ej.
    object_storage con error, medido en producción el 12-dic-2026) dejaba
    ``status: ready`` y un monitor externo que solo mirase el campo
    agregado —o alertase sobre él— no veía la caída. El código HTTP no
    cambia: 503 solo si fallan BD o LLM (hard-required); con una opcional
    caída es 200 + ``degraded``, así el healthcheck Docker (que mira el
    código) no marca el contenedor unhealthy por una dependencia opcional.

    El check ``embeddings`` (r33) aplica la misma regla a los modelos
    fastembed de los carriles RAG encendidos: sin pesos en cache (o con
    el fallo de carga ya cacheado) el estado es ``degraded`` declarado,
    nunca ``ready`` falso ni 503 — la app sirve sin RAG y el arreglo es
    de ops (poblar la cache), no un reinicio a ciegas.
    """
    global _READY_INFLIGHT, _READY_CACHE
    cached = _READY_CACHE
    if cached is not None and time.monotonic() < cached[0]:
        # Copia superficial: el llamante no debe mutar la ronda cacheada.
        return JSONResponse(status_code=cached[1], content=dict(cached[2]))
    task = _READY_INFLIGHT
    if task is None or task.done() or task.get_loop() is not asyncio.get_running_loop():
        task = asyncio.ensure_future(_health_ready_once())
        _READY_INFLIGHT = task
    try:
        status_code, content = await asyncio.shield(task)
    finally:
        if _READY_INFLIGHT is task and task.done():
            _READY_INFLIGHT = None
    # Solo se cachea una ronda completada; si _health_ready_once lanzara
    # (las sondas capturan sus errores; seria get_settings), la excepcion
    # ya salio por el await y la siguiente llamada vuelve a sondear.
    _READY_CACHE = (time.monotonic() + _READY_CACHE_TTL_SECONDS, status_code, content)
    return JSONResponse(status_code=status_code, content=dict(content))


async def _health_ready_once() -> tuple[int, dict]:
    """Una ronda de sondas de readiness: (codigo HTTP, cuerpo)."""
    settings = get_settings()
    # La BD va a un executor propio: es la unica que puede tirar el 503, y no
    # puede quedarse sin hilo por culpa de las opcionales.
    results = await asyncio.gather(
        _run_health_probe("database", _probe_database, settings, _HEALTH_REQUIRED_EXECUTOR),
        *(
            _run_health_probe(name, probe, settings)
            for name, probe in (
                ("redis", _probe_redis),
                ("qdrant", _probe_qdrant),
                ("object_storage", _probe_minio),
                ("pool", _probe_pool),
                ("queues", _probe_queues),
                ("embeddings", _probe_embeddings),
                ("scheduler", _probe_scheduler),
                ("schema", _probe_schema),
            )
        ),
        _run_health_probe("llm", _probe_llm, settings, _HEALTH_LLM_EXECUTOR),
    )
    checks = dict(results)

    # La BD y una configuración LLM sana son hard-required: sin cerebro no hay
    # producto. Redis, Qdrant y el almacenamiento de objetos se reportan sin
    # convertir una caída opcional en un 503 ni alargar la ruta.
    # degraded:quota no tira 503: la IA en pausa degrada el producto, pero
    # el motor sigue sirviendo y el healthcheck de Docker no debe marcar
    # el contenedor unhealthy por una cuota que se renueva sola.
    llm_value = checks.get("llm") or ""
    # Timeout de la sonda de BD != BD caida: el deadline es 1 s y bajo
    # saturacion CPU del host (18-dic-2026: load 14,75 en 4 vCPU por los
    # workers de embeddings, Postgres sano 67/200 sin locks) el hilo de
    # la sonda no llega a tiempo y readiness tiraba 503 -> backend-status
    # publicaba `down` (motor caido) con el motor sirviendo. Un timeout
    # degrada (status degraded, check visible) sin tirar el codigo: el
    # healthcheck Docker no marca unhealthy ni el monitor lee caida por
    # una sonda lenta. Un error real de conexion (OperationalError y
    # demas) sigue siendo hard-required 503.
    database_value = checks.get("database") or ""
    ready = database_value in ("ok", "error:TimeoutError") and (
        llm_value == "ok" or llm_value.startswith("degraded:")
    )
    # Estado agregado honesto (A14): cualquier check que no esté ok
    # (presión de pool u opcional caída) degrada el status, sin tirar 503
    # si las hard-required responden (ver docstring).
    all_ok = all(value == "ok" for value in checks.values())

    from app.api.routes.health import _git_version

    return 200 if ready else 503, {
        "status": "ready" if ready and all_ok else "degraded",
        "checks": checks,
        "version": _git_version(),
    }
