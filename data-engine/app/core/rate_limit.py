"""Post-signature rate limiting by real client IP + verified principal.

This is intentionally a dependency (not global middleware): it runs after
``get_research_principal`` has verified the HMAC identity, so the limiting key
is built from the *verified* tenant/user plus the socket client IP — never
from spoofable request headers.

The window is a true sliding window (Redis ZSET of hit timestamps; a local
timestamp deque as fallback) so a burst cannot straddle a minute boundary and
double the effective rate. In production the counter never degrades to the
process-local store — except for safe reads: a GET/HEAD on a non-expensive
path degrades to the per-process counter (still a bound, just per worker
instead of global) and logs ``rate_limit_degraded_local``, so a Redis
outage degrades reads instead of turning every one into a 503. Writes and
expensive reads (LLM calls, external fan-out, refreshes) keep failing
closed with 503: without Redis there is no global counter to protect a
shared quota or a state change.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
import os
import re
import threading
import time
import uuid
from collections import deque

from fastapi import Depends, HTTPException, Request, Response

from app.core.auth import ResearchPrincipal, get_research_principal, sign_research_identity
from app.core.config import get_settings
from app.core.errors import exc_summary, ticker_from_path

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60

EXPENSIVE_PATH_MARKERS = (
    "/chat",
    "/extract-kpis",
    "/long-term-model/generate",
    "/thesis/generate",
    "/snapshot/refresh",
)

# Rutas que llaman a un LLM (o a un servicio externo caro) en la propia
# peticion, por final exacto de la ruta. Sin ellas caian en el tier estandar
# (300/min) y un solo usuario podia agotar la cuota compartida del proveedor.
# Las traducciones de titulares quedan fuera a proposito: la UI las pide solas
# por cada titular visible, van al proveedor gratuito y se cachean.
EXPENSIVE_PATH_SUFFIXES = (
    "/second-order",
    "/inferred-inputs/llm",
    "/infer-inputs",
    "/discoveries/run",
    "/llm-proposals",
    "/paper-trading/feed",
    "/propicks/review",
    "/debate",
    "/research/assistant",
    "/extract-principles",
    "/knowledge/documents/upload",
    "/settings/llm/test",
    # Traduce la pregunta con el LLM (y calcula embeddings) en cada consulta.
    "/knowledge-rag/query",
    # Agentes LLM del SOTP (encola sotp_agents_job).
    "/sotp/generate",
    # Fan-out a proveedores externos en la propia peticion, sin cooldown:
    # refresh/fmp hace 5-6 llamadas a un plan free de 250 llamadas/DIA
    # compartidas por todos los tenants (ver FMPClient); refresh-market barre
    # el universo completo del tenant contra el proveedor de precios;
    # managers/sync cruza gestores x periodos 13F de la SEC; verify-identity
    # repite la doble comprobacion SEC+Finnhub en cada llamada; dispatch
    # envia correo/Telegram por POST.
    "/refresh/fmp",
    "/refresh/sec",
    "/refresh/yahoo-fundamentals",
    "/refresh/wacc",
    "/refresh-quotes",
    "/refresh-market",
    "/managers/sync",
    "/schedule-13dg/sync",
    "/verify-identity",
    "/dispatch",
)

_COMMUNITY_PROCESSING_PATH = re.compile(
    r"/api/community-theses/(?:upload|[0-9]+/(?:version|fork|adopt|sync|corrections/check))"
)

EXEMPT_PATHS = {"/", "/health", "/health/live", "/health/ready"}

# Lecturas de montaje de /alerts (bandeja, campana, reglas, canales):
# cubo propio como el de mercado. Compartían el estándar (300/min) con
# toda la navegación previa y la primera carga de /alerts recibía 429
# «Demasiadas peticiones» con el badge en blanco aunque ella solo pide
# unas pocas lecturas (auditoría 2026-12-16 12:08); tras 60 s el badge
# volvía coherente. Solo GET/HEAD exactos: mutaciones y análisis siguen
# en su tier, y el cubo propio sigue acotado (120/min por defecto).
# Las tres últimas son los paneles Briefings y Canales, que montan con
# la página (SessionBriefingsToggle, EmailNotifications,
# PushNotifications vía lib/actions/{session-briefings,email-alerts,
# push}.actions.ts): al quedar fuera en #10054 seguían en el estándar
# compartido y eran justo los paneles que salían en error con botón
# Reintentar en la primera carga.
ALERT_READ_PATHS = frozenset({
    "/api/alerts",
    "/api/alerts/inbox",
    "/api/alerts/open-count",
    "/api/alerts/rules",
    "/api/alerts/telegram-status",
    "/api/alerts/telegram-subscriptions",
    "/api/alerts/backlog/summary",
    "/api/alerts/session-briefings",
    "/api/alerts/email-preferences",
    "/api/alerts/push/status",
})


def is_exempt_path(path: str) -> bool:
    """Health/readiness probes are never rate limited.

    Exact matches plus any ``/health*`` prefix, with or without the
    ``/api`` mount prefix (``/api/health``, ``/api/health/live``, ...).
    """
    if path in EXEMPT_PATHS:
        return True
    if path == "/api/health" or path.startswith("/api/health/"):
        return True
    stripped = path[len("/api") :] if path.startswith("/api/") else path
    return stripped == "/health" or stripped.startswith("/health/")

_local_hits: dict[str, deque[float]] = {}
# The process-local store is shared by ASGI loops in different threads.
# Both guarded sections are synchronous and contain no await.
_local_lock = threading.Lock()


class RateLimitBackendUnavailable(RuntimeError):
    """Redis is down and production must not degrade to a local counter."""


def _local_worker_divisor() -> int:
    """Procesos uvicorn que cuentan por separado en el degrade local.

    Sin Redis, cada worker lleva su propio contador y el limite efectivo se
    multiplica por los procesos (con UVICORN_WORKERS=2, el doble de lo
    configurado). docker-entrypoint.sh exporta UVICORN_WORKERS con el mismo
    valor que pasa a --workers; sin la variable (desarrollo) el divisor es 1
    y el comportamiento no cambia.
    """
    try:
        return max(1, int(os.environ.get("UVICORN_WORKERS", "1") or "1"))
    except ValueError:
        return 1


def _now() -> float:
    return time.time()


def _tier_for(path: str, method: str | None = None) -> str:
    """Tier del bucket: expensive y market cuentan aparte del estandar para
    que las rafagas de lecturas de mercado (una llamada por ticker) no
    estrangulen el resto de la navegacion, ni al reves."""
    if method == "POST" and _COMMUNITY_PROCESSING_PATH.fullmatch(path.rstrip("/")):
        return "community_processing"
    if any(marker in path for marker in EXPENSIVE_PATH_MARKERS):
        return "expensive"
    if path.rstrip("/").endswith(EXPENSIVE_PATH_SUFFIXES):
        return "expensive"
    # Ejecutar un workflow puede lanzar equipos de agentes LLM
    # (ExpertTeamThesisWorkflow, GenerateThesisWorkflow, ...).
    if "/workflows/" in path and path.rstrip("/").endswith("/run"):
        return "expensive"
    if method in {"GET", "HEAD"} and path.rstrip("/") in ALERT_READ_PATHS:
        return "alerts_read"
    if path.startswith("/api/market/"):
        return "market"
    return "standard"


def is_news_translation_path(path: str) -> bool:
    """Rutas de traduccion de noticias: LLM gratuito compartido, una llamada por
    titular visible. No son "expensive" (20/min rompería la UI); solo cuentan en
    un tope diario propio para cuentas nuevas."""
    p = path.rstrip("/")
    return p == "/api/news/translate-headline" or (
        p.startswith("/api/news/")
        and (p.endswith("/translation") or p.endswith("/translation/summary"))
    )


def _limit_for(settings, path: str, method: str | None = None) -> int:
    tier = _tier_for(path, method)
    if tier in {"expensive", "community_processing"}:
        limit = settings.rate_limit_expensive_requests_per_minute
    elif tier == "alerts_read":
        limit = getattr(settings, "rate_limit_alerts_requests_per_minute", 120)
    elif tier == "market":
        limit = getattr(
            settings, "rate_limit_market_requests_per_minute", 900
        )
    else:
        limit = settings.rate_limit_requests_per_minute
    if settings.is_local_environment:
        limit = max(limit, settings.rate_limit_local_request_floor)
    return limit


def _rate_limit_identity(
    principal: ResearchPrincipal | None, request: Request
) -> str:
    """Identity = verified principal + real client IP (socket peer)."""
    client_ip = request.client.host if request.client else "unknown"
    if principal is not None:
        who = f"{principal.tenant_external_id}:{principal.user_id}"
    else:
        who = "anonymous"
    return f"{who}@{client_ip}"


async def _record_hit(
    key: str,
    *,
    window_seconds: int,
    use_redis: bool,
    redis_url: str,
    degrade_to_local: bool,
    log_label: str | None = None,
    retain_first: int | None = None,
) -> tuple[int, int, bool]:
    """Record one hit and return ``(hits_in_window, retry_after_seconds, degraded)``.

    ``degraded`` es True cuando el store global no respondio y el hit se
    conto en el deque local del proceso: ahi el limite efectivo se divide
    entre los workers (_local_worker_divisor) para que el agregado no se
    multiplique. ``retain_first`` reports the attempted count but retains
    only the accepted hits, so a denied retry cannot extend the window:
    sin esto, un cliente que reintenta durante el 429 (la UI reintenta
    sola) renueva su propio bloqueo y no se recupera nunca hasta parar
    60 s seguidos (17-dic-2026: 364 respuestas 429 en ~15 min de retest,
    un tercio del trafico, con la ficha reintentando en bucle). El
    limitador de fallos de auth NO lo usa: ahi el reintento denegado si
    debe seguir contando contra el atacante.
    """
    now = _now()
    if use_redis:
        try:
            from app.core.redis_client import short_async_redis

            member = f"{now:.6f}:{uuid.uuid4().hex}"
            async with short_async_redis(redis_url) as client, client.pipeline(transaction=True) as pipe:
                pipe.zremrangebyscore(key, "-inf", now - window_seconds)
                pipe.zadd(key, {member: now})
                pipe.zcard(key)
                pipe.expire(key, window_seconds + 5)
                pipe.zrange(key, 0, 0, withscores=True)
                if retain_first is not None:
                    pipe.zremrangebyrank(key, retain_first, -1)
                _, _, count, _, oldest = (await pipe.execute())[:5]
            retry_after = _retry_after(
                oldest[0][1] if oldest else now, now, window_seconds
            )
            return int(count), retry_after, False
        except Exception as exc:  # noqa: BLE001
            if not degrade_to_local:
                # Production keeps counting or it is not a limit at all.
                raise RateLimitBackendUnavailable(
                    "rate-limit store unreachable"
                ) from exc
            # Degraded to the per-process counter: the limit still bounds
            # each worker, it is just no longer global. One warning per
            # degraded request, same cadence as the old 503 log, so an
            # outage stays visible in the app log (with method/path/tier
            # when the caller knows them; the key itself is a bare digest
            # and the log redaction would mask it).
            logger.warning(
                "rate_limit_degraded_local %scause=%s",
                f"{log_label} " if log_label else "",
                exc_summary(exc),
            )

    with _local_lock:
        hits = _local_hits.setdefault(key, deque())
        cutoff = now - window_seconds
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if retain_first is not None:
            # Mismo reparto que el limite efectivo degradado de los
            # llamantes: cada proceso retiene su cuota, no el total.
            retain = max(1, retain_first // _local_worker_divisor())
            if len(hits) >= retain:
                # Denegado: se informa el intento pero no se retiene, para
                # que reintentar no empuje la ventana (ver docstring).
                return len(hits) + 1, _retry_after(hits[0], now, window_seconds), True
        hits.append(now)
        return len(hits), _retry_after(hits[0], now, window_seconds), True


def _retry_after(oldest: float, now: float, window_seconds: int) -> int:
    return max(1, math.ceil(oldest + window_seconds - now))


async def enforce_rate_limit(
    request: Request,
    response: Response,
    principal: ResearchPrincipal | None = Depends(get_research_principal),
) -> None:
    settings = get_settings()
    if (
        not settings.rate_limit_enabled
        or is_exempt_path(request.url.path)
        or request.method == "OPTIONS"
    ):
        return

    tier = _tier_for(request.url.path, request.method)
    limit = _limit_for(settings, request.url.path, request.method)
    identity = _rate_limit_identity(principal, request)
    digest = hashlib.sha256(
        f"{identity}:{tier}".encode()
    ).hexdigest()
    key = f"cavaai:rate:{digest}"
    use_redis = not settings.is_local_environment
    # Fail-open acotado: solo lecturas seguras (GET/HEAD) de tier no
    # expensive degradan al contador local cuando Redis no responde; una
    # escritura o una lectura cara (LLM, fan-out externo, refresh) sigue
    # fallando cerrado con 503, porque sin Redis no hay contador global
    # que proteja la cuota compartida ni el cambio de estado.
    degrade_to_local = (not settings.is_production) or (
        request.method in {"GET", "HEAD"} and tier not in {"expensive", "community_processing"}
    )
    try:
        count, retry_after, degraded = await _record_hit(
            key,
            window_seconds=WINDOW_SECONDS,
            use_redis=use_redis,
            redis_url=settings.redis_url,
            degrade_to_local=degrade_to_local,
            log_label=(
                f"method={request.method} path={request.url.path} "
                f"ticker={ticker_from_path(request.url.path) or '-'} tier={tier}"
            ),
            retain_first=limit,
        )
    except RateLimitBackendUnavailable as exc:
        # Sin este log el 503 solo existia en el access log (rafaga AMZN del
        # 30-oct, dos veces, sin rastro en los logs de la app).
        logger.warning(
            "rate_limit_backend_unavailable method=%s path=%s ticker=%s tier=%s cause=%s",
            request.method,
            request.url.path,
            ticker_from_path(request.url.path) or "-",
            tier,
            exc_summary(exc),
        )
        raise HTTPException(
            status_code=503, detail="Rate limit backend unavailable"
        ) from exc

    effective_limit = max(1, limit // _local_worker_divisor()) if degraded else limit
    if count > effective_limit:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )
    response.headers["X-RateLimit-Limit"] = str(effective_limit)
    response.headers["X-RateLimit-Remaining"] = str(max(0, effective_limit - count))
    if (
        tier == "expensive"
        and settings.new_account_quota_enabled
        # Generar tesis ya tiene su propio cupo (2/dia), mas estricto.
        and "/thesis/generate" not in request.url.path
    ):
        from starlette.concurrency import run_in_threadpool

        from app.core.new_account_quota import reserve_new_account_llm_call

        await run_in_threadpool(reserve_new_account_llm_call, principal)
    elif settings.new_account_quota_enabled and is_news_translation_path(
        request.url.path
    ):
        from starlette.concurrency import run_in_threadpool

        from app.core.new_account_quota import reserve_new_account_llm_call

        await run_in_threadpool(
            lambda: reserve_new_account_llm_call(principal, translation=True)
        )


LLM_TEST_LIMIT_PER_MINUTE = 10


async def enforce_llm_test_rate_limit(
    request: Request,
    principal: ResearchPrincipal | None = Depends(get_research_principal),
) -> None:
    """Prueba de conexion LLM: 10/min por identidad (evita sondear a ciegas)."""
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return
    limit = LLM_TEST_LIMIT_PER_MINUTE
    if settings.is_local_environment:
        limit = max(limit, settings.rate_limit_local_request_floor)
    identity = _rate_limit_identity(principal, request)
    digest = hashlib.sha256(f"{identity}:llm-test".encode()).hexdigest()
    try:
        count, retry_after, degraded = await _record_hit(
            f"cavaai:rate:{digest}",
            window_seconds=WINDOW_SECONDS,
            use_redis=not settings.is_local_environment,
            redis_url=settings.redis_url,
            degrade_to_local=not settings.is_production,
            retain_first=limit,
        )
    except RateLimitBackendUnavailable as exc:
        logger.warning(
            "llm_test_rate_limit_backend_unavailable method=%s path=%s cause=%s",
            request.method,
            request.url.path,
            exc_summary(exc),
        )
        raise HTTPException(
            status_code=503, detail="Rate limit backend unavailable"
        ) from exc
    if degraded:
        limit = max(1, limit // _local_worker_divisor())
    if count > limit:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )


PUBLIC_FEED_LIMIT_PER_MINUTE = 60


def public_client_ip(request: Request, settings) -> str:
    """IP real para los limites por IP (feed publico, fallos de auth).

    X-Forwarded-For solo se mira si el peer es un proxy de la allowlist
    ``forwarded_allow_ips`` (_trusted_proxy_peer, la misma que arranca
    uvicorn con --forwarded-allow-ips): la ULTIMA entrada la anade ese proxy
    con la IP que ve; las anteriores las puede falsificar el cliente.
    Cualquier otro peer (publico, o privado fuera de la allowlist, como un
    cliente directo en la red interna) cuenta por su propia IP y no puede
    rotar su cubo falsificando la cabecera. Cuando uvicorn --proxy-headers
    ya sustituyo scope["client"] por la IP real, ese peer publico cae aqui y
    se usa tal cual.
    """
    import ipaddress

    peer = request.client.host if request.client else "unknown"
    if not _trusted_proxy_peer(peer, settings):
        return peer
    forwarded = request.headers.get("x-forwarded-for", "")
    last = forwarded.split(",")[-1].strip() if forwarded else ""
    try:
        return str(ipaddress.ip_address(last))
    except ValueError:
        return peer


async def record_mcp_hit(bucket: str, *, redis_url: str, limit: int) -> tuple[int, int]:
    """Presupuesto MCP compartido en producción, separado de la API v1."""
    digest = hashlib.sha256(f"mcp:{bucket}".encode()).hexdigest()
    count, retry_after, _degraded = await _record_hit(
        f"cavaai:rate:{digest}",
        window_seconds=WINDOW_SECONDS,
        use_redis=True,
        redis_url=redis_url,
        degrade_to_local=False,
        retain_first=limit,
    )
    return count, retry_after


async def record_public_api_hit(
    bucket: str, *, limit: int | None = None
) -> tuple[int, int, bool]:
    """Un hit de la API publica v1 en su cubo (clave o IP): (cuenta, retry, degraded).

    Misma ventana deslizante Redis/local y mismo fail-closed en produccion
    que el limite principal; el llamante decide el limite y el 429 con el
    envoltorio de error publico, y aplica el divisor por workers cuando
    ``degraded`` es True (contador local por proceso). Sin limite activado no
    cuenta y degraded es False.

    ``limit`` se pasa como ``retain_first`` igual que en el limite principal,
    el MCP y los cubos publicos por IP: era el unico limitador sin el, asi
    que un cliente de la v1 que reintentaba durante su 429 retenia cada
    intento denegado y la ventana deslizante nunca se vaciaba hasta parar
    60 s seguidos (el mismo 429 autorrenovable del 17-dic-2026).
    """
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return 0, WINDOW_SECONDS, False
    digest = hashlib.sha256(f"public-api:{bucket}".encode()).hexdigest()
    return await _record_hit(
        f"cavaai:rate:{digest}",
        window_seconds=WINDOW_SECONDS,
        use_redis=not settings.is_local_environment,
        redis_url=settings.redis_url,
        degrade_to_local=not settings.is_production,
        log_label="public-api",
        retain_first=limit,
    )


async def enforce_public_ip_rate_limit(request: Request) -> None:
    """Limite por IP para rutas publicas sin identidad (feed ICS).

    Cubo "public-feed", PUBLIC_FEED_LIMIT_PER_MINUTE.
    """
    await _enforce_ip_bucket(request, "public-feed", PUBLIC_FEED_LIMIT_PER_MINUTE)


async def enforce_public_thesis_rate_limit(request: Request) -> None:
    """Limite por IP de la tesis publica, en cubo propio.

    Antes compartia el cubo "public-feed" con el feed ICS: un cliente de
    calendario agresivo (o muchas visitas a un enlace compartido desde una
    misma IP) agotaba el presupuesto del otro servicio. Mismo limite,
    cubos separados.
    """
    await _enforce_ip_bucket(request, "public-thesis", PUBLIC_FEED_LIMIT_PER_MINUTE)


async def enforce_public_community_rate_limit(request: Request) -> None:
    """Limite por IP de los conteos publicos de comunidad, en cubo propio.

    La pagina /comunidad-de-tesis los pide en cada visita sin sesion: no
    debe agotar el presupuesto de los enlaces compartidos ni al reves.
    """
    await _enforce_ip_bucket(request, "public-community", PUBLIC_FEED_LIMIT_PER_MINUTE)


DIAGNOSTICS_LIMIT_PER_MINUTE = 10


async def enforce_diagnostics_rate_limit(request: Request) -> None:
    """Cubo propio por IP para el diagnostico de memoria: no agota el del ICS."""
    await _enforce_ip_bucket(request, "memory-diagnostics", DIAGNOSTICS_LIMIT_PER_MINUTE)


async def _enforce_ip_bucket(request: Request, bucket: str, limit: int) -> None:
    """Limite por IP con cubo nombrado.

    La IP sale de public_client_ip (peer del socket; XFF solo de un proxy
    de la allowlist forwarded_allow_ips). En produccion falla cerrado (503)
    si Redis no responde, como el limite principal.
    """
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return
    client_ip = public_client_ip(request, settings)
    digest = hashlib.sha256(f"{bucket}:{client_ip}".encode()).hexdigest()
    try:
        count, retry_after, degraded = await _record_hit(
            f"cavaai:rate:{digest}",
            window_seconds=WINDOW_SECONDS,
            use_redis=not settings.is_local_environment,
            redis_url=settings.redis_url,
            degrade_to_local=not settings.is_production,
            retain_first=limit,
        )
    except RateLimitBackendUnavailable as exc:
        logger.warning(
            "public_feed_rate_limit_backend_unavailable method=%s path=%s client=%s cause=%s",
            request.method,
            request.url.path,
            client_ip,
            exc_summary(exc),
        )
        raise HTTPException(status_code=503, detail="Rate limit backend unavailable") from exc
    if degraded:
        limit = max(1, limit // _local_worker_divisor())
    if count > limit:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )


# --- Limite previo a la auth: peticiones que acaban en 401 -----------------
# enforce_rate_limit depende de get_research_principal, asi que un 401 se
# lanza ANTES de contar nada: un cliente sin credenciales podia martillear la
# API sin limite. Este middleware cuenta por IP solo las respuestas 401 y
# corta con 429 cuando una IP supera AUTH_FAILURE_LIMIT en la ventana.
#
# La IP NO es el peer crudo del socket: detras de Caddy ese peer es siempre
# la IP privada del proxy, asi que TODO el trafico compartia un unico cubo y
# 30 respuestas 401 en un minuto en toda la instalacion (sesiones caducadas
# de cualquier usuario, sondas, bots) dejaban en 429 a todo el trafico no
# firmado durante la ventana. Pero tampoco se acepta X-Forwarded-For de
# cualquier peer privado: un cliente directo en la red interna podria rotar
# la cabecera y saltarse su cubo. Solo un proxy de la allowlist
# ``forwarded_allow_ips`` (la misma que arranca uvicorn con
# --forwarded-allow-ips en Dockerfile.prod) puede aportar la IP real por
# XFF; cualquier otro peer cuenta por su propia IP. Cuando uvicorn ya aplica
# --proxy-headers, scope["client"] llega sustituido por la IP real y el peer
# publico resultante tampoco mira la cabecera.

AUTH_FAILURE_LIMIT = 30


def _trusted_proxy_peer(peer: str, settings) -> bool:
    """True si el peer es un proxy de confianza cuya X-Forwarded-For se acepta.

    Misma allowlist que el ``--forwarded-allow-ips`` de uvicorn
    (``FORWARDED_ALLOW_IPS``, por defecto 172.16.0.0/12): solo un proxy de
    esa lista puede haber anadido la ultima entrada de XFF. Con cualquier
    otro peer la cabecera la controla el cliente y no se mira.
    """
    import ipaddress

    try:
        peer_ip = ipaddress.ip_address(peer)
    except ValueError:
        return False
    for raw in str(getattr(settings, "forwarded_allow_ips", "") or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            if "/" in raw:
                if peer_ip in ipaddress.ip_network(raw, strict=False):
                    return True
            elif peer_ip == ipaddress.ip_address(raw):
                return True
        except ValueError:
            continue
    return False


async def _count_hits(key: str, *, use_redis: bool, redis_url: str) -> int:
    now = _now()
    if use_redis:
        from app.core.redis_client import short_async_redis

        async with short_async_redis(redis_url) as client:
            return int(await client.zcount(key, now - WINDOW_SECONDS, "+inf"))
    with _local_lock:
        hits = _local_hits.get(key)
        if not hits:
            return 0
        cutoff = now - WINDOW_SECONDS
        return sum(1 for h in hits if h > cutoff)


_SIGNATURE_RE_HEX = frozenset("0123456789abcdef")


def _carries_valid_signature(scope, settings) -> bool:
    """True si la peticion trae una firma HMAC valida del puente de identidad.

    En produccion TODO el trafico legitimo llega desde el servidor Next (las
    IP de salida de Vercel), asi que el contador de 401 por IP es compartido
    por todos los usuarios: 30 respuestas 401 en un minuto desde esa IP (de
    cualquiera que comparta la salida, o de peticiones caducadas) dejaban a
    TODOS los usuarios en 429 durante la ventana. Una firma valida demuestra
    que quien llama tiene el secreto, asi que no se corta aunque la IP este
    por encima del limite. Aqui no se lee el body ni se consume el nonce:
    get_research_principal sigue haciendo la verificacion completa despues.
    """
    secret = getattr(settings, "research_auth_secret", None)
    if not secret:
        return False
    headers: dict[str, str] = {}
    for raw_name, raw_value in scope.get("headers") or []:
        name = raw_name.decode("latin-1").lower()
        if name.startswith("x-cavaai-"):
            headers[name] = raw_value.decode("latin-1")
    user = headers.get("x-cavaai-user", "")
    tenant = headers.get("x-cavaai-tenant", "")
    timestamp = headers.get("x-cavaai-timestamp", "")
    signature = headers.get("x-cavaai-signature", "")
    if not (user.strip() and tenant.strip() and timestamp and signature):
        return False
    if len(signature) != 64 or not set(signature) <= _SIGNATURE_RE_HEX:
        return False
    try:
        issued_at = int(timestamp)
    except ValueError:
        return False
    now = int(_now())
    max_age = int(getattr(settings, "research_auth_max_age_seconds", 300))
    if issued_at > now or now - issued_at > max_age:
        return False
    bound = tuple(
        headers.get(f"x-cavaai-{part}")
        for part in ("nonce", "method", "path", "body-hash")
    )
    if any(part is not None for part in bound):
        if any(part is None for part in bound):
            return False
        nonce, method, path, body_hash = bound
        if (method or "").upper() != str(scope.get("method") or "").upper():
            return False
        if path != str(scope.get("path") or ""):
            return False
    else:
        nonce = method = path = body_hash = None
    expected = sign_research_identity(
        secret,
        tenant_id=tenant,
        user_id=user,
        timestamp=timestamp,
        nonce=nonce,
        method=method,
        path=path,
        body_hash=body_hash,
    )
    return hmac.compare_digest(expected, signature)


class AuthFailureLimitMiddleware:
    def __init__(self, app, limit: int = AUTH_FAILURE_LIMIT):
        self.app = app
        self.limit = limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        settings = get_settings()
        path = str(scope.get("path") or "")
        # Public v1 and MCP authenticate by API key and enforce their own
        # pre-auth IP quota and post-auth key quota (BPS-08). The
        # signed-session bucket must neither count nor preempt these
        # requests before that policy runs: 30 unrelated 401s from a shared
        # egress IP must not lock out a valid API/MCP key.
        if (not settings.rate_limit_enabled or is_exempt_path(path)
                or path.startswith("/api/v1/") or path == "/api/mcp"
                or scope.get("method") == "OPTIONS"):
            await self.app(scope, receive, send)
            return
        # Misma resolucion en ambos limites por IP: XFF solo de un proxy
        # de la allowlist forwarded_allow_ips; si uvicorn --proxy-headers ya
        # sustituyo scope["client"] por la IP real, ese peer publico se usa
        # tal cual y la cabecera se ignora.
        ip = public_client_ip(Request(scope), settings)
        key = "cavaai:authfail:" + hashlib.sha256(ip.encode()).hexdigest()
        use_redis = not settings.is_local_environment
        if not _carries_valid_signature(scope, settings):
            try:
                failures = await _count_hits(key, use_redis=use_redis, redis_url=settings.redis_url)
            except Exception:  # noqa: BLE001 - el limite principal ya falla cerrado en prod
                failures = 0
            if failures >= self.limit:
                from starlette.responses import JSONResponse

                response = JSONResponse(
                    {"detail": "Too many failed authentication attempts"},
                    status_code=429,
                    headers={"Retry-After": str(WINDOW_SECONDS)},
                )
                await response(scope, receive, send)
                return

        status_holder: dict[str, int] = {}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
            await send(message)

        await self.app(scope, receive, send_wrapper)
        if status_holder.get("status") == 401:
            try:
                await _record_hit(
                    key,
                    window_seconds=WINDOW_SECONDS,
                    use_redis=use_redis,
                    redis_url=settings.redis_url,
                    degrade_to_local=True,
                )
            except Exception:  # noqa: BLE001
                logger.warning("auth_failure_hit_not_recorded", exc_info=True)
