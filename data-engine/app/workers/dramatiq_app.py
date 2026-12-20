from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
from urllib.parse import urlparse

import dramatiq
from dramatiq.middleware import CurrentMessage

from app.core.config import get_settings
from app.core.errors import redact_secrets
from app.workers.bounded_broker import BoundedRedisBroker, QueueCapacityError, max_pending
from app.workers.error_events_middleware import ErrorEventsMiddleware
from app.workers.sec_batch import ACTOR_TIME_LIMIT_MS, BATCH_SIZE, SecBatch, bounded_poll
from app.workers.task_trace import TaskTraceMiddleware, silence_unstored_result_warnings
from app.workers.tenant_llm_middleware import TenantLLMSettingsMiddleware

logger = logging.getLogger(__name__)

settings = get_settings()
broker = BoundedRedisBroker(url=settings.redis_url)
broker.add_middleware(TaskTraceMiddleware())
silence_unstored_result_warnings()
broker.add_middleware(TenantLLMSettingsMiddleware())
broker.add_middleware(CurrentMessage())
broker.add_middleware(ErrorEventsMiddleware())
dramatiq.set_broker(broker)


def _failure(actor: str, exc: Exception, **context: Any) -> dict[str, Any]:
    return {
        "status": "error",
        "actor": actor,
        "error": {
            "type": type(exc).__name__,
            "message": str(exc),
            "context": context,
        },
    }


def _is_transient(exc: Exception) -> bool:
    """True when the failure is worth retrying via Dramatiq.

    Transient: connection/timeout problems against Postgres, Redis or
    upstream HTTP APIs, and retryable HTTP statuses (429, 5xx).
    Permanent: validation, not-found, bad payloads — retrying those would
    just burn the retry budget and delay the failure signal.
    """
    import httpx
    import redis.exceptions as redis_exc
    from sqlalchemy import exc as sa_exc

    from app.llm.errors import ProviderHTTPError, ProviderTransportError

    # Errores de la cadena LLM: el transporte (timeout, corte) siempre es
    # transitorio — los proveedores gratuitos tienen ventanas de saturacion —
    # y el HTTP solo cuando es 429/5xx (un 4xx de auth o cuota no mejora
    # reintentando). Sin esto, un solo timeout dejaba la extraccion de
    # principios «fallida» para siempre con max_retries=2 sin usar.
    if isinstance(exc, ProviderTransportError):
        return True
    if isinstance(exc, ProviderHTTPError):
        return exc.status_code == 429 or exc.status_code >= 500

    transient_types = (
        ConnectionError,
        TimeoutError,
        sa_exc.OperationalError,
        sa_exc.TimeoutError,
        redis_exc.RedisError,
        httpx.TimeoutException,
        httpx.TransportError,
    )
    if isinstance(exc, transient_types):
        return True
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if not isinstance(status, int):
        # Los connectors envuelven el error de httpx en un RuntimeError con el
        # status dentro del mensaje ("SEC EDGAR request failed (503 ...)",
        # "SEC fetch failed: <httpx error>"), asi que la comprobacion por
        # atributo nunca veía el 429 ni el 5xx y clasificaba como permanente
        # justo lo que Dramatiq deberia reintentar. max_retries quedaba muerto
        # para los unicos fallos para los que existe.
        status = _status_from_message(str(exc))
    if status == 403 and _is_sec_failure(exc):
        # F359: 403 de la SEC evidencia bloqueo de IP (OCI): permanente, sin
        # reintento - reintentar enveneno la cola default (5276 mensajes).
        return False
    if status == 429 and _is_sec_failure(exc):
        # F359: 429 de la SEC es rate limit y PUEDE ser temporal (Retry-After;
        # el backoff del actor ya espacia los reintentos). Se reintenta de
        # forma acotada hasta que salta el circuit breaker por origen.
        # Degradacion documentada: con la IP de OCI bloqueada, la ingesta SEC
        # pasa a fallo permanente tras la racha en vez de reintentar en bucle
        # eterno, y se auto-recupera tras el cooldown si la SEC levanta el
        # bloqueo.
        return _sec_rate_limit_allows_retry()
    return status is not None and (status == 429 or status >= 500)


# Circuit breaker por origen para el 429 de la SEC (F359): una racha de
# _SEC_429_STREAK_LIMIT 429s dentro de _SEC_429_WINDOW_S abre el breaker
# durante _SEC_429_COOLDOWN_S; abierto, los 429 SEC clasifican permanentes.
_SEC_429_WINDOW_S = 600.0
_SEC_429_STREAK_LIMIT = 5
_SEC_429_COOLDOWN_S = 3600.0
# Estado del breaker en Redis (no en memoria del proceso): el contador es
# atomico (INCR) y lo comparten TODOS los procesos que clasifican fallos SEC
# (worker, worker-thesis, worker-kpis, backend), asi que "por origen" es un
# freno global y no por proceso. Carrera benigna documentada: dos hilos pueden
# cruzar el umbral a la vez; ambos hacen SET de la misma clave de apertura
# (idempotente) y como mucho pasa un reintento extra, acotado por max_retries.
_SEC_BREAKER_STREAK_KEY = "sec_breaker:429_streak"
_SEC_BREAKER_OPEN_KEY = "sec_breaker:open"


def _sec_rate_limit_allows_retry(client=None) -> bool:
    """429 SEC acotado: reintenta salvo breaker abierto o racha que lo abre.

    Si Redis no responde se fail-open (transitorio): el broker de dramatiq es
    el propio Redis, asi que con Redis caido no se estan consumiendo mensajes
    de todas formas, y el reintento queda acotado por max_retries del actor.
    """
    try:
        r = client if client is not None else _redis_client()
        if r is None:
            return True
        if r.get(_SEC_BREAKER_OPEN_KEY):
            return False
        streak = r.incr(_SEC_BREAKER_STREAK_KEY)
        if streak == 1:
            r.expire(_SEC_BREAKER_STREAK_KEY, int(_SEC_429_WINDOW_S))
        if streak >= _SEC_429_STREAK_LIMIT:
            r.set(_SEC_BREAKER_OPEN_KEY, "1", ex=int(_SEC_429_COOLDOWN_S))
            r.delete(_SEC_BREAKER_STREAK_KEY)
            return False
        return True
    except Exception:
        return True


_STATUS_IN_TEXT = re.compile(r"\b(4\d\d|5\d\d)\b")
_FOR_URL = re.compile(r"for url '(https?://[^']+)'")


def _is_sec_failure(exc: BaseException) -> bool:
    """True si el fallo se atribuye estructuralmente a un host real de sec.gov.

    Atribucion, en orden: (1) errores httpx: host de la request real
    (exc.request.url o exc.response.request.url), sin parsear texto;
    (2) cadena __cause__/__context__ (los connectors envuelven con
    `raise RuntimeError(...) from e`); (3) fallback: el formato propio de
    httpx "for url '<url>'" dentro del mensaje. Un error de otro proveedor
    que solo mencione una URL de la SEC en texto libre NO alimenta el
    breaker, y un lookalike (sec.gov.evil.com, notsec.gov) tampoco.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        request = getattr(current, "request", None)
        if request is None:
            response = getattr(current, "response", None)
            request = getattr(response, "request", None) if response is not None else None
        if request is not None:
            try:
                host = request.url.host or ""
            except Exception:
                host = ""
            return host == "sec.gov" or host.endswith(".sec.gov")
        match = _FOR_URL.search(str(current))
        if match:
            host = urlparse(match.group(1)).hostname or ""
            return host == "sec.gov" or host.endswith(".sec.gov")
        current = current.__cause__ or current.__context__
    return False


def _status_from_message(text: str) -> int | None:
    """Extrae un status HTTP del texto de una excepcion envuelta.

    Cubre las tres formas en que los connectors dejan el codigo: entre
    parentesis ("request failed (503 Service Unavailable)"), detras de
    "status" ("status 502") y entrecomillado como lo formatea httpx
    ("Client error '429 Too Many Requests'"). No acepta cualquier numero:
    un anio, un id o un importe no son un codigo de estado.
    """
    patterns = (
        # "(503 Service Unavailable)" y "(500)" al final de la cadena
        r"\((\d{3})(?:\s|\)|$)",
        r"status(?:_code)?[= ]\s*(\d{3})\b",
        # httpx formatea "Client error '429 Too Many Requests' for url"
        r"['\"](\d{3})\s+[A-Z]",
        r"\bHTTP/[\d.]+\s+(\d{3})\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            candidate = int(match.group(1))
            if 400 <= candidate <= 599:
                return candidate
    return None


# Suelo de espera cuando GDELT no da ventana (0 o ausente): sin el, un
# Retry(delay=0) eludiria el min_backoff del actor y el lote podria buclear
# contra el 429. La regla es NUNCA reintentar antes de la ventana real.
GDELT_RETRY_FLOOR_SECONDS = 60.0
# Techo del crecimiento exponencial entre reintentos por 429 (la ventana del
# servidor, si es mayor, sigue mandando).
GDELT_RETRY_CAP_SECONDS = 30 * 60.0


# Disyuntor GDELT compartido entre procesos (scheduler y workers). Medido en
# prod (31-oct-2026, piloto): 429 por IP en rachas de 3-16 fallos seguidos y
# Retry de 225-309 s que queman los 2 hilos del carril gdelt en reencolados
# sin progreso (la IP esta limitada: reintentar a los 4 min no atraviesa).
# Al abrirse, los actores GDELT skippean al instante mientras dure el TTL y
# el fan-out del scheduler queda pausado de facto (una copia en vuelo con
# coalesced_send + skip inmediato). Fail-open: Redis caido no frena nada.
GDELT_CIRCUIT_TTL_SECONDS = 30 * 60
GDELT_CIRCUIT_THRESHOLD = 3
_GDELT_CIRCUIT_KEY = "gdelt:circuit:open"
_GDELT_CIRCUIT_STREAK_KEY = "gdelt:circuit:streak"
_GDELT_CIRCUIT_STREAK_TTL_SECONDS = 10 * 60


def _gdelt_circuit_open(client) -> bool:
    try:
        return client is not None and bool(client.exists(_GDELT_CIRCUIT_KEY))
    except Exception:  # noqa: BLE001 - sonda best-effort, fail-open
        return False


def _gdelt_circuit_trip(client) -> None:
    try:
        if client is not None:
            client.set(_GDELT_CIRCUIT_KEY, "1", ex=GDELT_CIRCUIT_TTL_SECONDS)
            client.delete(_GDELT_CIRCUIT_STREAK_KEY)
    except Exception:  # noqa: BLE001 - expira por TTL solo
        logger.warning("GDELT circuit: no se pudo abrir el disyuntor en Redis; expira por TTL", exc_info=True)


def _gdelt_429_recorded(client) -> bool:
    """Cuenta un 429 en la racha; True si la racha abre el disyuntor."""
    if client is None:
        return False
    try:
        streak = client.incr(_GDELT_CIRCUIT_STREAK_KEY)
        client.expire(_GDELT_CIRCUIT_STREAK_KEY, _GDELT_CIRCUIT_STREAK_TTL_SECONDS)
    except Exception:  # noqa: BLE001 - best-effort
        return False
    if streak >= GDELT_CIRCUIT_THRESHOLD:
        _gdelt_circuit_trip(client)
        return True
    return False


def _gdelt_success_recorded(client) -> None:
    """Un exito rompe la racha de 429 (el disyuntor abierto caduca por TTL)."""
    try:
        if client is not None:
            client.delete(_GDELT_CIRCUIT_STREAK_KEY)
    except Exception:  # noqa: BLE001 - best-effort
        logger.warning("GDELT circuit: no se pudo romper la racha en Redis", exc_info=True)


def _raise_gdelt_retry(exc: Exception) -> None:
    """Reencola el lote GDELT ni un segundo ANTES de la ventana del servidor.

    La ventana real NO se trunca: si GDELT pide 3600s, el lote espera 3600s
    en la cola de diferidos (truncar a un cap reintentaria antes de tiempo y
    quemaria cuota contra la ventana aun cerrada). El suelo de 60s solo
    aplica cuando la ventana viene a 0 o ausente (un Retry(delay=0) elude el
    min_backoff del actor y buclearia contra el 429). Sin este freno el
    barrido seguia empresa a empresa contra una ventana cerrada, quemando
    la cuota por IP.

    Rachas: el 429 se contabiliza en el disyuntor compartido; al abrirse, el
    reintento pasa a esperar el TTL del disyuntor (30 min) en vez de la
    ventana de 4-5 min del servidor, y durante ese tiempo los nuevos ticks
    skippean al entrar (ver la guarda al inicio de los actores GDELT).

    Reintentos del mismo lote: la espera crece por intento (exponencial con
    jitter) y en el ultimo intento el lote se descarta sin dead-letter
    (RateLimitRetriesExhausted -> skipped): el siguiente tick lo repone.
    """
    from app.workers.rate_limit_retry import RateLimitRetriesExhausted, retry_or_drop

    retry_after = float(getattr(exc, "retry_after", 0.0) or 0.0)
    try:
        client = _redis_client()
    except Exception:  # noqa: BLE001 - fail-open
        client = None
    if _gdelt_429_recorded(client):
        # Disyuntor abierto: esperar AL MENOS su TTL, pero nunca menos de lo
        # que pide el servidor (una ventana de 1 h manda sobre los 30 min).
        base = cap = float(GDELT_CIRCUIT_TTL_SECONDS)
        retry_after = max(retry_after, base)
    else:
        # Exponencial por intento (60 s, 120 s, ... hasta 30 min): con 60 s
        # fijos los 6 reintentos se agotaban en 6 min contra la misma
        # ventana cerrada y el lote acababa en dead-letter (prod, 1-nov).
        base, cap = GDELT_RETRY_FLOOR_SECONDS, GDELT_RETRY_CAP_SECONDS
    try:
        retry_or_drop("GDELT", base=base, cap=cap, retry_after=retry_after)
    except (dramatiq.Retry, RateLimitRetriesExhausted) as signal:
        raise signal from exc


def _retry_jitter_ms(max_ms: int = 30_000) -> int:
    """Jitter [0, max_ms) para reencolados: decorrelaciona workers que
    reciben 429 a la vez (sin el, todos reintentan en el mismo segundo)."""
    import random

    return random.randint(0, max_ms)


def _report_permanent(actor: str, exc: Exception) -> None:
    """Error permanente (no reintentable) del actor: a error_events, sin romper nada."""
    try:
        from app.core.error_reporting import report_exception

        report_exception(exc, ref=f"actor:{actor}", path=f"actor:{actor}", component="worker")
    except Exception:  # noqa: BLE001 - el seguimiento nunca rompe el worker
        logger.warning("error_events report failed for actor %s", actor)


def _handle_actor_error(actor: str, exc: Exception, **context: Any) -> dict[str, Any]:
    """Re-raise transient errors so Dramatiq retries; record permanent ones.

    Every actor declares max_retries/backoff, but those knobs were dead while
    all exceptions were swallowed into the failure payload. Permanent errors
    keep the previous behavior: a structured result the scheduler can log.
    """
    from app.services.connectors.sec_pacing import SecQuotaDeferred
    from app.services.propicks_funnel_service import ProPickRunBusy
    from app.workers.rate_limit_retry import RateLimitRetriesExhausted

    if isinstance(exc, ProPickRunBusy):
        # El run diario (top-100) chocó con un embudo manual en curso: no es
        # un fallo permanente ni debe perderse el día. Se difiere en el
        # broker más allá de lo que dura un embudo (~43 s medidos en A11);
        # el presupuesto de reintentos del actor acota el total.
        raise dramatiq.Retry(
            "ProPicks funnel busy: deferred until the running funnel finishes",
            delay=120_000,
        ) from exc
    if isinstance(exc, SecQuotaDeferred):
        # Accepted document work is NOT discarded. Defer on the broker,
        # keeping its normal retry budget and failure trace when exhausted.
        import math

        raise dramatiq.Retry(
            "SEC shared quota: deferred until provider window reopens",
            delay=math.ceil(exc.retry_after * 1000),
        ) from exc
    if isinstance(exc, RateLimitRetriesExhausted):
        # Ultimo intento contra una fuente que sigue limitando (429): ack sin
        # dead-letter; el siguiente ciclo programado repone el trabajo.
        return {"status": "skipped", "actor": actor, "reason": "rate_limited_retries_exhausted"}
    if _is_transient(exc):
        raise exc
    _report_permanent(actor, exc)
    return _failure(actor, exc, **context)


def _batch_status(processed: int, errors: list[dict]) -> str:
    if errors and processed:
        return "partial"
    if errors:
        return "error"
    return "ok"


_STALE_INHERIT = object()

# Politicas registradas por _coalesce_on_success (ventana, partes de clave,
# umbral de obsolescencia y firma). Las lee coalesced_send para NO encolar un
# tick periodico cuando ya hay una copia en vuelo de la misma clave: sin este
# freno el scheduler apila mensajes mas rapido de lo que el worker de default
# (1 hilo) los drena y la cola crece sin techo (backlog del 28-oct-2026).
_COALESCE_POLICIES: dict[str, dict[str, Any]] = {}

# Backstop de la marca "copia en vuelo": el actor la borra al CONSUMIR el
# mensaje; si el mensaje se pierde con Redis (restart sin persistencia), el
# TTL reabre el encolado al cabo de un dia como muy tarde.
ENQUEUE_MARK_TTL_SECONDS = 24 * 60 * 60


def _enqueue_mark_key(job: str, parts: tuple[str, ...]) -> str:
    return "coalesce-enq:" + ":".join((job, *parts))


def _current_message_is_retry_or_delayed() -> bool:
    """True si el mensaje en ejecucion es un reintento o un diferido.

    Es trabajo YA ACEPTADO por el broker: no puede terminarse en ack sin
    trabajar (se perderia), solo reprogramarse. Fail-open en False: sin
    evidencia de reintento se trata como tick nuevo.
    """
    try:
        message = CurrentMessage.get_current_message()
    except Exception:  # noqa: BLE001 - sonda best-effort
        return False
    if message is None:
        return False
    options = getattr(message, "options", None) or {}
    return "retries" in options or "eta" in options


def _current_message_retries() -> int:
    """Reintentos ya hechos del mensaje en ejecucion (0 si no hay evidencia)."""
    try:
        message = CurrentMessage.get_current_message()
    except Exception:  # noqa: BLE001 - sonda best-effort
        return 0
    options = getattr(message, "options", None) or {}
    try:
        return int(options.get("retries") or 0)
    except (TypeError, ValueError):
        return 0


def _current_message_age_seconds() -> float | None:
    """Edad del mensaje en ejecucion; None si la obsolescencia no aplica.

    Los reintentos (options.retries) y los diferidos (options.eta) conservan
    el timestamp original: descartarlos por viejos perderia trabajo ya
    aceptado, asi que nunca se consideran obsoletos.
    """
    try:
        message = CurrentMessage.get_current_message()
    except Exception:  # noqa: BLE001 - sonda best-effort
        return None
    if message is None:
        return None
    options = getattr(message, "options", None) or {}
    if "retries" in options or "eta" in options:
        return None
    timestamp = getattr(message, "message_timestamp", None)
    if not timestamp:
        return None
    return max(0.0, (time.time() * 1000 - timestamp) / 1000.0)


def _coalesce_on_success(
    job,
    window_seconds,
    key_parts=(),
    stale_after_seconds=_STALE_INHERIT,
    *,
    ok_statuses=("ok",),
    bypass_arg=None,
):
    """Suprime re-encolados periodicos redundantes del backlog de ingesta.

    La cadencia del scheduler re-encola cada job aunque el anterior siga en
    cola (p.ej. 125 refresh_rss_feeds = 31 h de cadencia de 15 min): ejecutar
    uno deja obsoletos los demas. Semaforo por clave con DOS estados en la
    misma key de Redis:

    - CLAIM al inicio (SET NX EX ventana, atomico): si otro hilo/proceso ya
      lo tiene, la ejecucion devuelve skipped sin trabajar. Dos copias
      encoladas del mismo job no entran a la vez aunque no haya marca de
      exito previa.
    - MARCA FRESCA: el propio claim, cuya ventana cuenta desde el INICIO de
      la corrida, nunca desde el fin. Todas las ventanas son menores que la
      cadencia de su scheduler (tracked 25 < 30 min, universo 5 < 6 h, rss/
      insider 12 < 15, backfill 4 < 5, ir/macro 50 < 60), asi una corrida
      normal NUNCA descarta el siguiente tick: el claim expira antes de que
      llegue. Si se extendiera al terminar, un barrido universo de 3 h con
      marca de 5 h se saltaria el tick de las 6 h y la cadencia pasaria a
      12 h (hallazgo del auditor).

    OBSOLESCENCIA (stale_after_seconds): un mensaje que entra al worker mas
    viejo que el umbral se salta sin trabajar (reason=stale_message), porque
    el tick siguiente llega en menos de una cadencia y repone el refresco.
    Asi un backlog de dias se drena a velocidad de Redis en vez de ejecutar
    miles de corridas ya superadas. El umbral por defecto es la propia
    ventana; stale_after_seconds=None lo desactiva (trabajo sin sustituto:
    syncs IBKR, snapshots diarios) y esos mensajes se ejecutan siempre.

    Manejo de fallo: si el job devuelve error/partial o lanza, el claim se
    LIBERA (solo si seguimos siendo el dueno del token), asi un reintento o
    el siguiente tick del scheduler vuelven a correr el trabajo. Redis
    caido es fail-open (ejecuta siempre). Limite operativo declarado: si un
    job dura mas que su ventana, el claim expira y una copia encolada puede
    entrar en paralelo; las ventanas estan por encima de las duraciones
    medidas.
    window_seconds puede ser callable(**kwargs_del_actor) -> int.
    """
    import functools
    import inspect
    import uuid

    def decorator(fn):
        sig = inspect.signature(fn)
        _COALESCE_POLICIES[job] = {
            "window": window_seconds,
            "key_parts": key_parts,
            "stale_after": stale_after_seconds,
            "sig": sig,
        }

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            bound = sig.bind_partial(*args, **kwargs)
            values = bound.arguments
            parts = tuple(str(values.get(part)) for part in key_parts)
            window = int(window_seconds(**values) if callable(window_seconds) else window_seconds)
            key = "coalesce:" + ":".join((job, *parts))
            token = uuid.uuid4().hex
            # bypass_arg: el tick PROGRAMADO del scheduler nunca queda bloqueado
            # por el claim de una pulsacion manual (un POST a las 16:00 con
            # ventana de 6 h dejaba el job diario de las 22:00 en skipped).
            # Trabaja siempre y, si el trabajo sale bien, renueva la marca
            # fresca con su token para que las copias manuales sigan skippeando.
            bypass = bool(bypass_arg and values.get(bypass_arg))
            try:
                client = _redis_client()
                claimed = True
                if client is not None:
                    # La marca "copia en vuelo" muere al CONSUMIR el mensaje:
                    # desde ese instante un tick nuevo puede encolar y, si
                    # esta corrida sigue fresca, el claim lo skippea abajo.
                    try:
                        client.delete(_enqueue_mark_key(job, parts))
                    except Exception:  # noqa: BLE001 - best-effort
                        logger.warning("enqueue mark: delete Redis fallo", exc_info=True)
                    if bypass:
                        claimed = True
                    else:
                        claimed = bool(client.set(key, token, nx=True, ex=max(window, 1)))
            except Exception:  # noqa: BLE001 - sonda best-effort, fail-open
                client, claimed = None, True
            if client is not None and not claimed:
                return {
                    "status": "skipped",
                    "actor": job,
                    "reason": "fresh_or_running",
                    "window_seconds": window,
                }

            def _release() -> None:
                if client is None:
                    return
                # nosemgrep: gerarai-broad-except-pass -- lock/cola Redis best-effort con caducidad por TTL o fallback local documentado
                try:
                    # Compare-and-delete atomico (Lua): un GET+DELETE a mano
                    # dejaba una ventana en la que, si el claim expiraba y
                    # otro dueno reclamaba, el viejo borraba el claim nuevo.
                    client.eval(
                        "if redis.call('get', KEYS[1]) == ARGV[1] then"
                        " return redis.call('del', KEYS[1])"
                        " else return 0 end",
                        1,
                        key,
                        token,
                    )
                except Exception:  # noqa: BLE001 - expira por TTL solo
                    pass

            # Obsolescencia: despues del claim (una copia en vuelo deja la
            # marca fresca puesta y el resto del backlog skippea arriba por
            # fresh_or_running) y antes de trabajar. El claim NO se libera
            # aqui a proposito: durante el drenado del backlog las copias
            # viejas restantes deben seguir skippeando; como la ventana es
            # menor que la cadencia, el siguiente tick siempre llega con el
            # claim ya expirado.
            stale = window if stale_after_seconds is _STALE_INHERIT else stale_after_seconds
            if stale is not None:
                age = _current_message_age_seconds()
                if age is not None and age > stale:
                    return {
                        "status": "skipped",
                        "actor": job,
                        "reason": "stale_message",
                        "age_seconds": int(age),
                        "stale_after_seconds": int(stale),
                    }

            try:
                result = fn(*args, **kwargs)
            except BaseException:
                _release()  # el reintento de dramatiq debe poder reclamar
                raise
            # Exito: el claim queda como marca fresca con su TTL original
            # (anclado al INICIO) - extenderlo aqui descuadraria la cadencia.
            # Fallo: liberar para que el reintento o el siguiente tick corran.
            success = isinstance(result, dict) and result.get("status") in ok_statuses
            if client is not None and not success:
                _release()
            elif client is not None and bypass:
                # El tick programado trabajo sin reclamar (el claim era de una
                # copia manual): deja la marca fresca con su propio token.
                try:
                    client.set(key, token, ex=max(window, 1))
                except Exception:  # noqa: BLE001 - expira por TTL solo
                    pass
            return result

        return wrapper

    return decorator


def _single_flight(name, ttl_seconds):
    """Una sola corrida del actor a la vez en todo el despliegue.

    El claim de _coalesce_on_success expira pasada su ventana: una corrida
    mas larga que la ventana dejaba entrar una copia paralela (OOM del
    2026-11-09 02:47/02:58 CET: dos refresh_bottlenecks a la vez, ~3,85 GB
    RSS). Este candado vive con un TTL muy por encima de cualquier corrida
    medida; si el worker muere, expira solo y el tick siguiente reintenta.
    Clave GLOBAL (sin tenant): la memoria del contenedor es el recurso
    compartido que hay que proteger; la corrida saltada la repone el
    siguiente tick (trabajo idempotente). Un resultado "skipped" libera el
    claim de coalescencia, asi el siguiente tick no hereda el bloqueo.
    Redis caido es fail-open (ejecuta siempre), como _coalesce_on_success.
    """
    import functools
    import uuid

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            key = f"running:{name}"
            token = uuid.uuid4().hex
            try:
                client = _redis_client()
                acquired = client is None or bool(
                    client.set(key, token, nx=True, ex=ttl_seconds)
                )
            except Exception:  # noqa: BLE001 - sonda best-effort, fail-open
                client, acquired = None, True
            if not acquired:
                return {"status": "skipped", "actor": name, "reason": "already_running"}
            try:
                return fn(*args, **kwargs)
            finally:
                if client is not None:
                    # nosemgrep: gerarai-broad-except-pass -- lock Redis best-effort con caducidad por TTL documentada
                    try:
                        # Compare-and-delete atomico (Lua), como el claim de
                        # coalescencia: nunca borra el candado de otro dueno.
                        client.eval(
                            "if redis.call('get', KEYS[1]) == ARGV[1] then"
                            " return redis.call('del', KEYS[1])"
                            " else return 0 end",
                            1,
                            key,
                            token,
                        )
                    except Exception:  # noqa: BLE001 - expira por TTL solo
                        pass

        return wrapper

    return decorator


def coalesced_send(actor, *args, **kwargs):
    """actor.send con dedup "una copia en vuelo por clave" para actores con politica.

    El scheduler re-encola cada tick aunque el mensaje anterior siga en cola;
    con el worker de default a 1 hilo eso apila decenas de mensajes por hora
    que ya no se drenan. Para los actores con _coalesce_on_success (refrescos
    periodicos idempotentes) una copia en vuelo basta: ejecutarla satisface
    todos los ticks suprimidos, porque el trabajo se hace con el dato del
    momento de la ejecucion, no del mensaje. Sin politica registrada (trabajo
    por evento: documentos, KPI, alertas) se envia siempre. La marca la borra
    el actor al consumir el mensaje y caduca a las 24 h como backstop.
    Fail-open: Redis caido encola igual, porque un duplicado lo absorbe el
    claim del actor y perder el tick seria peor. Devuelve el Message, o None
    si se suprimio por copia en vuelo.
    """
    policy = _COALESCE_POLICIES.get(actor.actor_name)
    if policy is None:
        return actor.send(*args, **kwargs)
    values = policy["sig"].bind_partial(*args, **kwargs).arguments
    parts = tuple(str(values.get(part)) for part in policy["key_parts"])
    key = _enqueue_mark_key(actor.actor_name, parts)
    token = uuid.uuid4().hex
    try:
        client = _redis_client()
        if client is None:
            return actor.send(*args, **kwargs)
        claimed = bool(client.set(key, token, nx=True, ex=ENQUEUE_MARK_TTL_SECONDS))
    except Exception:  # noqa: BLE001 - fail-open: perder el tick es peor
        return actor.send(*args, **kwargs)
    if not claimed:
        return None
    try:
        return actor.send(*args, **kwargs)
    except BaseException:
        try:  # liberar solo si seguimos siendo el dueno del token
            client.eval(
                "if redis.call('get', KEYS[1]) == ARGV[1] then"
                " return redis.call('del', KEYS[1])"
                " else return 0 end",
                1,
                key,
                token,
            )
        except Exception:  # noqa: BLE001 - expira por TTL solo
            logger.warning("enqueue token: no se pudo liberar la marca en Redis; expira por TTL", exc_info=True)
        raise

# Ventana de la marca "analisis ya encolado" del carril de alertas. El
# dispatch corre cada 15 min y el actor es idempotente (lease + gate de
# estado en BD), asi que la marca solo frena DUPLICADOS EN COLA, nunca el
# trabajo: al consumirse el mensaje la fila sale de "pending" y el
# re-encolado deja de verla. Si el mensaje muere sin consumirse (reintentos
# agotados), la marca expira y un ciclo posterior reintenta. 6 h absorbe un
# backlog largo sin congelar la recuperacion.
ANALYSIS_ENQUEUE_MARK_TTL_SECONDS = 6 * 60 * 60


def _analysis_enqueue_mark_key(tenant_id: int | None, alert_id: int) -> str:
    return f"analysis_enqueued:{tenant_id}:{alert_id}"


def _claim_analysis_enqueue(tenant_id: int | None, alert_id: int) -> bool:
    """Marca atomica "ya hay un analyze_tracked_news_alert en cola".

    True = este ciclo debe enviar el mensaje; False = ya hay uno en vuelo.
    Fail-open: sin Redis (o Redis roto) se envia igual, porque un duplicado
    lo absorben el lease del actor y su gate de estado, y perder el analisis
    seria peor.
    """
    try:
        client = _redis_client()
        if client is None:
            return True
        return bool(
            client.set(
                _analysis_enqueue_mark_key(tenant_id, alert_id),
                "1",
                nx=True,
                ex=ANALYSIS_ENQUEUE_MARK_TTL_SECONDS,
            )
        )
    except Exception:  # noqa: BLE001 - sonda best-effort, fail-open
        return True


def _clear_analysis_enqueue_mark(tenant_id: int | None, alert_id: int) -> None:
    """Libera la marca si el send fallo tras reclamarla (broker caido): sin
    esto la alerta esperaria el TTL entero pese a no tener mensaje en cola."""
    # nosemgrep: gerarai-broad-except-pass -- lock/cola Redis best-effort con caducidad por TTL o fallback local documentado
    try:
        client = _redis_client()
        if client is not None:
            client.delete(_analysis_enqueue_mark_key(tenant_id, alert_id))
    except Exception:  # noqa: BLE001 - expira por TTL solo
        pass


def _run(coroutine):
    """Ejecuta la corrutina del actor, venga de donde venga el loop.

    Delega en el puente compartido en vez de abrir su propio executor por
    llamada: asi los actores y los servicios sync comparten el mismo pool.
    """
    from app.services.async_bridge import run_from_any_context

    return run_from_any_context(coroutine)


def _session(tenant_id: int | None, user_id: str | None):
    from app.core.database import SessionLocal
    from app.models import Tenant

    if tenant_id is None or not user_id:
        raise ValueError("tenant_id and user_id are required for background jobs")
    db = SessionLocal()
    tenant = db.get(Tenant, tenant_id)
    if tenant is None or tenant.status != "active":
        db.close()
        raise ValueError(f"Active tenant {tenant_id} was not found")
    db.info["tenant_id"] = tenant.id
    db.info["user_id"] = user_id
    # i18n B: los jobs heredan el idioma guardado del tenant (generacion LLM).
    from app.core.i18n import SUPPORTED_LANGUAGES

    _lang = (tenant.metadata_ or {}).get("language")
    if _lang in SUPPORTED_LANGUAGES:
        db.info["language"] = _lang
    # El SELECT del tenant abre una transaccion (autocommit=False); sin este
    # commit cada actor arrancaba "idle in transaction" y la mantenia abierta
    # durante toda la unidad de trabajo, bloqueando escritores (p. ej. el
    # UPDATE de market_prices). db.info ya esta poblado y expire_on_commit=False
    # (database.py) mantiene los atributos del tenant utilizables tras el commit.
    db.commit()
    return db


KPI_QUEUE_NAME = "kpis"
# Ingesta de documentos (descarga + extraccion + embeddings): carril propio
# para que una avalancha de PDFs no frene los periodicos de datos de default
# (5-nov-2026: 677 docs KRKNF, ~3 h de backlog, periodicos esperando).
# Autorizacion de Nico (5-nov-2026): colas nuevas que aporten velocidad real.
DOCUMENTS_QUEUE_NAME = "documents"
# Carril de alertas aislado (patron thesis/kpis): la evaluacion de reglas
# cada 5 min y las entregas no compiten con la ingesta larga (GDELT ~3 h)
# en la cola default.
ALERT_QUEUE_NAME = "alerts"
# Carril GDELT aislado: news/macro_news consumen GDELT DOC 2.0, cuyo tier
# gratuito limita POR IP (~1 req / 5 s) y devuelve 429 bajo paralelismo. El
# pacing del cliente es un threading.Lock in-process, asi que el carril lo
# consume exactamente UN proceso (--processes 1): con dos procesos cada uno
# paceria por su cuenta y la tasa combinada romperia el limite. El resto de
# la ingesta (rss, insider, ir, sec-mirror, backfill) no pisa GDELT y se
# queda en default con mas hilos.
GDELT_QUEUE_NAME = "gdelt"
# Carril de computo rapido de cara al usuario (patron thesis/kpis/alerts):
# el run diario del embudo ProPicks y los calculos cortos se hambreaban en la
# cola default detras de la ingesta masiva (29-oct: default con >10k mensajes,
# ProPicks sin actualizar desde 28-oct 03:38 UTC por starvation, no por el
# filtro). Cola dedicada "computed" con worker propio de poca CPU (hay un
# spotdl en el mismo host). Los mensajes legacy ya en default los drena el
# worker default: queue_name solo enruta mensajes NUEVOS, el actor se
# resuelve por nombre al consumir.
COMPUTED_QUEUE_NAME = "computed"
# Carril de APIs externas (yfinance/Finnhub/SEC/proveedores de precios): los
# trabajos que queman cuota HTTP fuera no comparten la cola default con el
# resto (31-oct: 2 refresh_valuation_metrics ocupando los 2 hilos de default,
# 7.617 pendientes; 1.077 HTTP 429 en 10 min). La consume worker-externa
# (1 proceso, EXTERNA_THREADS=2 por defecto). queue_name solo enruta mensajes
# NUEVOS: los ya encolados en default los drena el worker default.
EXTERNA_QUEUE_NAME = "externa"
# Carriles por proveedor (31-oct): cada proveedor externo ingiere en su cola,
# asi una racha de 429 o una corrida larga de UNO no frena a los demas. El
# ritmo real lo siguen poniendo los pacers/frenos globales en Redis (los
# hilos solo solapan latencia, nunca suben la tasa): Finnhub ~60/min
# compartido, Yahoo/Google noticias 1 req/1,5 s. GDELT ya tenia carril.
FINNHUB_QUEUE_NAME = "finnhub"
# Toda la ingesta ligada a Yahoo/yfinance (noticias, insiders CA, splits,
# dividendos, calendario de resultados) comparte carril: el freno/pacer de
# Yahoo es global en Redis, y una racha de 429 no debe atascar default.
YAHOO_QUEUE_NAME = "yahoo"
SEC_QUEUE_NAME = "sec"
KPI_DEFERRED_KEY = "kpi_deferred"


def _kpi_deferred_flag_text():
    """metadata->>'kpi_deferred' con la CLAVE COMO LITERAL en el SQL.

    El indice parcial ix_documents_kpi_deferred (0150) solo casa si el predicado
    del WHERE es la misma expresion con la constante visible. Con la clave como
    parametro ($n de psycopg3), tras 5 ejecuciones PG puede elegir el plan
    generico y caer a Seq Scan + detoast de metadata aunque exista el indice
    (medido por el piloto). literal_execute renderiza la clave en el SQL en
    ambos dialectos (PG: ->> 'kpi_deferred'; sqlite: JSON_EXTRACT con su ruta).
    """
    from sqlalchemy import JSON, bindparam

    from app.models import Document

    key = bindparam("kpi_deferred_key", KPI_DEFERRED_KEY, type_=JSON.JSONIndexType, literal_execute=True)
    return Document.metadata_[key].as_string()
KPI_DEFER_MAX_ATTEMPTS = 5


def _redis_client():
    """Cliente redis corto para sondas de cola; None si no hay URL configurada."""
    import redis as _redis

    from app.core.redis_retry import no_retry

    url = _lease_redis_url()
    if not url:
        return None
    return _redis.from_url(url, socket_connect_timeout=2, socket_timeout=2, retry=no_retry())


def kpi_queue_depth(client=None) -> int | None:
    """Ready + running + delayed KPI work; None means Redis unavailable."""
    try:
        client = client if client is not None else _redis_client()
        if client is None:
            return None
        base = f"{broker.namespace}:{KPI_QUEUE_NAME}"
        return int(client.hlen(f"{base}.msgs")) + int(client.hlen(f"{base}.DQ.msgs"))
    except Exception:  # noqa: BLE001 - defer rather than bypass the admission gate
        return None


def kpi_queue_max_pending() -> int:
    return max_pending()


def kpi_defer_lease_seconds() -> int:
    """Lease de un diferido re-encolado: expirado, el backfill puede reintentarlo."""
    import os

    try:
        return max(60, int(os.getenv("KPI_DEFER_LEASE_SECONDS", "900")))
    except ValueError:
        return 900


def kpi_queue_has_capacity(client=None) -> bool:
    """True si la cola kpis admite mas trabajo sin degradar la cadencia LLM."""
    depth = kpi_queue_depth(client)
    return depth is not None and depth < kpi_queue_max_pending()


def tenant_contexts() -> list[tuple[int, str]]:
    """Return explicit tenant/user pairs for scheduler fan-out."""
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models import Tenant

    with SessionLocal() as db:
        tenants = db.scalars(
            select(Tenant)
            .where(Tenant.status == "active")
            .execution_options(include_all_tenants=True)
            .order_by(Tenant.id)
        ).all()
        contexts: list[tuple[int, str]] = []
        for tenant in tenants:
            user_id = str((tenant.metadata_ or {}).get("created_by") or "").strip()
            if user_id:
                contexts.append((tenant.id, user_id))
        return contexts


def _companies(db, ticker: str | None = None, *, start_after: str | None = None,
               limit: int | None = None):
    from sqlalchemy import select

    from app.models import Company

    if limit is not None:
        # Carril SEC (CPU 97% en worker-sec, 15-dic-2026): cada chunk procesa
        # BATCH_SIZE=3 empresas pero antes cargaba la tabla Company ENTERA
        # (todas las columnas, hidratacion ORM) y SecBatch filtraba/ordenaba
        # en Python, descartando el resto; la continuacion inmediata repetia
        # el escaneo completo por cada 3 empresas del barrido. Con limit se
        # piden solo ticker+cik de las siguientes `limit` filas tras el
        # cursor (el +1 sobre BATCH_SIZE es el centinela de has_more), con el
        # mismo criterio que SecBatch: cik presente y ticker > start_after.
        statement = (
            select(Company.ticker, Company.cik)
            .where(Company.cik.is_not(None), Company.cik != "")
            .order_by(Company.ticker)
            .limit(limit)
        )
        if ticker:
            statement = statement.where(Company.ticker == ticker.upper())
        if start_after is not None:
            statement = statement.where(Company.ticker > start_after)
        return list(db.execute(statement).all())
    statement = select(Company)
    if ticker:
        statement = statement.where(Company.ticker == ticker.upper())
    return list(db.scalars(statement.order_by(Company.ticker)).all())


def _document_ingest_excluded(tenant_id: int | None, ticker: str) -> bool:
    """Opt-out operativo (setting document_ingest_exclusions): bloquea el
    encolado de documentos de un ticker, global o por tenant ("10:KRKNF").

    5-nov-2026: Nico pidio quitar KRKNF de su cuenta; con el backlog activo,
    cada pasada horaria la reencolaba. El bloqueo es inmediato al aplicar la
    variable y no toca noticias ni datos ya ingeridos.
    """
    raw = (settings.document_ingest_exclusions or "").strip()
    if not raw:
        return False
    wanted = ticker.strip().upper()
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        if ":" in entry:
            tenant_raw, _, tick = entry.partition(":")
            if tick.strip().upper() != wanted:
                continue
            try:
                if int(tenant_raw.strip()) == tenant_id:
                    return True
            except ValueError:
                continue
        elif entry.upper() == wanted:
            return True
    return False


def _document_url_ingested(db, url: str) -> bool:
    """True si el tenant ya tiene un Document CON CONTENIDO y este source_url.

    Dedup en el ENCOLADO: sin el, cada pasada horaria de refresh_ir_pages
    reencolaba todos los comunicados de la pagina (100 por empresa) aunque ya
    estuvieran ingeridos, y cada tarea descargaba el documento antes de
    deduplicar por checksum (5-nov-2026, KRKNF). Una ficha de metadata sin
    bytes ni checksum NO cuenta como conocida: ver `_document_urls_ingested`.
    """
    return url in _document_urls_ingested(db, [url])


def _document_urls_ingested(db, urls: list[str]) -> set[str]:
    """URLs ya ingeridas por el tenant, en UNA consulta por lote.

    Mismo criterio que `_document_url_ingested` (source_url + filtros de
    tenant) pero por empresa y pasada: el encolado de refresh_sec_filings y
    refresh_ir_pages hacia una SELECT por candidato (medido 2026-11-19 en
    SQLite: 24 documentos nuevos de 3 empresas = 24 SELECTs; con el lote, 3,
    una por empresa). El conjunto devuelto es identico; solo cambia cuantas
    consultas lo construyen. Troceo a 500 por el tope de bind params.

    Una ficha de METADATA (la crea la evidencia de tesis desde EDGAR
    submissions: URL + form/fecha/accesion, sin bytes ni checksum) NO es el
    documento descargado: no debe bloquear el encolado del texto del 10-K
    (3-dic-2026, prod: documents_skipped_known=5, documents_queued=0 con
    SEC_DOCUMENT_JOBS_ENABLED activo). Documento con contenido = checksum o
    bytes guardados, el mismo criterio de `_is_metadata_stub` del servicio
    de ingesta (los chunks nunca existen sin checksum: se crean en el mismo
    flush). Los tombstones de retencion conservan el checksum, asi que
    siguen contando como conocidos y no se re-descargan.
    """
    from sqlalchemy import or_, select

    from app.core.tenancy import tenant_filters
    from app.models import Document

    unique = list(dict.fromkeys(url for url in urls if url))
    if not unique:
        return set()
    known: set[str] = set()
    for start in range(0, len(unique), 500):
        chunk = unique[start : start + 500]
        known.update(
            db.scalars(
                select(Document.source_url).where(
                    Document.source_url.in_(chunk),
                    or_(Document.checksum.isnot(None), Document.storage_uri.isnot(None)),
                    *tenant_filters(db, Document),
                )
            ).all()
        )
    return known


def _price_tracked_companies(db):
    """Carril rapido de PRECIOS: cartera + watchlist + tickers con reglas
    de alerta activas del tenant.

    Las reglas se evaluan cada hora contra market_prices local; si su
    precio solo llegara con el barrido de universo (6 h), dispararian
    tarde o mostrarian un valor antiguo como fresco. Su SLA sigue siendo
    1 h, asi que entran en el tracked de precios. Solo precios: el carril
    tracked de news (_tracked_companies) no cambia.
    """
    from sqlalchemy import select

    from app.core.tenancy import tenant_filters
    from app.models import AlertRule, Company

    tracked = {company.id: company for company in _tracked_companies(db)}
    alert_company_ids = [
        row[0]
        for row in db.execute(
            select(AlertRule.company_id)
            .where(
                AlertRule.active.is_(True),
                *tenant_filters(db, AlertRule),
            )
            .distinct()
        ).all()
    ]
    missing = [company_id for company_id in alert_company_ids if company_id not in tracked]
    if missing:
        for company in db.scalars(select(Company).where(Company.id.in_(missing))).all():
            tracked[company.id] = company
    return sorted(tracked.values(), key=lambda company: company.ticker)


def _tracked_companies(db):
    """Carril rápido de noticias: cartera + watchlist/seguidas del tenant.

    Decisión (2026-09-25): sus empresas cada 30 min; el universo
    completo sigue en background con el job scope="all".
    """
    from sqlalchemy import select

    from app.core.tenancy import tenant_filters
    from app.models import Company, Position, WatchItem

    tickers: set[str] = set()
    for (symbol,) in db.execute(select(WatchItem.symbol).where(*tenant_filters(db, WatchItem))).all():
        if symbol:
            tickers.add(str(symbol).upper())
            tickers.add(str(symbol).upper().split(".")[0])
    company_ids = [
        row[0]
        for row in db.execute(
            select(Position.company_id).where(*tenant_filters(db, Position)).distinct()
        ).all()
        if row[0] is not None
    ]
    from sqlalchemy import or_

    statement = select(Company).where(
        or_(
            Company.ticker.in_(tickers) if tickers else Company.id.is_(None),
            Company.id.in_(company_ids) if company_ids else Company.id.is_(None),
        )
    )
    return list(db.scalars(statement.order_by(Company.ticker)).all())


def _rollback(db) -> None:
    try:
        db.rollback()
    except Exception:
        pass


def _message_id(message) -> str | None:
    return str(message.message_id) if getattr(message, "message_id", None) else None


# ---------------------------------------------------------------------------
# Idempotencia de emits + lease TTL de jobs
# ---------------------------------------------------------------------------

_local_leases: dict[str, tuple[str, float]] = {}
_local_leases_lock = threading.Lock()


def _emit_fingerprint(*parts: Any) -> str:
    """Fingerprint estable de un emit (regla + transacción/documento).

    Re-emitir el mismo fingerprint dentro de una ejecución se omite: los
    workers nunca encolan duplicados aunque el upstream repita filas.
    """
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def acquire_job_lease(
    job_name: str,
    *,
    ttl_seconds: int = 3600,
    redis_url: str | None = None,
) -> str | None:
    """Lease distribuido con TTL para jobs (una sola ejecución en vuelo).

    Devuelve el token del lease o None si otro worker lo tiene (el actor
    debe responder ``status=skipped, reason=lease_held``). Redis ``SET NX
    EX``; sin Redis, fallback local en proceso (documentado: solo frena
    solapes dentro de este proceso).
    """
    token = uuid.uuid4().hex
    if redis_url:
        # nosemgrep: gerarai-broad-except-pass -- lock/cola Redis best-effort con caducidad por TTL o fallback local documentado
        try:
            import redis as redis_sync

            from app.core.redis_retry import no_retry

            client = redis_sync.Redis.from_url(redis_url, socket_connect_timeout=0.25, retry=no_retry())
            try:
                acquired = client.set(
                    f"cavaai:job-lease:{job_name}", token, nx=True, ex=max(int(ttl_seconds), 1)
                )
            finally:
                client.close()
            return token if acquired else None
        except Exception:  # noqa: BLE001 — fallback local documentado
            pass
    now = time.time()
    # Los actores de dramatiq corren en hilos: comprobar y escribir sin cerrojo
    # dejaba entrar a dos hilos a la vez en el mismo lease.
    with _local_leases_lock:
        held = _local_leases.get(job_name)
        if held is not None and held[1] > now:
            return None
        _local_leases[job_name] = (token, now + max(int(ttl_seconds), 1))
    return token


# Compare-and-del atomico: un GET+DEL separados dejaba una ventana en la
# que, si el TTL vencia entre ambas operaciones y otro worker adquiria el
# lease, el DEL borraba el lease AJENO recien adquirido.
_RELEASE_LEASE_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


def release_job_lease(job_name: str, token: str, *, redis_url: str | None = None) -> None:
    """Libera el lease solo si sigue siendo nuestro (best-effort).

    Redis: compare-and-del atomico via Lua (sin ventana GET/DEL). Fallback
    local: exclusion solo dentro de este proceso - con Redis caido dos
    procesos pueden solapar el mismo job (riesgo operativo aceptado y
    documentado: monitorizar la disponibilidad de Redis).
    """
    if redis_url:
        # nosemgrep: gerarai-broad-except-pass -- lock/cola Redis best-effort con caducidad por TTL o fallback local documentado
        try:
            import redis as redis_sync

            from app.core.redis_retry import no_retry

            client = redis_sync.Redis.from_url(redis_url, socket_connect_timeout=0.25, retry=no_retry())
            try:
                client.eval(_RELEASE_LEASE_LUA, 1, f"cavaai:job-lease:{job_name}", token)
                return
            finally:
                client.close()
        except Exception:  # noqa: BLE001 — best-effort
            pass
    with _local_leases_lock:
        held = _local_leases.get(job_name)
        if held is not None and held[0] == token:
            _local_leases.pop(job_name, None)


def _lease_redis_url() -> str | None:
    try:
        return get_settings().redis_url
    except Exception:  # noqa: BLE001 — sin settings hay fallback local
        return None


def reset_local_leases() -> None:
    """Test helper: clear the in-process job leases."""
    _local_leases.clear()


# 429 del proveedor LLM en la extraccion KPI: 2 min, 4 min... (techo 30 min).
KPI_PAYMENT_DEFER_SECONDS = 6 * 3600
KPI_RATE_LIMIT_BASE_SECONDS = 120.0
KPI_RATE_LIMIT_CAP_SECONDS = 1800.0


@dramatiq.actor(max_retries=2, min_backoff=15_000, queue_name=KPI_QUEUE_NAME)
def extract_document_kpis(
    document_id: int,
    *,
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Idempotently extract approval candidates from one persisted document."""
    from app.models import Document
    from app.services.kpi_extraction_service import KPIExtractionService

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("extract_document_kpis", exc, tenant_id=tenant_id)
    try:
        document = db.get(Document, document_id)
        if document is None:
            raise ValueError(f"Document {document_id} was not found")
        candidates = _run(KPIExtractionService().extract_document(db, document))
        meta = dict(document.metadata_ or {})
        if meta.pop(KPI_DEFERRED_KEY, None) is not None:
            document.metadata_ = meta
            db.commit()
        deterministic = meta.get("kpi_deterministic", {})
        unresolved = deterministic.get("unresolved_metrics", [])
        deterministic_only = deterministic.get("mode") == "deterministic-only"
        return {
            "status": "partial" if deterministic_only and unresolved else "ok",
            "mode": deterministic.get("mode", "auto"),
            "unresolved_metrics": unresolved,
            "document_id": document_id,
            "candidate_ids": [candidate.id for candidate in candidates],
            "candidates": len(candidates),
        }
    except Exception as exc:
        _rollback(db)
        from app.services.kpi_call_quota import KPIDailyDeferred

        if isinstance(exc, KPIDailyDeferred):
            document = db.get(Document, document_id)
            if document is not None:
                meta = dict(document.metadata_ or {})
                meta[KPI_DEFERRED_KEY] = {"attempts": 0, "not_before": (int(time.time()) // 86400 + 1) * 86400}
                meta["kpi_daily_deferred"] = {"at": int(time.time()), "reason": "daily_call_limit"}
                document.metadata_ = meta
                db.commit()
            return {"status": "deferred", "reason": "daily_call_limit", "document_id": document_id}
        from app.llm.errors import ProviderHTTPError

        if isinstance(exc, ProviderHTTPError) and exc.status_code == 402:
            # Proveedor sin credito/suscripcion (Go agotado): no es culpa del
            # documento. Se difiere con ventana y SIN gastar el intento que
            # backfill ya persistio al reenviar; asi una caida de facturacion
            # no deja los documentos "exhausted" para siempre. 401/403 (clave
            # invalida) siguen siendo fallo permanente visible.
            document = db.get(Document, document_id)
            if document is not None:
                meta = dict(document.metadata_ or {})
                previous = dict(meta.get(KPI_DEFERRED_KEY) or {})
                attempts = max(0, int(previous.get("attempts") or 0) - 1)
                meta[KPI_DEFERRED_KEY] = {
                    "attempts": attempts,
                    "not_before": int(time.time()) + KPI_PAYMENT_DEFER_SECONDS,
                }
                meta["kpi_provider_deferred"] = {"at": int(time.time()), "reason": "provider_payment_required"}
                document.metadata_ = meta
                db.commit()
            logger.warning("extract_document_kpis: proveedor LLM responde 402; documento %s diferido", document_id)
            return {"status": "deferred", "reason": "provider_payment_required", "document_id": document_id}
        if isinstance(exc, ProviderHTTPError) and exc.status_code == 429:
            # Limite del proveedor LLM: el backoff del actor (15-30 s) volvia
            # contra la misma ventana y acababa en dead-letter (prod, 1-nov).
            # Espera creciente con jitter; en el ultimo intento se descarta
            # sin dead-letter: la marca kpi_deferred sigue puesta y
            # backfill_document_kpis lo reencola.
            from app.workers.rate_limit_retry import RateLimitRetriesExhausted, retry_or_drop

            try:
                retry_or_drop("KPI LLM", base=KPI_RATE_LIMIT_BASE_SECONDS, cap=KPI_RATE_LIMIT_CAP_SECONDS)
            except RateLimitRetriesExhausted as drop:
                return {**_handle_actor_error("extract_document_kpis", drop), "document_id": document_id}
        return _handle_actor_error("extract_document_kpis", exc, document_id=document_id)
    finally:
        db.close()


def enqueue_document_kpis(db, document) -> dict[str, Any]:
    """Persist recovery state before sending, including ambiguous timeouts.

    A Redis outage/full queue never loses the ingested document's KPI work.
    Admission is atomic in BoundedRedisBroker, not a read-then-send probe.
    """
    meta = dict(document.metadata_ or {})
    deferred = {"attempts": 0, "queued_at": int(time.time())}
    document.metadata_ = {**meta, KPI_DEFERRED_KEY: deferred}
    db.commit()
    try:
        message = extract_document_kpis.send(
            document.id,
            tenant_id=int(db.info["tenant_id"]),
            user_id=str(db.info["user_id"]),
        )
    except QueueCapacityError:
        document.metadata_ = {**meta, KPI_DEFERRED_KEY: {"attempts": 0}}
        db.commit()
        return {"status": "deferred_backpressure"}
    except Exception as exc:  # noqa: BLE001 - timeout may have accepted the send
        return {"status": "queue_unavailable", "error": type(exc).__name__}
    return {"status": "queued", "message_id": str(message.message_id)}


@dramatiq.actor(max_retries=2, min_backoff=30_000)
@_coalesce_on_success("backfill_document_kpis", 4 * 60)
def backfill_document_kpis() -> dict[str, Any]:
    """Re-encola extracciones KPI diferidas por backpressure, mas antiguas primero.

    La ingesta marca document.metadata_["kpi_deferred"] cuando frena la
    fuente; aqui se recuperan hasta el tope de la cola. Cada re-encolado
    incrementa el contador y se para en KPI_DEFER_MAX_ATTEMPTS para que un
    documento que falla siempre no reintente eternamente (queda visible con
    el flag puesto). La extraccion es idempotente por documento.
    """
    import time

    from sqlalchemy import Integer, cast, func, or_, select

    from app.models import Document

    client = _redis_client()
    depth = kpi_queue_depth(client)
    if depth is None:
        return {"actor": "backfill_document_kpis", "status": "skipped", "reason": "queue_unavailable"}
    capacity = kpi_queue_max_pending() - depth
    if capacity <= 0:
        return {"actor": "backfill_document_kpis", "status": "skipped", "reason": "queue_full"}
    queued = 0
    exhausted = 0
    for tenant_id, user_id in tenant_contexts():
        if queued >= capacity:
            break
        db = _session(tenant_id, user_id)
        try:
            now = int(time.time())
            attempts_expr = cast(Document.metadata_[(KPI_DEFERRED_KEY, "attempts")].as_string(), Integer)
            queued_raw = Document.metadata_[(KPI_DEFERRED_KEY, "queued_at")]
            queued_expr = cast(queued_raw.as_string(), Integer)
            # Regla anti-duplicado definitiva (auditor, bounce 3): un doc YA
            # encolado solo se reencola cuando la cola esta VACIA (depth == 0):
            # si hay mensajes en vuelo no se puede distinguir "perdido" de
            # "esperando", y reenviar pagaria llamadas LLM duplicadas aunque
            # el lease haya expirado (un backlog largo retiene mensajes mas
            # que el lease). Los nunca enviados (queued_at NULL) siempre son
            # elegibles.
            # OJO: queued_raw.is_(None) NO es portable - en sqlite SQLAlchemy
            # envuelve la extraccion en JSON_QUOTE y 'null' (texto) no es NULL.
            # .as_string() (JSON_EXTRACT / ->>) devuelve NULL real en ambos.
            never_sent = queued_raw.as_string().is_(None)
            if depth == 0:
                lease_filter = or_(
                    never_sent,
                    func.coalesce(queued_expr, 0) < now - kpi_defer_lease_seconds(),
                )
            else:
                lease_filter = never_sent
            pending = db.scalars(
                select(Document)
                .where(
                    # Existencia del flag: .as_string().isnot(None) - el
                    # predicado crudo .isnot(None) en sqlite pasa por
                    # JSON_QUOTE y devuelve 'null' TEXTO para docs sin flag
                    # (IS NOT NULL = True), lo que seleccionaria documentos
                    # ordinarios: backfill les marcaria kpi_deferred y les
                    # enviaria extraccion PAGADA nunca diferida, comiendose
                    # el LIMIT por delante de los genuinos (auditor, bounce 6).
                    _kpi_deferred_flag_text().isnot(None),
                    # Agotados filtrados ANTES del LIMIT: si no, un bloque de
                    # docs antiguos agotados llenaria el LIMIT en cada corrida
                    # y ningun diferido elegible se reencolaria jamas.
                    func.coalesce(attempts_expr, 0) < KPI_DEFER_MAX_ATTEMPTS,
                    func.coalesce(cast(Document.metadata_[(KPI_DEFERRED_KEY, "not_before")].as_string(), Integer), 0) <= now,
                    lease_filter,
                )
                .order_by(Document.created_at)
                .limit(capacity - queued)
            ).all()
            for document in pending:
                if queued >= capacity:
                    break
                meta = dict(document.metadata_ or {})
                deferred = dict(meta.get(KPI_DEFERRED_KEY) or {})
                attempts = int(deferred.get("attempts") or 0)
                if attempts >= KPI_DEFER_MAX_ATTEMPTS:
                    exhausted += 1
                    continue
                deferred["attempts"] = attempts + 1
                deferred["queued_at"] = now
                meta[KPI_DEFERRED_KEY] = deferred
                document.metadata_ = meta
                # Reserva persistida ANTES de enviar (auditor, bounce 4): un
                # commit unico al final del lote revertia las reservas ya
                # enviadas si un send posterior fallaba, y la pasada
                # siguiente las duplicaba. Commit por doc; si el send falla
                # se limpia queued_at (nada entro en Redis) y se reintenta
                # como nunca enviado con el attempts ya consumido.
                db.commit()
                try:
                    extract_document_kpis.send(document.id, tenant_id=tenant_id, user_id=user_id)
                except QueueCapacityError:
                    deferred["attempts"] = attempts
                    deferred.pop("queued_at", None)
                    document.metadata_ = {**meta, KPI_DEFERRED_KEY: deferred}
                    db.commit()
                    return {
                        "actor": "backfill_document_kpis",
                        "status": "ok",
                        "queued": queued,
                        "exhausted": exhausted,
                        "capacity": capacity,
                    }
                except Exception:  # noqa: BLE001 - un send roto no frena el lote
                    # Resultado INCIERTO (auditor, bounce 5): un error de red
                    # o timeout no prueba que el mensaje no entrase en Redis
                    # (pudo aceptarse y perderse la respuesta). La reserva se
                    # MANTIENE siempre; la reconciliacion la cubre la regla
                    # depth==0 + lease expirado: si no entro de verdad, la
                    # cola vaciara y se reencolara seguro; si entro, depth>0
                    # lo protege de duplicados.
                    continue
                queued += 1
        finally:
            db.close()
    return {
        "actor": "backfill_document_kpis",
        "status": "ok",
        "queued": queued,
        "exhausted": exhausted,
        "capacity": capacity,
    }


RECOMPUTE_METRICS_CHUNK = 60


RECOMPUTE_CHAIN_DELAY_MS = 30_000


# Inputs de mercado del WACC (risk_free/beta/ERP): se refrescan en el propio
# barrido nocturno cuando faltan o superan este TTL. Sin esto, el WACC solo
# se refrescaba al abrir la ficha de una empresa (POST /refresh/wacc) y la
# cobertura del universo dependia de visitas: empresas nunca vistas quedaban
# con wacc "unavailable" y la quality gate del funnel las descartaba.
WACC_INPUTS_TTL_DAYS = 7


def _wacc_inputs_stale(db, company) -> bool:
    """True si el ultimo refresh de inputs WACC falta o supera el TTL.

    Contrato:
    - Marca de frescura = ``equity_risk_premium``: el refresh la escribe
      SIEMPRE (ERP implicito de Damodaran o prima de politica) con
      ``period`` = fecha del refresh. Si falta, o es > TTL, hay que refrescar.
      NO se usa la fecha de observacion de la tasa libre: la serie EUR
      (Bund, OCDE) es mensual y saldria obsoleta todas las noches.
    - ``risk_free_rate`` ausente para una divisa soportada (USD/EUR) tambien
      fuerza refresco (FRED fallo la ultima vez); su fecha de observacion no
      cuenta. El ``beta`` ausente NO fuerza refresco: Yahoo puede no darlo
      y el barrido repetiria miles de llamadas cada noche.
    El refresh per-empresa es idempotente; aqui solo decidimos si llamarlo."""
    from datetime import date, timedelta

    from sqlalchemy import func, select

    from app.models import FinancialFact

    cutoff = (date.today() - timedelta(days=WACC_INPUTS_TTL_DAYS)).isoformat()
    rows = db.execute(
        select(FinancialFact.metric, func.max(FinancialFact.period))
        .where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric.in_(("risk_free_rate", "equity_risk_premium")),
            FinancialFact.tenant_id == db.info.get("tenant_id"),
        )
        .group_by(FinancialFact.metric)
    ).all()
    latest = {metric: (period or "") for metric, period in rows}

    erp_period = latest.get("equity_risk_premium", "")
    try:
        date.fromisoformat(erp_period[:10])
    except ValueError:
        # Ausente o no fechado ("unknown", legado): no es una marca util.
        return True
    if erp_period[:10] < cutoff:
        return True
    currency = (getattr(company, "currency", None) or "USD").upper()
    return currency in ("USD", "EUR") and "risk_free_rate" not in latest


def _send_next_recompute_chunk(tenant_id, user_id, start_from: str, limit: int) -> None:
    """Encola el chunk siguiente del barrido sin que la cola KPI llena lo corte.

    La admision acotada de `kpis` esta pensada para documentos nuevos. Este
    mensaje continua trabajo YA aceptado: si la cola esta llena (o sin
    consumidor) `send` lanza QueueCapacityError y el barrido se perdia hasta
    el cron del dia siguiente. Los envios con delay no pasan por la admision
    (igual que retries/promociones), asi que se reintenta asi."""
    try:
        recompute_fundamental_metrics.send(tenant_id, user_id, start_from=start_from, limit=limit)
    except QueueCapacityError:
        logger.warning("recompute_fundamental_metrics: cola KPI llena; siguiente chunk con delay (cursor=%s)", start_from)
        recompute_fundamental_metrics.send_with_options(
            args=(tenant_id, user_id),
            kwargs={"start_from": start_from, "limit": limit},
            delay=RECOMPUTE_CHAIN_DELAY_MS,
        )


@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=KPI_QUEUE_NAME)
# Cadena auto-encolada por chunks (start_from): sin coalescer, una copia
# duplicada del mismo chunk se re-ejecutaba entera y generaba otra cadena
# (misma clase que la duplicacion SEC de #8170). La clave incluye el cursor
# para que la continuacion no se skippee a si misma, y "partial" conserva el
# claim porque el chunk ya se proceso y su continuacion ya va encolada (los
# errores por empresa quedan registrados; el siguiente barrido diario los
# recoge). Ventana 20 h < cadencia diaria 03:40: el tick siguiente no se
# suprime. "error" (nada procesado) si libera el claim para reintentar.
@_coalesce_on_success(
    "recompute_fundamental_metrics",
    20 * 3600,
    ("tenant_id", "ticker", "start_from"),
    ok_statuses=("ok", "partial"),
)
def recompute_fundamental_metrics(
    tenant_id: int | None = None,
    user_id: str | None = None,
    ticker: str | None = None,
    start_from: str | None = None,
    limit: int = RECOMPUTE_METRICS_CHUNK,
) -> dict[str, Any]:
    """Recalcula CalculatedMetric en bulk para empresas con financial_facts.

    Los ratios derivados (roe, margenes, roic, wacc...) solo se calculaban
    on-demand al abrir una empresa: la cobertura del universo era ~cero y los
    screeners fundamentales no podian filtrar. Este actor barre las empresas
    con hechos por chunks (cursor por ticker) y se auto-encola hasta agotar
    el universo; cada calculate_all es idempotente (upsert por empresa/
    metrica/periodo) y nunca inventa inputs: sin hechos coherentes la
    metrica queda "unavailable", como siempre. Un empresa que falla no frena
    el barrido: se anota y se sigue.
    """
    actor_name = "recompute_fundamental_metrics"
    from sqlalchemy import select

    from app.models import Company, FinancialFact
    from app.services.metric_calculation_service import MetricCalculationService

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id, ticker=ticker)
    try:
        with_facts = (
            select(FinancialFact.company_id)
            .where(FinancialFact.tenant_id == db.info.get("tenant_id"))
            .distinct()
            .scalar_subquery()
        )
        statement = select(Company).where(Company.id.in_(with_facts))
        if ticker:
            statement = statement.where(Company.ticker == ticker.upper())
        if start_from:
            statement = statement.where(Company.ticker > start_from.upper())
        companies = list(db.scalars(statement.order_by(Company.ticker).limit(limit)).all())
        service = MetricCalculationService()
        processed = 0
        status_counts: dict[str, int] = {}
        errors: list[dict] = []
        from app.services.derived_market_cap_service import (
            refresh_derived_market_cap,
        )
        from app.services.wacc_input_service import WaccInputService

        derived_cap: dict[str, int] = {}
        # WACC_INPUT_SWEEP=0 apaga el refresh de inputs sin desplegar.
        wacc_sweep_enabled = os.getenv("WACC_INPUT_SWEEP", "1").strip() != "0"
        wacc_input_service = WaccInputService()
        # Cache del barrido: FRED por serie y ERP Damodaran se piden una vez
        # por chunk, no una por empresa (ver WaccInputService.refresh).
        wacc_shared: dict = {}
        wacc_refresh: dict[str, int] = {}
        for company in companies:
            try:
                # Respaldo de market_cap (precio x acciones) ANTES del calculo:
                # sin el, el WACC sale unavailable y el DCF no arranca (QA:
                # 6/6 candidatas N/D; watchlist europeas sin cap).
                # ttl=None: el barrido no reescribe filas identicas;
                # escribe solo cuando el valor cambia (ver servicio).
                if wacc_sweep_enabled and _wacc_inputs_stale(db, company):
                    try:
                        outcome = _run(
                            wacc_input_service.refresh(db, company, shared=wacc_shared)
                        )
                        key = (
                            "ok"
                            if not outcome.get("missing")
                            else "missing_inputs"
                        )
                        wacc_refresh[key] = wacc_refresh.get(key, 0) + 1
                    except Exception:  # noqa: BLE001 - un fallo de red no frena el calculo
                        _rollback(db)
                        wacc_refresh["error"] = wacc_refresh.get("error", 0) + 1
                cap = refresh_derived_market_cap(db, company, ttl=None)
                derived_cap[cap["status"]] = derived_cap.get(cap["status"], 0) + 1
                results = service.calculate_all(db, company, persist=True)
                processed += 1
                for result in results:
                    key = result.status or "unknown"
                    status_counts[key] = status_counts.get(key, 0) + 1
            except Exception as exc:  # noqa: BLE001 - una empresa no frena el barrido
                _rollback(db)
                errors.append(
                    {
                        "ticker": company.ticker,
                        "type": type(exc).__name__,
                        "message": str(exc)[:200],
                    }
                )
        next_cursor = None
        if not ticker and len(companies) == limit:
            # Queda universo por barrer: el chunk siguiente arranca tras el
            # ultimo ticker visto. Sin coalesce a proposito: cada chunk es
            # trabajo distinto y no debe suprimir al siguiente.
            next_cursor = companies[-1].ticker
            _send_next_recompute_chunk(tenant_id, user_id, next_cursor, limit)
        return {
            "status": _batch_status(processed, errors),
            "actor": actor_name,
            "companies_processed": processed,
            "metric_statuses": status_counts,
            "wacc_inputs": wacc_refresh,
            "next_start_from": next_cursor,
            "errors": errors,
        }
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id, ticker=ticker)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=15_000)
def extract_knowledge_principles(
    processing_job_id: int,
    *,
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Extract, deduplicate and consolidate one knowledge document in bounded batches."""
    from dramatiq.middleware.time_limit import TimeLimitExceeded

    from app.models import KnowledgeDocument, ProcessingJob
    from app.services.knowledge_library_service import KnowledgeLibraryService

    db = _session(tenant_id, user_id)
    job = db.get(ProcessingJob, processing_job_id)
    try:
        if job is None:
            raise ValueError(f"Processing job {processing_job_id} was not found")
        document = db.get(KnowledgeDocument, job.entity_id)
        if document is None:
            raise ValueError(f"Knowledge document {job.entity_id} was not found")
        job.status = "running"
        job.started_at = datetime.now(UTC)
        db.commit()

        def update_progress(current: int, total: int) -> None:
            job.progress_current = current
            job.progress_total = total
            db.commit()

        result = _run(
            KnowledgeLibraryService().extract_principle_batches(
                db,
                document,
                progress=update_progress,
            )
        )
        principle_ids = [principle.id for principle in result.pop("principles")]
        # Un corte por presupuesto no es un exito completo: "partial".
        job.status = "partial" if result.get("budget_stopped") else "completed"
        job.result = {**result, "principle_ids": principle_ids}
        job.completed_at = datetime.now(UTC)
        db.commit()
        return {"status": "ok", "processing_job_id": job.id, **job.result}
    except TimeLimitExceeded as exc:
        # Interrupt de dramatiq hereda de BaseException: el `except Exception`
        # de abajo no lo ve y el job se quedaba en "running" para siempre (la
        # ruta lo devuelve como activo y nunca vuelve a encolar el documento).
        # Se marca el fallo y se re-lanza: Retries decide el reintento igual
        # que antes, y el reintento vuelve a ponerlo en "running".
        _rollback(db)
        if job is not None:
            job.status = "failed"
            job.error = (
                "La extracción superó el tiempo máximo de una ejecución. "
                "Vuelve a intentarlo o divide el documento."
            )
            job.completed_at = datetime.now(UTC)
            db.commit()
        logger.warning("extract_knowledge_principles: %s en el job %s", type(exc).__name__, processing_job_id)
        raise
    except Exception as exc:
        _rollback(db)
        if job is not None:
            from app.services.knowledge_library_service import extraction_error_message

            job.status = "failed"
            job.error = extraction_error_message(exc)
            diagnostic = getattr(exc, "diagnostic", None)
            if isinstance(diagnostic, dict):
                job.result = {"error_diagnostic": diagnostic}
            job.completed_at = datetime.now(UTC)
            db.commit()
        return _handle_actor_error(
            "extract_knowledge_principles",
            exc,
            processing_job_id=processing_job_id,
        )
    finally:
        db.close()


@dramatiq.actor(max_retries=1, queue_name=ALERT_QUEUE_NAME, time_limit=240_000)
# CPU raiz (15-dic): los actores periodicos de alerts NO tenian politica de
# coalescencia (el resto de carriles si): con la BD degradada cada tick de
# 5 min apilaba otra copia completa y los 2 hilos de worker-alerts corrian
# la misma pasada en paralelo, amplificando la carga que los retrasaba.
# Ventana < cadencia y time_limit <= ventana: ni backlog ni solape, y el
# siguiente tick siempre corre. coalesced_send ademas suprime el encolado
# si ya hay una copia en vuelo.
@_coalesce_on_success("evaluate_alert_rules", 4 * 60, ("tenant_id",))
def evaluate_alert_rules(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    from app.services.alert_rule_service import AlertRuleService

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("evaluate_alert_rules", exc, tenant_id=tenant_id)
    try:
        # Pasada periódica: las reglas de precio no se evalúan con la bolsa cerrada.
        results = AlertRuleService().evaluate_all(db, skip_closed_markets=True)
        return {
            "status": "ok",
            "actor": "evaluate_alert_rules",
            "evaluated": len(results),
            "triggered": sum(result.get("status") == "triggered" for result in results),
            "results": results,
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("evaluate_alert_rules", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=1, queue_name=ALERT_QUEUE_NAME, time_limit=240_000)
@_coalesce_on_success("archive_alert_backlog", 23 * 60 * 60, ("tenant_id",))
def archive_alert_backlog(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Poda diaria del backlog seguro, sin esperar al clic en /alerts.

    Auditoría 2026-12-15: 4.646 hechos abiertos y el archivado existía
    solo como botón manual que nadie pulsaba, así que el backlog no
    drenaba nunca. Misma poda conservadora que el endpoint (baja/info
    efectiva, >30 días, familia informativa; nunca crítica/alta,
    precio ni invalidación de tesis): archivar = resuelta con motivo,
    la fila queda en el historial. Sin canal externo: no se inventa
    ninguna entrega, solo deja de contar como abierta.
    """
    from app.api.routes.alerts import ArchiveBacklogIn
    from app.api.routes.alerts import archive_alert_backlog as _archive

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("archive_alert_backlog", exc, tenant_id=tenant_id)
    try:
        result = _archive(ArchiveBacklogIn(dry_run=False), db=db)
        return {"status": "ok", "actor": "archive_alert_backlog", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("archive_alert_backlog", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=ALERT_QUEUE_NAME)
@_coalesce_on_success("run_cripto_escaner", 50 * 60, ("tenant_id",), ok_statuses=("ok", "skipped"))
def run_cripto_escaner(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Ciclo horario del escaner cripto, en worker-alerts (spec D4).

    El scheduler SOLO encola: el ciclo son 24 llamadas externas secuenciales
    (medido 2026-12-10: 3,9 s en el camino feliz; con reintentos por 429/5xx
    puede estirarse a minutos) y no debe ocupar un hilo del scheduler (128M),
    que es el proceso que dispara el resto de jobs a hora. Piloto privado:
    siempre el tenant personal mientras el mercado siga cerrado.
    """
    actor_name = "run_cripto_escaner"
    db = None
    try:
        from app.core.config import get_settings

        if not get_settings().cripto_escaner_activo:
            return {"actor": actor_name, "skipped": "flag_off"}
        from datetime import UTC, datetime

        from app.services.async_bridge import run_from_any_context
        from app.services.connectors.cripto_derivados import CriptoDerivadosClient
        from app.services.consensus_snapshots import PERSONAL_USE_TENANT_ID
        from app.services.cripto_activacion_service import ciclo_escaner

        tid = PERSONAL_USE_TENANT_ID
        db = _session(tid, user_id)
        return run_from_any_context(
            ciclo_escaner(db, tid, CriptoDerivadosClient(), datetime.now(UTC))
        )
    except Exception as exc:  # noqa: BLE001
        if db is not None:
            _rollback(db)
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        if db is not None:
            db.close()


@dramatiq.actor(max_retries=2, min_backoff=60_000)
@_coalesce_on_success("refresh_subtel_decrees", 23 * 60 * 60)
def refresh_subtel_decrees() -> dict[str, Any]:
    """One public request lookup daily, then explicit tenant copies; no alerts."""
    from app.services.connectors.subtel import fetch_decrees
    from app.services.subtel_news import persist_decrees

    contexts = tenant_contexts()
    if not contexts:
        return {"actor": "refresh_subtel_decrees", "status": "skipped", "reason": "no_tenants"}
    decrees = _run(fetch_decrees())
    fetched_at = datetime.now(UTC)
    created, errors = 0, []
    for tenant_id, user_id in contexts:
        try:
            db = _session(tenant_id, user_id)
        except Exception as exc:  # noqa: BLE001 - un tenant no frena al resto
            errors.append({"tenant_id": tenant_id, "type": type(exc).__name__})
            continue
        try:
            created += persist_decrees(db, decrees, fetched_at)
        except Exception as exc:
            _rollback(db)
            errors.append({"tenant_id": tenant_id, "type": type(exc).__name__})
        finally:
            db.close()
    return {"actor": "refresh_subtel_decrees", "status": "partial" if errors else "ok",
            "created": created, "count": len(decrees), "errors": errors}


@dramatiq.actor(max_retries=2, min_backoff=30_000)
@_coalesce_on_success("refresh_bottlenecks", 50 * 60, ("tenant_id",))
@_single_flight("refresh_bottlenecks", 6 * 60 * 60)
def refresh_bottlenecks(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Reconcile all local evidence, including historical letters, without AI."""
    from app.services.bottleneck_service import refresh_signals

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("refresh_bottlenecks", exc, tenant_id=tenant_id)
    try:
        count = refresh_signals(db)
        db.commit()
        return {"actor": "refresh_bottlenecks", "status": "ok", "themes": count}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("refresh_bottlenecks", exc)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=600_000)
@_coalesce_on_success("ingest_sec_bottleneck_filings", 330 * 60, ("tenant_id",))
def ingest_sec_bottleneck_filings(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Pasajes de escasez de filings SEC (EFTS full-text, gratis) como documentos.

    Solo lee de la SEC y escribe Document/DocumentChunk; la deteccion la hace
    el refresh horario existente sobre lo persistido. Fail-closed por tema.
    """
    from app.services.sec_bottleneck_filings import ingest_all

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_sec_bottleneck_filings", exc, tenant_id=tenant_id)
    try:
        result = _run(ingest_all(db, db.info["tenant_id"]))
        return {"actor": "ingest_sec_bottleneck_filings", "status": "ok", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_sec_bottleneck_filings", exc)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=300_000)
@_coalesce_on_success("ingest_cnmv_nod_daily", 330 * 60, ("tenant_id",))
def ingest_cnmv_nod_daily(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Operaciones de directivos CNMV (NOD, registro oficial, coste 0).

    Cabeceras de los ultimos 3 dias (la ventana cubre fines de semana con
    una corrida diaria); una corrida = 1 GET por pagina de resultados.
    Declarado (auditoria 2026-11-18): corre en la queue INGESTA de Dramatiq
    (declarada en queue_taxonomy) y cada tenant
    descarga el mismo listado por separado: coste acotado a max_pages GET
    por tenant y dia (20 por defecto), a 1 req/s global via pacer «cnmv».
    Si el listado supera el tope de paginas, la metrica truncated=1 lo
    senala: lo a medias nunca se presenta como completo.
    """
    from datetime import date, timedelta

    from app.services.cnmv_nod_ingestion import ingest_cnmv_nod

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_cnmv_nod_daily", exc, tenant_id=tenant_id)
    try:
        end = date.today()
        result = ingest_cnmv_nod(db, db.info["tenant_id"], end - timedelta(days=3), end)
        return {"actor": "ingest_cnmv_nod_daily", "status": "ok", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_cnmv_nod_daily", exc)
    finally:
        db.close()

@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=300_000)
@_coalesce_on_success("ingest_cnmv_ps_daily", 330 * 60, ("tenant_id",))
def ingest_cnmv_ps_daily(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Participaciones significativas CNMV (registro oficial, coste 0).

    Ventana de los ultimos 3 dias (cubre fines de semana con corrida diaria);
    2 + 2*N peticiones con N = emisores con novedades (tope 25 por corrida).
    Declarado (auditoria 2026-11-18): queue INGESTA (queue_taxonomy); cada
    tenant descarga el mismo registro por separado (coste acotado a 52
    peticiones/dia/tenant a 1 req/s global via pacer «cnmv», compartido con
    NOD). Coste MEDIDO en vivo 18-nov (ventana 3 dias): 16 peticiones
    (2 + 2x7) para 8 emisores en el registro, 7 conocidos, 41 titulares,
    sin truncado. Si el tope deja emisores conocidos sin visitar, la metrica
    truncated=1 lo senala: lo a medias nunca se presenta como completo.
    """
    from datetime import date, timedelta

    from app.services.cnmv_ps_ingestion import ingest_cnmv_ps

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_cnmv_ps_daily", exc, tenant_id=tenant_id)
    try:
        end = date.today()
        result = ingest_cnmv_ps(db, db.info["tenant_id"], end - timedelta(days=3), end)
        return {"actor": "ingest_cnmv_ps_daily", "status": "ok", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_cnmv_ps_daily", exc)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=300_000)
@_coalesce_on_success("refresh_shorts_watchlist_daily", 330 * 60, ("tenant_id",))
def refresh_shorts_watchlist_daily(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Cortos CNMV/FINRA/AMF de cartera+seguimiento (tras flag apagado).

    Sin job, solo se refrescaba al abrir la ficha: la alerta shorts_rising
    (ya reconocida por outbound_alerts) no reaccionaba sola. Tope 50
    empresas/tenant y throttle 1 h por empresa dentro de refresh_shorts.
    """
    from app.services.short_positions_service import refresh_shorts_for_tracked

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("refresh_shorts_watchlist_daily", exc, tenant_id=tenant_id)
    try:
        result = refresh_shorts_for_tracked(db)
        return {"actor": "refresh_shorts_watchlist_daily", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("refresh_shorts_watchlist_daily", exc)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=300_000)
@_coalesce_on_success("ingest_cnmv_oir", 25 * 60, ("tenant_id",))
def ingest_cnmv_oir(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Hechos relevantes CNMV (OIR) a news_events, cada 30 min tras flag.

    Encendido por defecto (CNMV_OIR_INGESTION_ENABLED, 2026-12-15): sin flag devuelve
    skipped sin tocar la red. Encendido: 1 GET por tenant y corrida
    (ventana de 3 días) vía pacer CNMV compartido; dedup idempotente por
    nº de registro. Alimenta alertas de seguimiento, RAG de noticias y
    línea temporal de la ficha.
    """
    from app.core.config import get_settings

    if not get_settings().cnmv_oir_ingestion_enabled:
        return {"actor": "ingest_cnmv_oir", "status": "skipped", "reason": "flag_off"}
    from app.services.cnmv_oir_ingestion import ingest_cnmv_oir as _ingest

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_cnmv_oir", exc, tenant_id=tenant_id)
    try:
        result = _ingest(db, db.info["tenant_id"], days=3)
        return {"actor": "ingest_cnmv_oir", "status": "ok", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_cnmv_oir", exc)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=300_000)
@_coalesce_on_success("ingest_uk_pdmr_filings", 330 * 60, ("tenant_id",))
def ingest_uk_pdmr_filings(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Movimientos PDMR del Reino Unido (tracefour, gratis, CC BY 4.0): 1 GET por corrida."""
    from app.services.uk_pdmr_ingestion import ingest_uk_pdmr

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_uk_pdmr_filings", exc, tenant_id=tenant_id)
    try:
        result = _run(ingest_uk_pdmr(db, db.info["tenant_id"]))
        return {"actor": "ingest_uk_pdmr_filings", "status": "ok", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_uk_pdmr_filings", exc)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=300_000,
              queue_name=YAHOO_QUEUE_NAME)
@_coalesce_on_success("ingest_ca_insider_yahoo", 330 * 60, ("tenant_id",))
def ingest_ca_insider_yahoo(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Insiders de Canada via Yahoo quoteSummary (FUENTE NO OFICIAL; SEDI es la verdad)."""
    from app.services.ca_insider_ingestion import ingest_ca_insiders

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_ca_insider_yahoo", exc, tenant_id=tenant_id)
    try:
        result = _run(ingest_ca_insiders(db, db.info["tenant_id"]))
        return {"actor": "ingest_ca_insider_yahoo", "status": "ok", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_ca_insider_yahoo", exc)
    finally:
        db.close()


DISCOVERY_DEADLINE_SECONDS = 480  # margen de 2 min bajo el time_limit de 10 min


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=600_000)
def discover_bottlenecks(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Candidatos INFERIDOS por tema de cuello de botella (solo proveedor gratuito, sin dinero)."""
    from app.services.bottleneck_discovery_service import discover
    from app.services.ticker_news_lane import Deadline

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("discover_bottlenecks", exc, tenant_id=tenant_id)
    try:
        deadline = Deadline(DISCOVERY_DEADLINE_SECONDS)
        # Derive contexts from current stored evidence, not a possibly empty
        # signal table waiting for the hourly reconciliation.
        from app.services.bottleneck_service import refresh_signals

        refresh_signals(db)
        db.commit()
        outcome = _run(discover(db, deadline=deadline))
        status = "partial" if deadline.truncated and outcome.get("status") == "ok" else outcome["status"]
        return {"actor": "discover_bottlenecks", **outcome, "status": status}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("discover_bottlenecks", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000)
@_coalesce_on_success("refresh_macro_context", 20 * 3600)
def refresh_macro_context() -> dict[str, Any]:
    """Fetch public FRED CSV once globally, then persist an honest snapshot."""
    from app.core.database import SessionLocal
    from app.services.market_observation_service import refresh_fred
    from app.services.market_snapshot_service import build_snapshot

    with SessionLocal() as db:
        try:
            outcome = _run(refresh_fred(db))
            snapshot = build_snapshot(db, datetime.now(UTC).date())
            return {
                "actor": "refresh_macro_context",
                "status": "partial" if outcome["errors"] else "ok",
                "ingestion": outcome,
                "snapshot_id": snapshot.id,
                "coverage": snapshot.coverage,
            }
        except Exception as exc:
            _rollback(db)
            return _handle_actor_error("refresh_macro_context", exc)


@dramatiq.actor(max_retries=2, min_backoff=60_000, time_limit=3_600_000)
@_coalesce_on_success("sync_ibkr_flex", 20 * 3600, stale_after_seconds=None)
def sync_ibkr_flex() -> dict[str, Any]:
    """Sincroniza la cartera real desde IBKR Flex Web Service (solo lectura).

    El token es de UNA cuenta: se aplica solo al tenant IBKR_FLEX_TENANT_ID,
    nunca por fan-out. Sin token, query id o tenant no hace nada. La descarga
    ocurre sin sesion de DB abierta (pool 5+10) y los errores no llevan el token.
    """
    from app.core.config import get_settings
    from app.services.connectors.ibkr import IBKRFlexClient
    from app.services.ibkr_import_service import IBKRImportError, IBKRImportService, IBKRPnlNotReadyError

    client = IBKRFlexClient()
    tenant_id = get_settings().ibkr_flex_tenant_id
    # Once the owner has configured/unlinked a tenant connector, never silently
    # revive server-global credentials after disconnect or duplicate its sync.
    if tenant_id is not None:
        from sqlalchemy import select

        from app.core.database import SessionLocal
        from app.models import IBKRConnection

        with SessionLocal() as admin:
            migrated = admin.scalar(
                select(IBKRConnection.id)
                .where(
                    IBKRConnection.tenant_id == tenant_id,
                )
                .execution_options(include_all_tenants=True)
            )
        if migrated is not None:
            return {"actor": "sync_ibkr_flex", "status": "skipped", "reason": "tenant_connector"}
    account_id = (get_settings().ibkr_flex_account_id or "").strip()
    if not client.configured() or tenant_id is None or not account_id:
        return {"actor": "sync_ibkr_flex", "status": "skipped", "reason": "not_configured"}
    user_id = next((uid for tid, uid in tenant_contexts() if tid == tenant_id), None)
    if user_id is None:
        return {"actor": "sync_ibkr_flex", "status": "skipped", "reason": "tenant_not_active"}
    # Ancla de huecos del flujo global: ultima fecha de extracto en las filas
    # crudas. Sesion corta y cerrada ANTES de la descarga (pool 5+10).
    from app.core.database import SessionLocal
    from app.services.ibkr_connection_service import gap_request_plan, latest_imported_report_date

    with SessionLocal() as anchor_db:
        anchor = latest_imported_report_date(anchor_db, tenant_id)
    plan = gap_request_plan(anchor)
    if plan.capped:
        logger.warning(
            "sync_ibkr_flex: hueco superior a %s dias; se pide solo el periodo por defecto",
            365,
        )
    try:
        xml_text = _run(client.fetch_latest_xml(plan.from_date, plan.to_date))
    except Exception as exc:  # noqa: BLE001 - IBKRFlexError ya viene sin token
        return _handle_actor_error("sync_ibkr_flex", exc)
    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("sync_ibkr_flex", exc)
    try:
        result = IBKRImportService().import_flex_xml(
            db,
            xml_text,
            reconcile=True,
            expected_account_id=account_id,
            query_complete_attested=bool(
                get_settings().ibkr_flex_complete_query_id
                and get_settings().ibkr_flex_complete_query_id == get_settings().ibkr_flex_query_id
            ),
        )
        return {
            "actor": "sync_ibkr_flex",
            "status": result["status"],
            "positions_imported": result["positions_imported"],
            "cash_imported": result["cash_imported"],
            "trades_imported": result["trades_imported"],
            "rows_skipped": result["rows_skipped"],
            "row_errors": len(result["row_errors"]),
            "positions_closed": result["positions_closed"],
            "cash_removed": result["cash_removed"],
            "reconcile_blocked": result["reconcile_blocked"],
        }
    except IBKRPnlNotReadyError as exc:
        _rollback(db)
        # At most the actor's two retries, one hour apart. Each retry obtains
        # a new statement; no repeated polling of the incomplete report.
        from app.workers.rate_limit_retry import retries_exhausted

        if retries_exhausted():
            # Espera esperada, no fallo: sin otro Retry (iria a dead-letter);
            # el siguiente sync programado pide un extracto nuevo.
            logger.warning("sync_ibkr_flex: PyG de IBKR aun no disponible tras los reintentos; lo cubre el siguiente sync")
            return {"actor": "sync_ibkr_flex", "status": "error", "reason": "pnl_not_ready"}
        raise dramatiq.Retry("IBKR PyG aun no disponible; reintento en una hora", delay=3_600_000) from exc
    except IBKRImportError as exc:
        _rollback(db)
        return _failure("sync_ibkr_flex", exc)
    except Exception as exc:  # noqa: BLE001
        _rollback(db)
        return _handle_actor_error("sync_ibkr_flex", exc)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=15_000, queue_name="prices")
@_coalesce_on_success(
    "refresh_market_pipeline",
    lambda scope="tracked", **_: 50 * 60 if scope == "tracked" else 5 * 3600,
    ("tenant_id", "scope"),
)
def refresh_market_pipeline(
    tenant_id: int | None = None,
    user_id: str | None = None,
    scope: str = "tracked",
) -> dict[str, Any]:
    from app.services.market_refresh_service import (
        MarketRefreshService,
        PublicPriceProvider,
        YahooIntradayPriceProvider,
    )

    if scope not in ("tracked", "universe"):
        raise ValueError(f"scope de refresh_market_pipeline desconocido: {scope!r}")
    db = _session(tenant_id, user_id)
    # La sesion se abre ANTES de tomar el lease: _session() lanza
    # ValueError si el tenant no esta activo, y esa excepcion entre la
    # toma del lease y el try se escapaba sin pasar por el finally que
    # lo libera, dejando el lease retenido hasta su TTL.
    try:
        lease = acquire_job_lease(
            f"refresh_market_pipeline:{tenant_id}",
            ttl_seconds=3000,
            redis_url=_lease_redis_url(),
        )
    except Exception:
        # Si la adquisicion lanza (Redis caido, red, ...), la sesion abierta
        # justo arriba no puede quedar sin cerrar.
        db.close()
        raise
    if lease is None:
        db.close()
        return {
            "status": "skipped",
            "actor": "refresh_market_pipeline",
            "reason": "lease_held",
        }
    try:
        # Dos velocidades: cartera+watchlist+reglas de alerta activas cada
        # ciclo horario; el universo completo va en el job scope="universe"
        # de menor cadencia (scheduler). El screener sirve quotes en vivo
        # por su propia via de vendors, asi que su frescura no depende del
        # barrido de universo.
        companies = None if scope == "universe" else _price_tracked_companies(db)
        # Sin claves FMP/Finnhub en el worker, PublicPriceProvider no
        # escribe nada y el carril horario era un no-op silencioso: todo
        # quedaba al cierre oficial de la sesion anterior. Yahoo intradia
        # (sin clave, por lotes) es el respaldo real en ese caso.
        public = PublicPriceProvider()
        provider = (
            public
            if public.fmp.configured() or public.finnhub.configured()
            else YahooIntradayPriceProvider()
        )
        result = _run(
            MarketRefreshService(price_provider=provider).refresh(db, companies=companies)
        )
        return {"actor": "refresh_market_pipeline", "scope": scope, **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("refresh_market_pipeline", exc, tenant_id=tenant_id)
    finally:
        release_job_lease(f"refresh_market_pipeline:{tenant_id}", lease, redis_url=_lease_redis_url())
        db.close()


@dramatiq.actor(max_retries=1, min_backoff=30_000)
@_coalesce_on_success("refresh_portfolio_moves", 20 * 3600, ("tenant_id",), stale_after_seconds=None)
def refresh_portfolio_moves(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Digest the last completed session's closes (skips weekends) for one tenant."""
    from app.services.portfolio_moves_service import build_digest

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("refresh_portfolio_moves", exc, tenant_id=tenant_id)
    try:
        from app.services.daily_digest_alerts import last_session_date

        as_of = last_session_date(datetime.now(UTC).date())
        digest = build_digest(db, as_of)
        from app.services.daily_digest_alerts import emit_digest_alert

        try:
            emitted = emit_digest_alert(db, digest, as_of)
        except Exception as exc:
            _rollback(db)
            logger.exception("refresh_portfolio_moves: fallo emitiendo el resumen diario")
            # Digest construido pero aviso no emitido: parcial, nunca verde falso.
            return {
                "actor": "refresh_portfolio_moves",
                "status": "partial",
                "digest_id": digest.id,
                "coverage": digest.coverage,
                "digest_alert": "error",
                "alert_error": str(exc)[:200],
            }
        return {
            "actor": "refresh_portfolio_moves",
            "status": "ok",
            "digest_id": digest.id,
            "coverage": digest.coverage,
            "digest_alert": "emitted" if emitted is not None else "already_emitted",
            "digest_alert_id": emitted.id if emitted is not None else None,
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("refresh_portfolio_moves", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=60_000, time_limit=1_800_000,
              queue_name=FINNHUB_QUEUE_NAME)
@_coalesce_on_success("backfill_finnhub_profiles", 20 * 3600, ("tenant_id",))
def backfill_finnhub_profiles(
    tenant_id: int | None = None,
    user_id: str | None = None,
    max_companies: int = 300,
) -> dict[str, Any]:
    """PR-D resto: backfill presupuestado de perfiles Finnhub (quote +
    profile2) para el universo: nombre real, exchange, divisa, pais de
    domicilio y market_cap de proveedor fechado con la sesion de la quote.

    Presupuesto: como mucho `max_companies` companias por ejecucion, con
    cada llamada reservando su hueco en el pacer global compartido de
    Finnhub (~50/min entre TODOS los carriles; plan gratuito = 60/min). La
    marca de reanudacion es un Document ``finnhub_profile`` por compania;
    las respuestas vacias no se reconsultan en 30 dias. Nunca inventa datos:
    sin clave o sin respuesta queda contado, nada escrito. Un 429 propaga
    el cooldown compartido y reencola el resto de la pasada tras la ventana
    (mismo patron que refresh_valuation_metrics), en vez de martillear la
    cuota agotada.
    """
    from app.services.connectors.finnhub import finnhub_blocked_for
    from app.services.finnhub_profile_backfill import FinnhubProfileBackfill
    from app.workers.rate_limit_retry import retries_exhausted

    # Cooldown 429 compartido: reencolar tras la ventana en vez de ocupar un
    # hilo del carril finnhub haciendo llamadas condenadas al 429.
    blocked = finnhub_blocked_for()
    if blocked > 0:
        if retries_exhausted():
            # Otro Retry iria a dead-letter; el cron de manana retoma por el
            # Document de reanudacion de cada empresa pendiente.
            return {
                "status": "skipped",
                "actor": "backfill_finnhub_profiles",
                "reason": "rate_limited_retries_exhausted",
            }
        delay_ms = int(blocked * 1000) + _retry_jitter_ms()
        raise dramatiq.Retry(
            f"Finnhub en cooldown 429: reintento tras {delay_ms // 1000}s",
            delay=delay_ms,
        )

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("backfill_finnhub_profiles", exc, tenant_id=tenant_id)
    try:
        # BYOK pieza 6e: la pasada del tenant paga con SU clave de Finnhub
        # si la tiene guardada; si no, con la global del despliegue.
        tenant_api_key = None
        if tenant_id is not None:
            from app.services.tenant_provider_settings_service import resolve_provider_key

            tenant_api_key, _ns = resolve_provider_key(db, tenant_id, "finnhub", None)
        service = FinnhubProfileBackfill(api_key=tenant_api_key)
        try:
            result = service.backfill(db, max_companies=max_companies)
        finally:
            service.close()
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("backfill_finnhub_profiles", exc, tenant_id=tenant_id)
    finally:
        db.close()
    if result.get("reason") == "finnhub_429":
        # 429 a mitad de pasada: lo ya procesado tiene su Document y no se
        # repite; el resto se reencola tras la ventana marcada por el pacer.
        if retries_exhausted():
            return {"actor": "backfill_finnhub_profiles", **result}
        delay_seconds = result.get("retry_after_seconds") or finnhub_blocked_for() or 60.0
        delay_ms = int(delay_seconds * 1000) + _retry_jitter_ms()
        raise dramatiq.Retry(
            f"Finnhub 429 en backfill de perfiles: reintento tras {delay_ms // 1000}s",
            delay=delay_ms,
        )
    return {"actor": "backfill_finnhub_profiles", **result}


# Carril externa (2 hilos): backfill_sec_fundamentals dura 7,5-10,6 min por
# mensaje (medido por el Piloto el 18-nov: 2 backfills ocupaban los 2 hilos y
# refresh_valuation_metrics esperaba). Tope de UNA corrida SEC en vuelo con
# Redis disponible (fallback por proceso si falla). Evita que SEC monopolice
# ambos hilos; otros actores aun pueden ocupar el restante. Una copia con el
# hueco ocupado solo usa el hilo para reencolarse con retardo
# (sin gastar reintentos ni tocar time_limit). Tras SEC_BACKFILL_MAX_DEFERRALS
# se rinde y deja la pasada al siguiente tick diario.
SEC_BACKFILL_SLOT = "backfill_sec_fundamentals:slot"
SEC_BACKFILL_SLOT_TTL_SECONDS = 1_800 + 120  # time_limit del actor + margen
SEC_BACKFILL_DEFER_DELAY_MS = 90_000
SEC_BACKFILL_DEFER_JITTER_MS = 30_000
SEC_BACKFILL_MAX_DEFERRALS = 60


@dramatiq.actor(max_retries=2, min_backoff=60_000, time_limit=1_800_000,
              queue_name=EXTERNA_QUEUE_NAME)
@_coalesce_on_success("backfill_sec_fundamentals", 20 * 3600, ("tenant_id",))
def backfill_sec_fundamentals(
    tenant_id: int | None = None,
    user_id: str | None = None,
    max_companies: int = 100,
    deferrals: int = 0,
) -> dict[str, Any]:
    """Backfill presupuestado de fundamentales SEC (companyfacts) para el
    universo US del tenant. Medido en prod (19 oct 2026): solo 164/2.135
    companias tenian fundamentales SEC porque la ingesta era solo por
    demanda (ficha/tesis); ESEF y Finnhub profiles ya tenian su carril
    programado y SEC no. Anti-atasco: candidatas prefiltradas por la
    guarda de identidad sec_eligible y rotacion por ultimo intento
    persistido (skipped/error no se reintentan hasta 3d). Fallos contados,
    nunca inventados. Coste 0 EUR."""
    from app.services.sec_fundamentals_backfill import backfill_sec_fundamentals as _run

    slot = acquire_job_lease(
        SEC_BACKFILL_SLOT,
        ttl_seconds=SEC_BACKFILL_SLOT_TTL_SECONDS,
        redis_url=_lease_redis_url(),
    )
    if slot is None:
        if deferrals >= SEC_BACKFILL_MAX_DEFERRALS:
            return {
                "status": "skipped",
                "actor": "backfill_sec_fundamentals",
                "reason": "slot_busy_deferrals_exhausted",
                "deferrals": deferrals,
            }
        backfill_sec_fundamentals.send_with_options(
            kwargs={
                "tenant_id": tenant_id,
                "user_id": user_id,
                "max_companies": max_companies,
                "deferrals": deferrals + 1,
            },
            delay=SEC_BACKFILL_DEFER_DELAY_MS + _retry_jitter_ms(SEC_BACKFILL_DEFER_JITTER_MS),
        )
        return {
            "status": "skipped",
            "actor": "backfill_sec_fundamentals",
            "reason": "slot_busy_deferred",
            "deferrals": deferrals + 1,
        }
    try:
        try:
            db = _session(tenant_id, user_id)
        except Exception as exc:  # noqa: BLE001
            return _handle_actor_error("backfill_sec_fundamentals", exc, tenant_id=tenant_id)
        try:
            return {"actor": "backfill_sec_fundamentals", **_run(db, max_companies=max_companies)}
        except Exception as exc:
            _rollback(db)
            return _handle_actor_error("backfill_sec_fundamentals", exc, tenant_id=tenant_id)
        finally:
            db.close()
    finally:
        release_job_lease(SEC_BACKFILL_SLOT, slot, redis_url=_lease_redis_url())


@dramatiq.actor(max_retries=2, min_backoff=60_000, time_limit=600_000)
def seed_company_fundamentals(
    tenant_id: int | None = None,
    user_id: str | None = None,
    ticker: str = "",
) -> dict[str, Any]:
    """Siembra los fundamentales de una empresa en el tenant que la acaba de
    anadir a cartera o watchlist (los FinancialFact son por tenant: sin este
    carril el tenant nuevo veia «sin hechos persistidos» hasta pulsar
    «Refrescar SEC»). Misma fuente primaria que el boton (SEC companyfacts /
    snapshot ESEF local) y mismos contratos de veracidad; si el tenant ya
    tiene hechos no hace nada; un fallo del proveedor queda contado, nunca
    inventado.
    """
    from sqlalchemy import select as _select

    from app.models import Company
    from app.services.fundamentals_seed_service import seed_company_fundamentals as _seed

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("seed_company_fundamentals", exc, tenant_id=tenant_id)
    try:
        ticker = (ticker or "").strip().upper()
        company = db.scalar(_select(Company).where(Company.ticker == ticker))
        if company is None and "." in ticker:
            company = db.scalar(_select(Company).where(Company.ticker == ticker.split(".")[0]))
        if company is None:
            return {"actor": "seed_company_fundamentals", "status": "sin_company", "ticker": ticker}
        try:
            result = _seed(db, company)
        except Exception as exc:
            _rollback(db)
            logger.exception("seed fundamentals failed for %s", ticker)
            return {
                "actor": "seed_company_fundamentals",
                "status": "error",
                "ticker": ticker,
                "detail": str(exc)[:200],
            }
        return {"actor": "seed_company_fundamentals", **result}
    finally:
        db.close()


ESEF_REINGEST_CHUNK = 25


@dramatiq.actor(max_retries=2, min_backoff=60_000, time_limit=900_000)
@_coalesce_on_success("ingest_class_shares_outstanding", 6 * 86400, ("tenant_id",))
def ingest_class_shares_outstanding(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """shares_outstanding derivado (suma de clases dei ECSO) para filers
    multi-clase (todo emisor con CIK sin portada consolidada reciente;
    p. ej. META, GOOGL, BRK.B, ASTS): la SEC no consolida las
    clases en companyfacts, asi que sin este carril no tienen saldo de
    acciones y el market cap derivado (#1555) no puede calcularse.

    Idempotente (mismo periodo = no reescribe). CIK del Company; sin CIK o
    sin Company queda contado, nunca inventado.
    """
    from app.services.class_filer_eps_service import (
        backfill_class_shares_outstanding,
        class_cover_candidates,
    )

    # Igual que el resto de actores: la sesion se abre dentro del try para
    # que un ValueError permanente de _session (tenant ausente/inactivo)
    # quede clasificado por _handle_actor_error en vez de reventar crudo
    # (dramatiq lo reintentaria dos veces y acabaria en dead-letter sin
    # registro estructurado).
    try:
        db = _session(tenant_id, user_id)
        try:
            results: dict[str, str] = {}
            # General (regla «acciones-vigentes-v1»): todo emisor con CIK sin portada consolidada reciente, no una
            # lista por ticker.
            for company in class_cover_candidates(db):
                ticker = company.ticker
                try:
                    outcome = backfill_class_shares_outstanding(db, company, cik=company.cik)
                    db.commit()
                    results[ticker] = "ok" if outcome.written else f"skipped:{outcome.skipped_reason}"
                except Exception:
                    _rollback(db)
                    logger.exception("class shares ECSO failed for %s", ticker)
                    results[ticker] = "error"
            return {"actor": "ingest_class_shares_outstanding", "status": "ok", "results": results}
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error("ingest_class_shares_outstanding", exc, tenant_id=tenant_id)


# 429 de filings.xbrl.org en el build: 5 min, 10 min... (techo 1 h). El
# Retry-After del servidor manda si es mayor.
ESEF_RETRY_BASE_SECONDS = 300.0
ESEF_RETRY_CAP_SECONDS = 3600.0
# Snapshot global reutilizable durante la semana del cron (sab 6:30).
ESEF_SNAPSHOT_FRESH_DAYS = 5


def _esef_snapshot_fresh(base) -> bool:
    """True si manifest.json se construyo hace menos de ESEF_SNAPSHOT_FRESH_DAYS."""
    import json as _json
    from datetime import date as _date

    try:
        manifest = _json.loads((base / "manifest.json").read_text())
        built = _date.fromisoformat(str(manifest.get("fetched_at", ""))[:10])
    except (OSError, ValueError, TypeError, AttributeError):
        return False
    return 0 <= (_date.today() - built).days < ESEF_SNAPSHOT_FRESH_DAYS


@dramatiq.actor(max_retries=2, min_backoff=60_000, time_limit=1_800_000)
@_coalesce_on_success("refresh_esef_fundamentals", 6 * 86400, ("tenant_id", "phase", "cursor"))
def refresh_esef_fundamentals(
    tenant_id: int | None = None,
    user_id: str | None = None,
    phase: str = "build",
    cursor: int = 0,
) -> dict[str, Any]:
    """Re-ingesta ESEF semanal (emisores IBEX reviewed, gratis).

    Fase build: reconstruye los snapshots locales desde filings.xbrl.org
    (indice ESEF de XBRL International, sin key) con la misma logica del
    script build_esef_snapshots - el snapshot anterior era de 25-sep y no
    habia re-ingesta programada, asi que los fundamentales ESEF se quedaban
    congelados. Fase ingest: refresh_from_esef por emisor reviewed que
    exista como Company, en chunks auto-encolados. Los emisores sin snapshot
    o sin Company quedan contados, nunca inventados.
    """
    from sqlalchemy import select as _select

    from app.core.config import get_settings
    from app.models import Company
    from app.services.async_bridge import run_from_any_context

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("refresh_esef_fundamentals", exc, tenant_id=tenant_id)
    try:
        if phase == "build":
            base = get_settings().esef_snapshot_dir
            if not base:
                return {
                    "actor": "refresh_esef_fundamentals",
                    "status": "skipped",
                    "reason": "esef_snapshot_dir_not_configured",
                }
            import sys
            from datetime import date as _date
            from pathlib import Path as _Path

            scripts_dir = str(_Path(__file__).resolve().parents[2] / "scripts")
            if scripts_dir not in sys.path:
                sys.path.insert(0, scripts_dir)
            from build_esef_snapshots import _fetch_package as fetch_esef_package
            from build_esef_snapshots import build as build_esef

            from app.services.connectors.esef import EsefClient, EsefRateLimited

            if _esef_snapshot_fresh(_Path(base)):
                # El cron encola el job para todos los tenants a la vez y el
                # snapshot es global: solo el primero reconstruye; el resto
                # pasa a su ingesta sin volver a pedir filings.xbrl.org (N
                # builds simultaneos eran los 429 del dead-letter de prod).
                refresh_esef_fundamentals.send(tenant_id, user_id, phase="ingest", cursor=0)
                return {
                    "actor": "refresh_esef_fundamentals",
                    "status": "ok",
                    "phase": "build",
                    "reason": "snapshot_fresh",
                }
            try:
                manifest = run_from_any_context(
                    # ES + NL en un unico manifest (ASML reviewed; cada pais
                    # resuelve contra su tabla: CNMV / AFM-ESEF).
                    build_esef(
                        _Path(base),
                        ["ES", "NL"],
                        _date.today().isoformat(),
                        EsefClient(),
                        package_fetcher=fetch_esef_package,
                    )
                )
            except EsefRateLimited as exc:
                # 429 tras los reintentos en linea del cliente: reencolar con
                # espera larga creciente; en el ultimo intento se descarta
                # sin dead-letter (el cron de la semana siguiente lo repone).
                from app.workers.rate_limit_retry import retry_or_drop

                retry_or_drop(
                    "ESEF",
                    base=ESEF_RETRY_BASE_SECONDS,
                    cap=ESEF_RETRY_CAP_SECONDS,
                    # El cliente ya agoto sus reintentos cortos: la base es suelo.
                    retry_after=max(exc.retry_after, ESEF_RETRY_BASE_SECONDS),
                )
            refresh_esef_fundamentals.send(tenant_id, user_id, phase="ingest", cursor=0)
            return {
                "actor": "refresh_esef_fundamentals",
                "status": "ok",
                "phase": "build",
                "issuers": len(manifest.get("issuers", {})),
                "unresolved": len(manifest.get("unresolved", {})),
            }

        from app.services.esef_issuer_mapping import reviewed_tickers
        from app.services.financial_ingestion_service import (
            FinancialIngestionService,
        )

        tickers = reviewed_tickers()
        chunk = tickers[cursor : cursor + ESEF_REINGEST_CHUNK]
        service = FinancialIngestionService()
        results: dict[str, str] = {}
        for ticker in chunk:
            company = db.scalar(_select(Company).where(Company.ticker == ticker))
            if company is None:
                results[ticker] = "no_company"
                continue
            try:
                run_from_any_context(service.refresh_from_esef(db=db, company=company))
                db.commit()
                results[ticker] = "ok"
            except Exception as exc:  # snapshot ausente o hechos no importables
                _rollback(db)
                results[ticker] = f"error:{type(exc).__name__}"
        next_cursor = cursor + ESEF_REINGEST_CHUNK if cursor + ESEF_REINGEST_CHUNK < len(tickers) else None
        if next_cursor is not None:
            refresh_esef_fundamentals.send(tenant_id, user_id, phase="ingest", cursor=next_cursor)
        return {
            "actor": "refresh_esef_fundamentals",
            "status": "ok",
            "phase": "ingest",
            "cursor": cursor,
            "next_cursor": next_cursor,
            "reviewed_total": len(tickers),
            "results": results,
        }
    except dramatiq.Retry:
        raise
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("refresh_esef_fundamentals", exc, tenant_id=tenant_id)
    finally:
        db.close()


SPLIT_SYNC_UNIVERSE_CHUNK = 100


def split_sync_tickers(
    db: Session, scope: str, cursor: int = 0, chunk: int = SPLIT_SYNC_UNIVERSE_CHUNK
) -> tuple[list[str], int | None]:
    """Tickers a sincronizar y cursor del siguiente chunk (None = fin).

    tracked: cartera (Position.company_id) + watchlist (WatchItem.symbol).
    universe: todas las empresas, en chunks para respetar el presupuesto de
    peticiones a Yahoo/FMP."""
    from sqlalchemy import select as _select

    from app.core.tenancy import tenant_filters
    from app.models import Company, Position, WatchItem

    if scope == "tracked":
        company_ids = list(
            db.scalars(_select(Position.company_id).where(*tenant_filters(db, Position)).distinct()).all()
        )
        tickers = (
            set(db.scalars(_select(Company.ticker).where(Company.id.in_(company_ids))).all())
            if company_ids
            else set()
        )
        tickers |= {
            str(sym).upper()
            for sym in db.scalars(
                _select(WatchItem.symbol).where(*tenant_filters(db, WatchItem)).distinct()
            ).all()
        }
        return sorted(tickers), None
    tickers = list(db.scalars(_select(Company.ticker).order_by(Company.id)).all())
    chunk_tickers = tickers[cursor : cursor + chunk]
    next_cursor = cursor + chunk if cursor + chunk < len(tickers) else None
    return chunk_tickers, next_cursor


@dramatiq.actor(max_retries=2, min_backoff=30_000, queue_name=YAHOO_QUEUE_NAME)
@_coalesce_on_success("ingest_corporate_splits", 6 * 86400, ("tenant_id", "scope", "cursor"))
def ingest_corporate_splits(
    tenant_id: int | None = None,
    user_id: str | None = None,
    scope: str = "tracked",
    cursor: int = 0,
) -> dict[str, Any]:
    """Splits/reverse splits declarados (Yahoo; FMP de respaldo) -> CorporateAction.

    Sin estos hechos el modelo no puede expresar los recuentos historicos de
    acciones en unidades actuales y degrada el CAGR de acciones a N/D. Se
    programa semanal: tracked (cartera+watchlist) completo y universo en
    chunks auto-encolados. La ingesta es idempotente (dedup por fila).
    """
    from app.services.async_bridge import run_from_any_context
    from app.services.split_ingestion_service import SplitIngestionService

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_corporate_splits", exc, tenant_id=tenant_id)
    try:
        tickers, next_cursor = split_sync_tickers(db, scope, cursor, chunk=SPLIT_SYNC_UNIVERSE_CHUNK)
        service = SplitIngestionService()
        results, failed = [], []
        for ticker in tickers:
            try:
                results.append(run_from_any_context(service.sync_company(db, ticker=ticker)))
            except Exception as exc:
                # Un ticker que revienta al guardar ya no corta el resto del
                # chunk (ni el auto-encolado del siguiente); lo transitorio
                # (BD o red caidas) relanza para que Dramatiq reintente.
                if _is_transient(exc):
                    raise
                _rollback(db)
                failed.append(ticker)
                logger.warning("ingest_corporate_splits: %s fallo: %s", ticker, type(exc).__name__)
        if next_cursor is not None:
            ingest_corporate_splits.send(tenant_id, user_id, scope=scope, cursor=next_cursor)
        return {
            "actor": "ingest_corporate_splits",
            "status": "ok",
            "scope": scope,
            "cursor": cursor,
            "next_cursor": next_cursor,
            "companies": len(results),
            "synced": sum(1 for r in results if r["status"] == "ok"),
            "unavailable": sum(1 for r in results if r["status"] == "unavailable"),
            "unknown": sum(1 for r in results if r["status"] == "unknown_company"),
            "failed": failed,
            "inserted": sum(r.get("inserted", 0) for r in results),
            "existing": sum(r.get("existing", 0) for r in results),
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_corporate_splits", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, queue_name=YAHOO_QUEUE_NAME)
@_coalesce_on_success("sync_portfolio_dividends", 20 * 3600, ("tenant_id",))
def sync_portfolio_dividends(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Ingesta diaria de dividendos declarados de las posiciones abiertas (Yahoo, FMP de respaldo)."""
    from app.services.async_bridge import run_from_any_context
    from app.services.dividend_ingestion_service import DividendIngestionService

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("sync_portfolio_dividends", exc, tenant_id=tenant_id)
    try:
        result = run_from_any_context(DividendIngestionService().sync_portfolio(db))
        return {
            "actor": "sync_portfolio_dividends",
            "status": "ok",
            "companies": result["companies"],
            "synced": result["synced"],
            "unavailable": result["unavailable"],
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("sync_portfolio_dividends", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, queue_name="prices")
@_coalesce_on_success("refresh_portfolio_prices_intraday", 12 * 60, ("tenant_id", "european_morning"))
def refresh_portfolio_prices_intraday(
    tenant_id: int | None = None,
    user_id: str | None = None,
    european_morning: bool = False,
) -> dict[str, Any]:
    """Refresco intradia (15 min, Yahoo): cartera + watchlist + alertas.

    Antes solo posiciones: la watchlist de Inicio quedaba al cierre
    oficial de la sesion anterior (datos del dia anterior en sesion).
    Las empresas con reglas de alerta activas entran tambien
    (_price_tracked_companies, el mismo alcance del carril horario):
    fuera de cartera/watchlist su spot de hoy dependia solo del
    refresco horario FMP/Finnhub, y si ese proveedor no daba precio
    (cuota, breaker) la regla de variacion evaluaba el cierre de ayer
    durante toda la sesion sin disparar con el movimiento intradia.
    Una sola descarga por lote (Yahoo agrupa y trocea de 100 en 100).
    """
    from app.services.market_refresh_service import (
        MarketRefreshService,
        YahooIntradayPriceProvider,
    )

    db = _session(tenant_id, user_id)
    # La sesion se abre ANTES de tomar el lease: _session() lanza
    # ValueError si el tenant no esta activo, y esa excepcion entre la
    # toma del lease y el try se escapaba sin pasar por el finally que
    # lo libera, dejando el lease retenido hasta su TTL.
    try:
        lease = acquire_job_lease(
            f"refresh_portfolio_prices_intraday:{tenant_id}",
            ttl_seconds=900,
            redis_url=_lease_redis_url(),
        )
    except Exception:
        # Si la adquisicion lanza (Redis caido, red, ...), la sesion abierta
        # justo arriba no puede quedar sin cerrar.
        db.close()
        raise
    if lease is None:
        db.close()
        return {
            "status": "skipped",
            "actor": "refresh_portfolio_prices_intraday",
            "reason": "lease_held",
        }
    try:
        companies = _price_tracked_companies(db)
        if european_morning:
            from app.services.market_calendar import exchange_for_ticker, session_bounds
            from app.services.propicks_price_service import yahoo_symbol

            now = datetime.now(UTC)
            # Un mensaje retrasado no debe duplicar el barrido de las 13 UTC.
            if now.hour >= 13:
                return {
                    "status": "skipped",
                    "actor": "refresh_portfolio_prices_intraday",
                    "reason": "outside_morning_window",
                }
            open_markets = {
                market for market in ("XMAD", "XLON")
                if (bounds := session_bounds(market, now.date())) and bounds[0] <= now < bounds[1]
            }
            companies = [c for c in companies if exchange_for_ticker(yahoo_symbol(c)) in open_markets]
            if not companies:
                return {
                    "status": "skipped",
                    "actor": "refresh_portfolio_prices_intraday",
                    "reason": "no_open_european_listings",
                }
        if not companies:
            return {
                "actor": "refresh_portfolio_prices_intraday",
                "status": "skipped",
                "reason": "no_tracked_companies",
            }
        result = _run(
            MarketRefreshService(price_provider=YahooIntradayPriceProvider()).refresh(db, companies=companies)
        )
        return {"actor": "refresh_portfolio_prices_intraday", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("refresh_portfolio_prices_intraday", exc, tenant_id=tenant_id)
    finally:
        release_job_lease(
            f"refresh_portfolio_prices_intraday:{tenant_id}",
            lease,
            redis_url=_lease_redis_url(),
        )
        db.close()


# Precios ProPicks: yfinance va simbolo a simbolo (~1-2 s cada uno) y el
# universo llega a 500 aprobadas: 8-17 min, mas que los 10 min por defecto
# (TimeLimitExceeded en prod, 1-nov). Limite explicito de 30 min, como
# propicks_radar_scan en la misma cola, y presupuesto de 20 min con tandas
# confirmadas: el corte no pierde lo ya descargado.
PROPICKS_PRICES_TIME_LIMIT_MS = 30 * 60 * 1000
PROPICKS_PRICES_BUDGET_SECONDS = 20 * 60

# Slot GLOBAL de una sola corrida (patron SEC_BACKFILL_SLOT): el scheduler
# encola una copia por tenant a las 22:00 UTC y worker-alerts solo tiene
# 2 hilos para alerts+computed, asi que con >=2 tenants ambas copias
# (hasta 20 min de presupuesto cada una) ocupaban los dos hilos y las
# alertas y el resto de computed esperaban en ready hasta que el
# queue watchdog marcaba degraded (2026-12-12 22:16 UTC). El supuesto
# "el otro hilo sigue libre" solo vale con un tenant. Con el slot, como
# mucho un hilo corre este actor y el otro queda para alerts; la copia
# de otro tenant se reencola con retardo (no se pierde: su momentum es
# por tenant) sin gastar reintentos. Tras el tope de aplazamientos se
# rinde y deja el refresco al siguiente tick diario. Apagable sin
# desplegar codigo con PROPICKS_PRICES_GLOBAL_SLOT_ENABLED=0 (vuelve el
# paralelismo por tenant anterior).
PROPICKS_PRICES_SLOT = "refresh_propicks_prices:slot"
PROPICKS_PRICES_SLOT_TTL_SECONDS = PROPICKS_PRICES_TIME_LIMIT_MS // 1000 + 120
PROPICKS_PRICES_DEFER_DELAY_MS = 90_000
PROPICKS_PRICES_DEFER_JITTER_MS = 30_000
PROPICKS_PRICES_MAX_DEFERRALS = 40


def _propicks_prices_global_slot_enabled() -> bool:
    return os.getenv("PROPICKS_PRICES_GLOBAL_SLOT_ENABLED", "1").strip().lower() not in {
        "0",
        "false",
        "off",
        "no",
    }


@dramatiq.actor(max_retries=1, min_backoff=30_000, time_limit=PROPICKS_PRICES_TIME_LIMIT_MS,
                queue_name=COMPUTED_QUEUE_NAME)
@_coalesce_on_success("refresh_propicks_prices", 6 * 3600, ("tenant_id",), bypass_arg="scheduled")
def refresh_propicks_prices(
    tenant_id: int | None = None,
    user_id: str | None = None,
    scheduled: bool = False,
    deferrals: int = 0,
) -> dict[str, Any]:
    """F2: precios diarios yfinance + momentum para el top-N del ultimo run."""
    from app.services.propicks_price_service import refresh_propicks_prices as _refresh

    db = _session(tenant_id, user_id)
    # La sesion se abre ANTES de tomar los leases: _session() lanza
    # ValueError si el tenant no esta activo, y esa excepcion entre la
    # toma del lease y el try se escapaba sin pasar por el finally que
    # lo libera, dejando el lease retenido hasta su TTL.
    slot = None
    try:
        if _propicks_prices_global_slot_enabled():
            slot = acquire_job_lease(
                PROPICKS_PRICES_SLOT,
                ttl_seconds=PROPICKS_PRICES_SLOT_TTL_SECONDS,
                redis_url=_lease_redis_url(),
            )
            if slot is None:
                if deferrals >= PROPICKS_PRICES_MAX_DEFERRALS:
                    db.close()
                    return {
                        "status": "skipped",
                        "actor": "refresh_propicks_prices",
                        "reason": "slot_busy_deferrals_exhausted",
                        "deferrals": deferrals,
                    }
                refresh_propicks_prices.send_with_options(
                    kwargs={
                        "tenant_id": tenant_id,
                        "user_id": user_id,
                        "scheduled": scheduled,
                        "deferrals": deferrals + 1,
                    },
                    delay=PROPICKS_PRICES_DEFER_DELAY_MS
                    + _retry_jitter_ms(PROPICKS_PRICES_DEFER_JITTER_MS),
                )
                db.close()
                return {
                    "status": "skipped",
                    "actor": "refresh_propicks_prices",
                    "reason": "slot_busy_deferred",
                    "deferrals": deferrals + 1,
                }
        lease = acquire_job_lease(
            f"refresh_propicks_prices:{tenant_id}",
            ttl_seconds=3600,
            redis_url=_lease_redis_url(),
        )
    except Exception:
        # Si la adquisicion lanza (Redis caido, red, ...), la sesion abierta
        # justo arriba no puede quedar sin cerrar ni el slot retenido.
        if slot is not None:
            release_job_lease(PROPICKS_PRICES_SLOT, slot, redis_url=_lease_redis_url())
        db.close()
        raise
    if lease is None:
        if slot is not None:
            release_job_lease(PROPICKS_PRICES_SLOT, slot, redis_url=_lease_redis_url())
        db.close()
        return {
            "status": "skipped",
            "actor": "refresh_propicks_prices",
            "reason": "lease_held",
        }
    try:
        result = _refresh(db, budget_seconds=PROPICKS_PRICES_BUDGET_SECONDS)
        return {"actor": "refresh_propicks_prices", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("refresh_propicks_prices", exc, tenant_id=tenant_id)
    finally:
        release_job_lease(f"refresh_propicks_prices:{tenant_id}", lease, redis_url=_lease_redis_url())
        if slot is not None:
            release_job_lease(PROPICKS_PRICES_SLOT, slot, redis_url=_lease_redis_url())
        db.close()


@dramatiq.actor(max_retries=1, min_backoff=60_000, time_limit=1_800_000,
              queue_name=COMPUTED_QUEUE_NAME)
@_coalesce_on_success("propicks_radar_scan", 6 * 3600, ok_statuses=("completed",), bypass_arg="scheduled")
def propicks_radar_scan(
    tenant_id: int | None = None,
    user_id: str | None = None,
    scheduled: bool = False,
) -> dict[str, Any]:
    """Radar ProPicks+DCA: barrido acotado y resumible del universo.

    Escritor explicito de snapshots PUBLICOS de precio (nico-v2). Sin red,
    sin LLM y SIN outbox de alertas: no comparte cola con el evaluador DCA
    de watchlist. El lease es global (datos publicos, no de tenant) y el
    cursor por dia hace seguro reanudar tras un fallo o un corte de
    presupuesto: un lote incompleto nunca marca el dia como cubierto.
    """
    from app.services.propicks_radar_job import run_radar_scan

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("propicks_radar_scan", exc, tenant_id=tenant_id)
    try:
        lease = acquire_job_lease(
            "propicks_radar_scan",
            ttl_seconds=3600,
            redis_url=_lease_redis_url(),
        )
    except Exception:
        db.close()
        raise
    if lease is None:
        db.close()
        return {
            "status": "skipped",
            "actor": "propicks_radar_scan",
            "reason": "lease_held",
        }
    try:
        result = run_radar_scan(db)
        return {"actor": "propicks_radar_scan", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("propicks_radar_scan", exc, tenant_id=tenant_id)
    finally:
        release_job_lease("propicks_radar_scan", lease, redis_url=_lease_redis_url())
        db.close()


# Tanda por corrida: 5 min dentro del time_limit de 1 h (55 min de margen para
# la empresa en vuelo; el limite queda como red de seguridad). Agotada, sigue
# en otro mensaje con cursor que entra al FINAL de la cola externa: con 13
# tenants cada uno avanza una tanda por vuelta en vez de que el primero ocupe
# un hilo 50 min y los demas esperen su turno entero (cola medida 18-nov:
# 13 listas, la mas vieja a 61 min). Lo ya hecho no se repite: cursor en Redis
# y cache fresca de 24 h.
VALUATION_TIME_BUDGET_SECONDS = 5 * 60
# Espera de la continuacion: solo debe pasar tras soltar el lease y el claim
# del coalescer (ambos se liberan al devolver "partial", en milisegundos).
VALUATION_CONTINUATION_DELAY_MS = 15_000
VALUATION_CONTINUATION_JITTER_MS = 5_000


@dramatiq.actor(max_retries=1, min_backoff=30_000, time_limit=3_600_000,
              queue_name=EXTERNA_QUEUE_NAME)
@_coalesce_on_success("refresh_valuation_metrics", 20 * 3600, ("tenant_id",), stale_after_seconds=None)
def refresh_valuation_metrics(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Metricas de valoracion (P/B, yield TTM) de todo el universo del tenant.

    time_limit de 1 h: sin limite, una corrida lenta (universo grande con
    pacing ~50/min sobre Finnhub) ocupaba un hilo del carril externa durante
    horas (31-oct: 2 corridas sosteniendo 7.617 pendientes en default). Si el
    limite mata la corrida, el cursor en Redis la reanuda por el ultimo
    ticker comprometido y la cache de 24h no repite lo fresco: cortar no
    rehace trabajo.

    Corre tras los cierres oficiales; mismo patron de lease que
    refresh_propicks_prices. Las fuentes (yfinance/Finnhub) son las por
    defecto del servicio; en tests se inyectan fixtures.
    """
    from app.services.connectors.finnhub import finnhub_blocked_for
    from app.services.valuation_metrics_service import (
        ValuationUniverseRateSuspended,
    )
    from app.services.valuation_metrics_service import (
        refresh_valuation_metrics as _refresh,
    )

    # Breaker compartido: si Finnhub cerro la ventana (429), el actor se
    # reencola tras el Retry-After en vez de ocupar un hilo de default
    # martilleando (medido 31-oct-2026: 2 corridas asi bloqueaban los 2
    # hilos de la cola default con 1.077 HTTP 429 en 10 min).
    from app.workers.rate_limit_retry import retries_exhausted

    blocked = finnhub_blocked_for()
    if blocked > 0:
        if retries_exhausted():
            # Otro Retry iria a dead-letter: el cursor (si lo hay) sigue en
            # Redis y la corrida de manana reanuda desde el.
            return {
                "status": "skipped",
                "actor": "refresh_valuation_metrics",
                "reason": "rate_limited_retries_exhausted",
            }
        delay_ms = int(blocked * 1000) + _retry_jitter_ms()
        raise dramatiq.Retry(
            f"Finnhub en cooldown 429: reintento tras {delay_ms // 1000}s",
            delay=delay_ms,
        )

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("refresh_valuation_metrics", exc, tenant_id=tenant_id)
    try:
        lease = acquire_job_lease(
            f"refresh_valuation_metrics:{tenant_id}",
            ttl_seconds=3600,
            redis_url=_lease_redis_url(),
        )
    except Exception:
        db.close()
        raise
    if lease is None:
        db.close()
        return {
            "status": "skipped",
            "actor": "refresh_valuation_metrics",
            "reason": "lease_held",
        }
    cursor_key = f"valuation_metrics:cursor:{tenant_id}"
    try:
        client = _redis_client()
    except Exception:  # noqa: BLE001 - fail-open: sin cursor, corrida entera
        client = None
    cursor: str | None = None
    if client is not None:
        try:
            raw = client.get(cursor_key)
            cursor = raw.decode() if isinstance(raw, bytes) else raw
        except Exception:  # noqa: BLE001 - sonda best-effort
            cursor = None
    from app.services.ticker_news_lane import Deadline
    from app.services.valuation_metrics_service import ValuationTimeBudgetExhausted

    try:
        result = _refresh(db, start_after_ticker=cursor, deadline=Deadline(VALUATION_TIME_BUDGET_SECONDS))
        if client is not None and cursor is not None:
            try:
                client.delete(cursor_key)
            except Exception:  # noqa: BLE001 - expira por TTL solo
                logger.warning("valuation cursor: delete Redis fallo; expira por TTL", exc_info=True)
        return {"actor": "refresh_valuation_metrics", **result}
    except ValuationUniverseRateSuspended as exc:
        # Suspender con cursor: la corrida siguiente reanuda DESPUES del
        # ultimo ticker completado, no repite el universo ya hecho.
        _rollback(db)
        if client is not None and exc.last_completed_ticker:
            try:
                client.set(cursor_key, exc.last_completed_ticker, ex=20 * 3600)
            except Exception:  # noqa: BLE001 - expira por TTL solo
                logger.warning("valuation cursor: no se pudo guardar el cursor en Redis; expira por TTL", exc_info=True)
        if retries_exhausted():
            return {
                "status": "skipped",
                "actor": "refresh_valuation_metrics",
                "reason": "rate_limited_retries_exhausted",
                "cursor": exc.last_completed_ticker,
            }
        delay_seconds = exc.retry_after or finnhub_blocked_for() or 60.0
        delay_ms = int(delay_seconds * 1000) + _retry_jitter_ms()
        raise dramatiq.Retry(
            f"Finnhub 429 en universo (cursor {exc.last_completed_ticker!r}): "
            f"reintento tras {delay_ms // 1000}s",
            delay=delay_ms,
        ) from exc
    except ValuationTimeBudgetExhausted as exc:
        # Presupuesto agotado (antes: TimeLimit a mitad y reintento desde
        # cero hasta dead-letter). Cursor + continuacion en un mensaje nuevo
        # tras soltar el lease; lo hecho ya esta confirmado por empresa.
        if client is not None and exc.last_completed_ticker:
            try:
                client.set(cursor_key, exc.last_completed_ticker, ex=20 * 3600)
            except Exception:  # noqa: BLE001 - sin cursor la cache de 24h evita repetir
                logger.warning("valuation cursor: no se pudo guardar el cursor en Redis", exc_info=True)
        refresh_valuation_metrics.send_with_options(
            kwargs={"tenant_id": tenant_id, "user_id": user_id},
            delay=VALUATION_CONTINUATION_DELAY_MS + _retry_jitter_ms(VALUATION_CONTINUATION_JITTER_MS),
        )
        return {
            "status": "partial",
            "actor": "refresh_valuation_metrics",
            "reason": "time_budget",
            "cursor": exc.last_completed_ticker,
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("refresh_valuation_metrics", exc, tenant_id=tenant_id)
    finally:
        release_job_lease(f"refresh_valuation_metrics:{tenant_id}", lease, redis_url=_lease_redis_url())
        db.close()


# Embudo ocupado != fallo: execute_run toma un candado advisory GLOBAL
# (el universo es publico) y cada tenant persiste su propio run, asi que
# a las 21:30 UTC las copias por tenant corren en serie (~21-43 s cada
# una, medidos A11/prod) y la que llega mientras otra corre recibe
# ProPickRunBusy. Antes eso pasaba por _handle_actor_error -> Retry de
# 120 s que QUEMABA el unico reintento del actor (max_retries=1): si al
# reintentar habia otro embudo en curso, la copia iba a dead-letter
# (computed.XQ) y ese tenant perdia el run del dia. Patron ya usado por
# refresh_propicks_prices/SEC: reencolar con retardo sin gastar
# reintentos, con tope de aplazamientos; agotado, lo repone el tick
# diario. El hilo se libera al instante en ambos casos.
PROPICKS_FUNNEL_DEFER_DELAY_MS = 90_000
PROPICKS_FUNNEL_DEFER_JITTER_MS = 30_000
PROPICKS_FUNNEL_MAX_DEFERRALS = 40


@dramatiq.actor(max_retries=1, min_backoff=30_000, time_limit=600_000,
                queue_name=COMPUTED_QUEUE_NAME)
def run_propicks_funnel(
    tenant_id: int | None = None,
    user_id: str | None = None,
    deferrals: int = 0,
) -> dict[str, Any]:
    """Run diario del embudo completo (F1): seleccion vigente cada dia.

    Antes solo existia el POST manual /api/propicks/runs: la pantalla de
    Seleccion IA mostraba el ultimo run manual (podia tener semanas) y el
    refresco de precios heredaba un top-N viejo. Persiste ranks hasta 100
    para que el refresco de precios cubra tambien la banda de las joyas.
    """
    from app.services.propicks_funnel_service import ProPickRunBusy, execute_run

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("run_propicks_funnel", exc, tenant_id=tenant_id)
    try:
        # reuse_same_day: reintento/re-encolado no persiste otro universo.
        run = execute_run(db, top_n=100, reuse_same_day=True)
        # Bootstrap del track record: el congelado mensual corre el dia 1, asi
        # que un despliegue a mitad de mes dejaba propick_snapshots vacio
        # hasta el mes siguiente. freeze_monthly_snapshot es idempotente: el
        # primer congelado del mes gana y lleva su as_of real.
        from app.services.propicks_snapshot_service import freeze_monthly_snapshot

        snapshot = freeze_monthly_snapshot(db)
        return {
            "actor": "run_propicks_funnel",
            "run_id": run.id,
            "passed_count": run.passed_count,
            "top_n": run.top_n,
            "snapshot_month": snapshot.month if snapshot else None,
        }
    except ProPickRunBusy:
        # Otro embudo (manual u otro tenant) en curso: aplazar sin
        # gastar el reintento del actor (ver constantes arriba). No hay
        # nada que rollbackear: el candado se rechaza antes de escribir.
        if deferrals >= PROPICKS_FUNNEL_MAX_DEFERRALS:
            return {
                "status": "skipped",
                "actor": "run_propicks_funnel",
                "reason": "funnel_busy_deferrals_exhausted",
                "deferrals": deferrals,
            }
        run_propicks_funnel.send_with_options(
            kwargs={
                "tenant_id": tenant_id,
                "user_id": user_id,
                "deferrals": deferrals + 1,
            },
            delay=PROPICKS_FUNNEL_DEFER_DELAY_MS
            + _retry_jitter_ms(PROPICKS_FUNNEL_DEFER_JITTER_MS),
        )
        return {
            "status": "skipped",
            "actor": "run_propicks_funnel",
            "reason": "funnel_busy_deferred",
            "deferrals": deferrals + 1,
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("run_propicks_funnel", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=COMPUTED_QUEUE_NAME)
def freeze_propicks_snapshot(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Snapshot mensual congelado (point-in-time) del embudo ProPicks."""
    from app.services.propicks_snapshot_service import freeze_monthly_snapshot

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("freeze_propicks_snapshot", exc, tenant_id=tenant_id)
    try:
        row = freeze_monthly_snapshot(db)
        return {
            "actor": "freeze_propicks_snapshot",
            "month": row.month if row else None,
            "passed_count": row.passed_count if row else 0,
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("freeze_propicks_snapshot", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=600_000,
                queue_name=COMPUTED_QUEUE_NAME)
def ingest_spy_daily(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Ingesta diaria de la serie SPY (Yahoo, gratis) en benchmark_prices.

    benchmark_prices es dato GLOBAL (unique symbol+date, sin tenant):
    el scheduler encola una sola copia (enqueue_once, patron
    ingest_news_strip_etfs_daily) y este lease global frena duplicados
    manuales/re-encolados. Antes: una descarga Yahoo de 1 ano por
    tenant a las 22:40 UTC en el carril computed de 2 hilos, solapada
    con el refresco de precios ProPicks de las 22:00.
    """
    from app.services.propicks_track_record_service import ingest_spy_prices

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_spy_daily", exc, tenant_id=tenant_id)
    try:
        lease = acquire_job_lease(
            "ingest_spy_daily", ttl_seconds=3600, redis_url=_lease_redis_url()
        )
    except Exception:
        db.close()
        raise
    if lease is None:
        db.close()
        return {"status": "skipped", "actor": "ingest_spy_daily", "reason": "lease_held"}
    try:
        result = ingest_spy_prices(db)
        return {"actor": "ingest_spy_daily", **result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_spy_daily", exc, tenant_id=tenant_id)
    finally:
        release_job_lease("ingest_spy_daily", lease, redis_url=_lease_redis_url())
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, queue_name=YAHOO_QUEUE_NAME)
def ingest_news_strip_etfs_daily(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Cierres diarios Yahoo de los ETFs de la tira de noticias (UFO, NASA, JEDI).

    Dato global en benchmark_prices: el scheduler lo encola una sola vez
    (enqueue_once), no por tenant.
    """
    from app.services.news_strip_etf_prices import ingest_strip_etf_prices

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_news_strip_etfs_daily", exc, tenant_id=tenant_id)
    try:
        result = ingest_strip_etf_prices(db)
        return {"actor": "ingest_news_strip_etfs_daily", "etfs": result}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_news_strip_etfs_daily", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, queue_name=EXTERNA_QUEUE_NAME)
def ingest_dtb3_daily(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Serie DTB3 diaria (FRED publico, sin clave) en benchmark_prices.

    Dato global sin tenant: el scheduler la encola una sola vez
    (enqueue_once, lun-vie tras el cierre US) y el lease global frena
    duplicados. Sin esta corrida programada el panel del Strategy Lab
    se quedaba sin DTB3 (los ETFs entraban a mano y nadie encolaba esto),
    y Estrategia declaraba que no habia auditoria posible.
    """
    from app.services.benchmark_etf_ingest import ingest_dtb3

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_dtb3_daily", exc, tenant_id=tenant_id)
    try:
        lease = acquire_job_lease(
            "ingest_dtb3_daily", ttl_seconds=3600, redis_url=_lease_redis_url()
        )
    except Exception:
        db.close()
        raise
    if lease is None:
        db.close()
        return {"status": "skipped", "actor": "ingest_dtb3_daily", "reason": "lease_held"}
    try:
        return {"actor": "ingest_dtb3_daily", **ingest_dtb3(db)}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_dtb3_daily", exc, tenant_id=tenant_id)
    finally:
        release_job_lease("ingest_dtb3_daily", lease, redis_url=_lease_redis_url())
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, queue_name=EXTERNA_QUEUE_NAME)
def ingest_benchmark_etfs(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """ETFs del Strategy Lab (Tiingo BYOK) y T-bill DTB3 (FRED) en benchmark_prices.

    Sin cron ni flag: solo corre si alguien lo encola (clave BYOK). DTB3
    ya no depende de este actor: va a diario en ingest_dtb3_daily.
    """
    from app.services.benchmark_etf_ingest import ingest_benchmark_series

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_benchmark_etfs", exc, tenant_id=tenant_id)
    try:
        assert tenant_id is not None
        return {"actor": "ingest_benchmark_etfs", **ingest_benchmark_series(db, tenant_id)}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_benchmark_etfs", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=60_000, time_limit=3_600_000, queue_name=EXTERNA_QUEUE_NAME)
def ingest_twelvedata_fx(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """EUR/USD 1min y XAU/USD 1h (Twelve Data Basic, clave BYOK del tenant) en market_bars.

    Sin cron ni flag: solo corre si alguien lo encola. Uso personal.
    """
    from app.services.twelvedata_fx_ingest import ingest_twelvedata_fx as _ingest

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("ingest_twelvedata_fx", exc, tenant_id=tenant_id)
    try:
        assert tenant_id is not None
        return {"actor": "ingest_twelvedata_fx", **_ingest(db, tenant_id)}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("ingest_twelvedata_fx", exc, tenant_id=tenant_id)
    finally:
        db.close()


def _official_close_session_key() -> str:
    """Last completed US session, never today's still-open session."""
    from datetime import UTC, datetime

    from app.services.market_close_sync import last_completed_us_session

    return last_completed_us_session(datetime.now(UTC)).isoformat()


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=3_600_000, queue_name="official-closes")
def sync_official_closes(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """One global download; legacy per-tenant default messages stay harmless.

    Strict distributed lock: Redis failure retries instead of local fallback.
    Success survives lock release, so queued legacy duplicates skip too.
    """
    from app.services.market_close_sync import MIN_TARGET_COVERAGE
    from app.services.market_close_sync import sync_official_closes as _sync

    client = _redis_client()
    if client is None:
        raise RuntimeError("Redis required for global official closes")
    lock = "cavaai:job-lease:sync_official_closes:global"
    session_key = _official_close_session_key()
    # Preserve existing markers; an operator backs up and clears any known
    # false positive explicitly after this fix is deployed.
    done = "cavaai:official-closes:done:" + session_key
    attempts = "cavaai:official-closes:attempts:" + session_key
    token = uuid.uuid4().hex
    acquired = False
    db = None
    try:
        acquired = bool(client.set(lock, token, nx=True, ex=3900))
        if not acquired:
            return {"status": "skipped", "reason": "lease_held"}
        if client.get(done):
            return {"status": "skipped", "reason": "session_already_synced"}
        # Three full downloads per six-hour window, shared across tenants.
        # Old capped counters start a cooldown without downloading immediately.
        # A partial session can recover later, but queued duplicates cannot
        # turn a holiday/provider failure into an unbounded bulk-download loop.
        import time

        cooldown_key = "cavaai:official-closes:cooldown-start:" + session_key
        now_seconds = int(time.time())
        tried = int(client.get(attempts) or 0)
        if tried >= 3:
            started = client.get(cooldown_key)
            if started is None:
                client.set(cooldown_key, str(now_seconds), ex=7 * 86400)
                started = str(now_seconds)
            remaining = max(0, 6 * 3600 - (now_seconds - int(started)))
            if remaining:
                return {
                    "status": "skipped",
                    "reason": "session_attempt_cooldown",
                    "attempts": tried,
                    "target_date": session_key,
                    "retry_after_seconds": remaining,
                }
            tried = 0
        client.set(attempts, str(tried + 1), ex=7 * 86400)
        if tried + 1 >= 3:
            client.set(cooldown_key, str(now_seconds), ex=7 * 86400)
        db = _session(tenant_id, user_id)
        result = _sync(db)
        logger.info(
            "official_closes_result session=%s status=%s target_covered=%s "
            "with_symbol=%s target_coverage=%s failed_chunks=%s target_missing=%s",
            session_key,
            result.get("status"),
            result.get("target_covered"),
            result.get("with_symbol"),
            result.get("target_coverage"),
            result.get("failed_chunks"),
            result.get("target_missing"),
        )
        if (
            result.get("status") == "ok"
            and result.get("target_coverage", 0) >= MIN_TARGET_COVERAGE
            and result.get("target_date") == session_key
        ):
            client.set(done, "1", ex=7 * 86400)
        return {"actor": "sync_official_closes", **result}
    except Exception:
        if db is not None:
            _rollback(db)
        raise
    finally:
        if db is not None:
            db.close()
        if acquired:
            client.eval(_RELEASE_LEASE_LUA, 1, lock, token)
        client.close()


def _run_dca_evaluation(
    actor: str,
    tenant_id: int | None,
    user_id: str | None,
    *,
    review_savings: bool,
) -> dict[str, Any]:
    """Cuerpo compartido de las pasadas DCA (cierre diario y premercado).

    Con el mercado abierto (premercado/sesion/post) el nivel del periodo en
    formacion incorpora el precio actual etiquetado; con el mercado cerrado la
    misma pasada confirma con cierres (los guardarrailes del servicio deciden).
    """
    from app.core.config import get_settings
    from app.services.dca_signal_service import evaluate_watchlist

    if not get_settings().dca_evaluation_enabled:
        return {"status": "skipped", "actor": actor, "reason": "disabled"}
    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error(actor, exc, tenant_id=tenant_id)
    try:
        lease = acquire_job_lease(
            f"evaluate_dca_signals:{tenant_id}",
            ttl_seconds=1800,
            redis_url=_lease_redis_url(),
        )
    except Exception:
        db.close()
        raise
    if lease is None:
        db.close()
        return {"status": "skipped", "actor": actor, "reason": "lease_held"}
    from app.services import dca_run_log

    run = dca_run_log.start_run(db, "scheduler")
    try:
        # Pasada diaria: no evalua tickers cuya bolsa no abrio el dia del cierre.
        summary = evaluate_watchlist(db, skip_closed_markets=True)
        # Mismo recorrido, segundo proveedor sobre la misma costura
        # (entry_level_alerts): niveles por valoracion (margen de seguridad
        # sobre el valor justo). Best-effort: un fallo aqui no tumba la
        # pasada DCA ni su resumen.
        try:
            from app.services.valuation_level_service import evaluate_valuation_levels

            summary["valuation_levels"] = evaluate_valuation_levels(db)
        except Exception:  # noqa: BLE001 - la pasada DCA ya esta guardada
            logger.warning("valuation levels evaluation failed; DCA summary kept", exc_info=True)
            _rollback(db)
            summary["valuation_levels"] = {"status": "error"}
        if review_savings:
            from app.services.plan_proactivity import review_savings_plan

            summary["savings_plan_review"] = review_savings_plan(db)
        db.commit()
        dca_run_log.finish_run(db, run, summary=summary)
        return {"actor": actor, "status": "ok", **summary}
    except Exception as exc:
        _rollback(db)
        dca_run_log.finish_run(db, run, error=f"{type(exc).__name__}: {exc}")
        return _handle_actor_error(actor, exc, tenant_id=tenant_id)
    finally:
        release_job_lease(f"evaluate_dca_signals:{tenant_id}", lease, redis_url=_lease_redis_url())
        db.close()


@dramatiq.actor(max_retries=1, min_backoff=30_000, time_limit=1_800_000)
@_coalesce_on_success("evaluate_dca_signals", 20 * 3600, ("tenant_id",), stale_after_seconds=None)
def evaluate_dca_signals(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Senales DCA (1X-4X + recortes) de watchlist + cartera y avisos por cambio de nivel.

    La evaluacion (guardar el nivel de cada ticker para las insignias de la
    watchlist) depende solo de DCA_EVALUATION_ENABLED. Los avisos los filtra el
    servicio con DCA_ALERTS_ENABLED: con los avisos apagados se sigue evaluando
    y guardando el nivel, pero no sale ningun aviso ni correo.
    """
    return _run_dca_evaluation("evaluate_dca_signals", tenant_id, user_id, review_savings=True)


@dramatiq.actor(max_retries=1, min_backoff=30_000, time_limit=1_800_000)
@_coalesce_on_success("evaluate_dca_signals_live", 8 * 3600, ("tenant_id",), stale_after_seconds=None)
def evaluate_dca_signals_live(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Pasada premercado de las senales DCA: el nivel oficial reacciona al precio actual.

    Actor PROPIO (no un segundo encolado del diario): con clave de coalescencia
    separada, una pasada premercado con exito NO suprime la confirmacion con el
    cierre oficial de las 23:15 UTC (la ventana de 20 h del diario contaria
    desde el inicio premercado y se la saltaria). Mismo lease por tenant que la
    diaria: nunca evaluan el mismo tenant a la vez. Sin revision del plan de
    ahorro (eso es de la pasada diaria).
    """
    return _run_dca_evaluation("evaluate_dca_signals_live", tenant_id, user_id, review_savings=False)


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=600_000, queue_name=YAHOO_QUEUE_NAME)
@_coalesce_on_success("refresh_earnings_calendar", 11 * 3600, ("tenant_id",))
def refresh_earnings_calendar(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Fechas de resultados de cartera + watchlist (Yahoo calendarEvents + NASDAQ)."""
    from app.services.earnings_dates_service import refresh_earnings_dates

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("refresh_earnings_calendar", exc, tenant_id=tenant_id)
    try:
        return {"actor": "refresh_earnings_calendar", **refresh_earnings_dates(db)}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("refresh_earnings_calendar", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=300_000,
              queue_name=EXTERNA_QUEUE_NAME)
def backfill_company_price_history(
    company_id: int,
    tenant_id: int | None = None,
    user_id: str | None = None,
    deep: bool = False,
) -> dict[str, Any]:
    """Backfill de ~1 ano de MarketPrice para una compania recien en cartera.

    market_prices solo acumula hacia adelante (sync_official_closes escribe
    la ultima semana cada dia); sin este backfill una posicion nueva no tiene
    pasado y las metricas de cartera miden dias con pinta de anos. Una
    compania por tarea y una unica llamada a la fuente: ritmo amable.
    """
    from app.models.entities import Company
    from app.services.market_close_sync import backfill_company_history

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("backfill_company_price_history", exc, tenant_id=tenant_id)
    try:
        company = db.get(Company, company_id)
        if company is None:
            return {"status": "skipped", "reason": "company_not_found"}
        return {
            "actor": "backfill_company_price_history",
            **backfill_company_history(db, company, deep=deep),
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("backfill_company_price_history", exc, company_id=company_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=300_000,
              queue_name=EXTERNA_QUEUE_NAME)
def enqueue_deep_price_backfills(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Lote diario (presupuesto acotado) de backfills de 2 anos de cierres.

    Cubre las companias con < 252 cierres que ningun otro job rellena
    (refresh_propicks_prices solo mira los candidatos del ultimo run;
    sync_official_closes solo escribe la ultima semana)."""
    from app.services.market_close_sync import enqueue_deep_price_backfills as _enqueue

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("enqueue_deep_price_backfills", exc, tenant_id=tenant_id)
    try:
        return {
            "actor": "enqueue_deep_price_backfills",
            **_enqueue(db, tenant_id=tenant_id, user_id=user_id),
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("enqueue_deep_price_backfills", exc, tenant_id=tenant_id)
    finally:
        db.close()


SEC_PERIODIC_FORMS = frozenset({"10-K", "10-Q", "20-F", "40-F"})
SEC_PERIODIC_POLL_LIMIT = 6


def _periodic_filing_items(service, company, general_items) -> tuple[list, list]:
    """Informes periodicos recientes de la empresa que la ventana general no trae.

    Segundo ``poll_sec`` solo con 10-K/10-Q/20-F/40-F y limite pequeno: sin el,
    un emisor con mas de ~15 8-K/SC 13G recientes deja su ultimo 10-K fuera de
    los 20 filings del sondeo general y nunca se encola. Devuelve (items sin los
    ya presentes por URL, errores); un fallo aqui no tumba el sondeo general.
    """
    try:
        periodic = _run(
            bounded_poll(
                service.poll_sec(
                    company.cik,
                    ticker=company.ticker,
                    forms=SEC_PERIODIC_FORMS,
                    limit=SEC_PERIODIC_POLL_LIMIT,
                )
            )
        )
    except Exception as exc:  # noqa: BLE001 - best-effort: el sondeo general sigue
        return [], [f"{type(exc).__name__}: {exc}"]
    seen = {item.url for item in general_items if item.url}
    return [item for item in periodic.items if item.url and item.url not in seen], list(periodic.errors)


@dramatiq.actor(max_retries=2, min_backoff=15_000, queue_name=SEC_QUEUE_NAME, time_limit=ACTOR_TIME_LIMIT_MS)
# ok_statuses incluye "partial": en este actor "partial" no es un fallo, es
# "chunk terminado, continuacion encolada" (SecBatch). Sin esto el claim se
# liberaba al terminar cada chunk y una copia duplicada del mismo chunk
# (tenant, ticker, start_after) se re-ejecutaba entera en vez de skippear,
# generando otra continuacion: la cola sec se conservaba a si misma
# (medido en prod 2026-12-12: 754 mensajes, ~30 completados/min y ~30
# encolados/min, profundidad neta 0 durante horas). La ventana (210 min)
# sigue por debajo de la cadencia del scheduler (4 h), asi que el siguiente
# barrido nunca queda suprimido; las empresas fallidas se revisitan ahi.
@_coalesce_on_success(
    "refresh_sec_filings", 210 * 60, ("tenant_id", "ticker", "start_after"),
    ok_statuses=("ok", "partial"),
)
def refresh_sec_filings(
    tenant_id: int | None = None,
    user_id: str | None = None,
    ticker: str | None = None,
    limit: int = 20,
    start_after: str | None = None,
    document_budget: int | None = None,
) -> dict[str, Any]:
    actor_name = "refresh_sec_filings"
    try:
        from app.services.feed_ingestion_service import FeedIngestionService

        db = _session(tenant_id, user_id)
        try:
            service = FeedIngestionService()
            processed = ingested = queued_documents = 0
            skipped_documents = 0
            skipped_known = 0
            skipped_excluded = 0
            enqueue_capped = False
            errors: list[dict] = []
            emitted: set[str] = set()
            batch = SecBatch(
                _companies(db, ticker, start_after=start_after, limit=BATCH_SIZE + 1),
                start_after,
            )
            # La lectura del lote abre transaccion y retiene una conexion del
            # pool (4+2 en workers) durante los polls de red (hasta 30 s por
            # empresa): soltarla antes de poll_sec, como get_db/_session. La
            # ingesta reacquiere conexion al escribir; db.info sobrevive.
            db.rollback()
            remaining_documents = (
                settings.document_enqueue_max_per_poll if document_budget is None
                else max(0, min(document_budget, settings.document_enqueue_max_per_poll))
            )
            for company in batch.companies:
                if not batch.can_start():
                    break
                try:
                    result = _run(
                        bounded_poll(service.poll_sec(
                            company.cik,
                            ticker=company.ticker,
                            limit=max(1, min(limit, 20)),
                        ))
                    )
                    if result.errors:
                        errors.extend(
                            {"ticker": company.ticker, "source": "sec", "message": error}
                            for error in result.errors
                        )
                    ingestion = service.ingest_news_result(
                        db,
                        result,
                        ticker=company.ticker,
                    )
                    if result.status != "error":
                        processed += 1
                    ingested += int(ingestion.get("created", 0))
                    if settings.sec_document_jobs_enabled:
                        # Los periodicos (10-K/10-Q/20-F/40-F) se piden aparte: en
                        # la ventana general de 20 filings los 8-K y SC 13G los
                        # desplazan (NVDA: su 10-K de feb-2026 queda fuera).
                        # submissions va cacheado: no suma peticiones a la SEC.
                        periodic_items, periodic_errors = _periodic_filing_items(
                            service, company, result.items
                        )
                        errors.extend(
                            {"ticker": company.ticker, "source": "sec", "message": error}
                            for error in periodic_errors
                        )
                        document_items = [*periodic_items, *result.items]
                        known_urls = _document_urls_ingested(
                            db, [item.url for item in document_items if item.url]
                        )
                        for item in document_items:
                            if not item.url:
                                continue
                            fingerprint = _emit_fingerprint("process_document", company.ticker, item.url)
                            if fingerprint in emitted:
                                continue
                            if _document_ingest_excluded(tenant_id, company.ticker):
                                skipped_excluded += 1
                                break
                            if queued_documents >= remaining_documents:
                                enqueue_capped = True
                                break
                            if item.url in known_urls:
                                skipped_known += 1
                                continue
                            emitted.add(fingerprint)
                            process_document.send(
                                company.ticker,
                                item.title,
                                item.url,
                                "SEC",
                                item.published_at.isoformat() if item.published_at else None,
                                tenant_id,
                                user_id,
                                filing_metadata=getattr(item, "metadata", None),
                            )
                            queued_documents += 1
                    else:
                        # F359: la SEC bloquea la IP de OCI (403 permanente),
                        # asi que los jobs de documento SEC siempre fallan.
                        # No se emiten; la metadata sigue entrando por el
                        # mirror HF. El contador deja visible la supresion.
                        skipped_documents += sum(1 for item in result.items if item.url)
                except Exception as exc:
                    _rollback(db)
                    errors.append(
                        {
                            "ticker": company.ticker,
                            "source": "sec",
                            "type": type(exc).__name__,
                            "message": str(exc),
                        }
                    )
                # Failed companies are recorded and revisited on the next
                # scheduled sweep; never loop on one failing upstream source.
                batch.checkpoint(company.ticker)
            if batch.has_more:
                # Cursor is in the message: a retry resumes the same batch.
                # Include cursor in coalescence so a fresh preceding chunk
                # cannot suppress its continuation. Preserve tenant/user.
                refresh_sec_filings.send(
                    tenant_id=tenant_id, user_id=user_id, ticker=ticker,
                    limit=limit, start_after=batch.cursor,
                    document_budget=max(0, remaining_documents - queued_documents),
                )
            return {
                "status": "partial" if batch.has_more else _batch_status(processed, errors),
                "truncated": batch.has_more,
                "next_cursor": batch.cursor if batch.has_more else None,
                "companies_attempted": batch.completed,
                "actor": actor_name,
                "companies_processed": processed,
                "news_ingested": ingested,
                "documents_queued": queued_documents,
                "documents_skipped_sec_blocked": skipped_documents,
                "documents_skipped_known": skipped_known,
                "documents_skipped_excluded": skipped_excluded,
                "documents_enqueue_capped": enqueue_capped,
                "errors": errors,
            }
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error(
            actor_name, exc, tenant_id=tenant_id, user_id=user_id, ticker=ticker, limit=limit
        )


@dramatiq.actor(max_retries=2, min_backoff=15_000)
@_coalesce_on_success("refresh_ir_pages", 50 * 60, ("tenant_id", "ticker"))
def refresh_ir_pages(
    tenant_id: int | None = None,
    user_id: str | None = None,
    ticker: str | None = None,
) -> dict[str, Any]:
    actor_name = "refresh_ir_pages"
    try:
        from app.services.feed_ingestion_service import FeedIngestionService

        db = _session(tenant_id, user_id)
        try:
            service = FeedIngestionService()
            processed = ingested = queued_documents = 0
            skipped_known = 0
            skipped_untracked = 0
            skipped_excluded = 0
            enqueue_capped = False
            errors: list[dict] = []
            emitted: set[str] = set()
            # Descargar documentos solo de empresas que el tenant sigue
            # (watchlist) o tiene en cartera: _companies es el universo GLOBAL
            # y sin este filtro cada tenant encolaba los docs de TODAS las
            # paginas IR (677 de KRKNF en tenant 10 sin seguirla, 5-nov-2026).
            # La noticia del comunicado se ingiere igual; lo que se acota es
            # la descarga pesada del documento.
            tracked_tickers = {c.ticker.upper() for c in _tracked_companies(db) if c.ticker}
            for company in _companies(db, ticker):
                if company.ticker.upper() not in tracked_tickers:
                    skipped_untracked += 1
                    continue
                if not company.ir_url:
                    continue
                try:
                    result = _run(service.poll_ir(company.ir_url, ticker=company.ticker))
                    if result.errors:
                        errors.extend(
                            {"ticker": company.ticker, "source": "ir", "message": error}
                            for error in result.errors
                        )
                    ingestion = service.ingest_news_result(
                        db,
                        result,
                        ticker=company.ticker,
                    )
                    if result.status != "error":
                        processed += 1
                    ingested += int(ingestion.get("created", 0))
                    known_urls = _document_urls_ingested(
                        db, [item.url for item in result.items if item.url]
                    )
                    for item in result.items:
                        if not item.url:
                            continue
                        fingerprint = _emit_fingerprint("process_document", company.ticker, item.url)
                        if fingerprint in emitted:
                            continue
                        if _document_ingest_excluded(tenant_id, company.ticker):
                            skipped_excluded += 1
                            continue
                        if company.ticker.upper() not in tracked_tickers:
                            skipped_untracked += 1
                            continue
                        if queued_documents >= settings.document_enqueue_max_per_poll:
                            enqueue_capped = True
                            break
                        if item.url in known_urls:
                            skipped_known += 1
                            continue
                        emitted.add(fingerprint)
                        process_document.send(
                            company.ticker,
                            item.title,
                            item.url,
                            "IR",
                            item.published_at.isoformat() if item.published_at else None,
                            tenant_id,
                            user_id,
                        )
                        queued_documents += 1
                except Exception as exc:
                    _rollback(db)
                    errors.append(
                        {
                            "ticker": company.ticker,
                            "source": "ir",
                            "type": type(exc).__name__,
                            "message": str(exc),
                        }
                    )
            return {
                "status": _batch_status(processed, errors),
                "actor": actor_name,
                "companies_processed": processed,
                "news_ingested": ingested,
                "documents_queued": queued_documents,
                "documents_skipped_known": skipped_known,
                "documents_skipped_untracked": skipped_untracked,
                "documents_skipped_excluded": skipped_excluded,
                "documents_enqueue_capped": enqueue_capped,
                "errors": errors,
            }
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id, user_id=user_id, ticker=ticker)


# Presupuesto total de la corrida por debajo del time_limit de dramatiq
# (600 s): los feeds se sondean en serie con hasta 20 s por feed y la ingesta
# de cada lote suma; sin tope, una corrida lenta moria por TimeLimitExceeded
# (prod: tenant 10, 601 s) y el tick siguiente repetia el barrido entero.
# Al agotarse, los feeds restantes quedan diferidos al siguiente tick y el
# resultado lo declara ("partial" + time_budget_exceeded), nada se silencia.
_RSS_TIME_BUDGET_SECONDS = 480.0


@dramatiq.actor(max_retries=2, min_backoff=15_000)
@_coalesce_on_success("refresh_rss_feeds", 12 * 60, ("tenant_id", "feed_url", "ticker"))
def refresh_rss_feeds(
    tenant_id: int | None = None,
    user_id: str | None = None,
    feed_url: str | None = None,
    ticker: str | None = None,
) -> dict[str, Any]:
    actor_name = "refresh_rss_feeds"
    try:
        from app.services.feed_ingestion_service import (
            FeedIngestionService,
            RSSFeed,
            all_rss_feeds,
        )

        # Carriles RSS con detección de empresa PERMITIDA. Vacío a propósito
        # (veracidad fail-closed, auditoría #3114): TODO carril (lane no
        # None) nace cerrado — sus titulares nunca se enlazan a una Company
        # ni disparan alertas de noticias seguidas aunque nombren una
        # empresa — y abrir la detección exige declarar el carril aquí.
        lane_feeds_company_detection_allowed: frozenset[str] = frozenset()

        feeds = [RSSFeed(feed_url, ticker.upper() if ticker else None)] if feed_url else all_rss_feeds()
        if not feeds:
            return {
                "status": "skipped",
                "actor": actor_name,
                "reason": "RSS_FEEDS is empty",
                "feeds_processed": 0,
            }

        db = _session(tenant_id, user_id)
        try:
            from sqlalchemy import select as _select

            from app.models.entities import ConnectorState

            # Orden por ultima sondeada (la mas antigua primero), persistida
            # en ConnectorState: sin cursor, cada tick empezaba por el feed 0
            # y bajo lentitud sostenida los ultimos feeds no corrian nunca
            # (hallazgo del piloto en #3029). El estado se commitea ANTES de
            # sondear: si el worker muere por time_limit, el tick siguiente
            # retoma por donde quedo. Los feeds sin estado van primeros.
            tenant_clause = (
                ConnectorState.tenant_id.is_(tenant_id)
                if tenant_id is None
                else ConnectorState.tenant_id == tenant_id
            )
            states = db.scalars(
                _select(ConnectorState).where(
                    ConnectorState.connector == "rss",
                    ConnectorState.feed_url.is_not(None),
                    tenant_clause,
                )
            ).all()
            state_by_url = {state.feed_url: state for state in states}
            _never = datetime.min.replace(tzinfo=UTC)

            def _last_polled(feed) -> datetime:
                state = state_by_url.get(feed.url)
                ts = state.last_started_at if state is not None else None
                if ts is None:
                    return _never
                return ts if ts.tzinfo is not None else ts.replace(tzinfo=UTC)

            feeds = sorted(feeds, key=_last_polled)  # sorted es estable: empates conservan el orden de config

            service = FeedIngestionService()
            processed = ingested = 0
            errors: list[dict] = []
            started_at = time.monotonic()
            for index, feed in enumerate(feeds):
                if time.monotonic() - started_at >= _RSS_TIME_BUDGET_SECONDS:
                    errors.append(
                        {
                            "url": None,
                            "source": "rss",
                            "type": "time_budget_exceeded",
                            "message": (
                                f"presupuesto de {_RSS_TIME_BUDGET_SECONDS:.0f}s "
                                f"agotado; {len(feeds) - index} feeds diferidos "
                                "al siguiente tick (retoman primero por orden "
                                "de ultima sondeada)"
                            ),
                        }
                    )
                    break
                state = state_by_url.get(feed.url)
                if state is None:
                    state = ConnectorState(tenant_id=tenant_id, connector="rss", feed_url=feed.url)
                    db.add(state)
                    state_by_url[feed.url] = state
                state.last_started_at = datetime.now(UTC)
                # Commit antes de sondear: si el worker muere a mitad, el tick
                # siguiente no vuelve a empezar por este feed.
                db.commit()
                try:
                    result = _run(service.poll_rss(feed.url, ticker=feed.ticker, source_label=feed.label))
                    if result.errors:
                        errors.extend(
                            {"url": feed.url, "source": "rss", "message": error} for error in result.errors
                        )
                    ingestion = service.ingest_news_result(
                        db,
                        result,
                        ticker=feed.ticker,
                        news_lane=feed.lane,
                        # Mismo presupuesto que abre feeds nuevos: agotado, la
                        # ingesta sigue pero se omite el enriquecimiento Jev/LLM.
                        llm_deadline=started_at + _RSS_TIME_BUDGET_SECONDS,
                        # Cerrado por defecto: solo feeds sin carril (o en el
                        # conjunto explícito de arriba) detectan empresa. Un
                        # titular de carril que nombra una empresa NO la
                        # enlaza (test: BEA con «Apple» queda company_id NULL).
                        detect_company=(
                            feed.lane is None or feed.lane in lane_feeds_company_detection_allowed
                        ),
                    )
                    if result.status != "error":
                        processed += 1
                        state.last_success_at = datetime.now(UTC)
                        state.consecutive_errors = 0
                    ingested += int(ingestion.get("created", 0))
                except Exception as exc:
                    _rollback(db)
                    # Tras el rollback el estado queda expirado: reanexarlo
                    # para registrar el error sin perder el last_started_at
                    # ya commiteado antes de sondear.
                    db.add(state)
                    state.consecutive_errors = (state.consecutive_errors or 0) + 1
                    state.last_error = redact_secrets(str(exc))[:500]
                    db.commit()
                    errors.append(
                        {
                            "url": feed.url,
                            "source": "rss",
                            "type": type(exc).__name__,
                            "message": str(exc),
                        }
                    )
            return {
                "status": _batch_status(processed, errors),
                "actor": actor_name,
                "feeds_processed": processed,
                "news_ingested": ingested,
                "errors": errors,
            }
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error(
            actor_name,
            exc,
            tenant_id=tenant_id,
            user_id=user_id,
            feed_url=feed_url,
            ticker=ticker,
        )


@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=ALERT_QUEUE_NAME)
def analyze_tracked_news_alert(
    alert_id: int, *, tenant_id: int | None = None, user_id: str | None = None
) -> dict[str, Any]:
    """Idempotent attributed-headline baseline, never a verified claim."""
    from app.services.alert_analysis_service import analyze_alert

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("analyze_tracked_news_alert", exc, tenant_id=tenant_id, alert_id=alert_id)
    lease_key = f"analyze_tracked_news_alert:{tenant_id}:{alert_id}"
    try:
        lease = acquire_job_lease(lease_key, ttl_seconds=300, redis_url=_lease_redis_url())
    except Exception:
        db.close()
        raise
    if lease is None:
        db.close()
        return {"status": "skipped", "reason": "lease_held", "alert_id": alert_id}
    try:
        return analyze_alert(db, alert_id)
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("analyze_tracked_news_alert", exc, alert_id=alert_id)
    finally:
        release_job_lease(lease_key, lease, redis_url=_lease_redis_url())
        db.close()


@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=ALERT_QUEUE_NAME)
@_coalesce_on_success("dispatch_tracked_news_alerts", 12 * 60, ("tenant_id",), ok_statuses=("ok", "skipped", "ingested"))
def dispatch_tracked_news_alerts(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Evaluate persisted, cited news for one tenant; no upstream request."""
    from app.services.asts_spacex_signal import evaluate as evaluate_asts_signal
    from app.services.tracked_news_alerts import evaluate

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("dispatch_tracked_news_alerts", exc, tenant_id=tenant_id)
    try:
        lease = acquire_job_lease(
            f"dispatch_tracked_news_alerts:{tenant_id}",
            ttl_seconds=900,
            redis_url=_lease_redis_url(),
        )
    except Exception:
        db.close()
        raise
    if lease is None:
        db.close()
        return {"actor": "dispatch_tracked_news_alerts", "status": "skipped", "reason": "lease_held"}
    try:
        result = evaluate(db)
        result["asts_spacex_signal"] = evaluate_asts_signal(db)
        # A broker outage between alert commit and send leaves a pending row.
        # Requeue a bounded backlog on the next normal dispatch cycle.
        from sqlalchemy import select

        from app.models import AlertAnalysis
        from app.services.alert_analysis_service import VERSION

        pending = db.scalars(
            select(AlertAnalysis)
            .where(
                AlertAnalysis.tenant_id == tenant_id,
                AlertAnalysis.version == VERSION,
                AlertAnalysis.status == "pending",
            )
            .order_by(AlertAnalysis.id)
            .limit(20)
        ).all()
        enqueued = 0
        deduped = 0
        for row in pending:
            # Sin marca, cada ciclo re-encolaba las mismas filas pending bajo
            # starvation (29-oct: 5.534 mensajes para ~20 analisis reales).
            if not _claim_analysis_enqueue(tenant_id, row.alert_id):
                deduped += 1
                continue
            try:
                analyze_tracked_news_alert.send(row.alert_id, tenant_id=tenant_id, user_id=user_id)
            except Exception:
                _clear_analysis_enqueue_mark(tenant_id, row.alert_id)
                raise
            enqueued += 1
        return {
            "actor": "dispatch_tracked_news_alerts",
            **result,
            "analysis_enqueued": enqueued,
            "analysis_deduped": deduped,
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("dispatch_tracked_news_alerts", exc, tenant_id=tenant_id)
    finally:
        release_job_lease(
            f"dispatch_tracked_news_alerts:{tenant_id}",
            lease,
            redis_url=_lease_redis_url(),
        )
        db.close()


# Cache Redis por consulta de empresa, compartida entre tenants. La consulta
# GDELT de una empresa no depende del tenant; sin cache, cada uno de los 18
# tenants repite las mismas peticiones (pacer global de 5 s por peticion: un
# barrido de universo por tenant son horas de pacer, y 18 tenants x 1.678
# empresas no caben en el ciclo de 6 h). TTL por debajo de la cadencia de cada
# alcance (tracked 30 min, universo 6 h). Fail-open: sin Redis, como antes.
_GDELT_COMPANY_CACHE_TTL = {"tracked": 20 * 60, "all": 5 * 3600}


def _gdelt_company_cache_key(scope: str, query: str, max_records: int) -> str:
    import hashlib

    # nosemgrep: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1 -- clave de cache, sin uso de seguridad; usedforsecurity=False. No se migra a sha256 para no invalidar las claves en cache.
    digest = hashlib.sha1(f"{query}|{max_records}".encode(), usedforsecurity=False).hexdigest()
    return f"gdelt:company:{scope}:{digest}"


def _gdelt_company_cache_ttl(scope: str) -> int:
    return _GDELT_COMPANY_CACHE_TTL.get(scope, _GDELT_COMPANY_CACHE_TTL["tracked"])


def _gdelt_company_query(company) -> str:
    """Consulta GDELT por empresa.

    La API DOC 2.0 exige que los terminos con OR vayan entre parentesis;
    sin ellos rechaza la peticion ("Queries containing OR'd terms must be
    surrounded by ().") y el carril de noticias de empresa ingiere cero
    eventos (fallo silencioso: el error viaja en ConnectorResult.errors).
    """
    return f'("{company.name}" OR {company.ticker})'


@dramatiq.actor(max_retries=6, min_backoff=60_000, max_backoff=900_000, queue_name=GDELT_QUEUE_NAME)
@_coalesce_on_success(
    "refresh_news",
    lambda scope="all", **_: 25 * 60 if scope == "tracked" else 5 * 3600,
    ("tenant_id", "ticker", "scope"),
)
def refresh_news(
    tenant_id: int | None = None,
    user_id: str | None = None,
    ticker: str | None = None,
    max_records: int = 25,
    scope: str = "all",
) -> dict[str, Any]:
    actor_name = "refresh_news"
    try:
        gdelt_client = _redis_client()
    except Exception:  # noqa: BLE001 - fail-open
        gdelt_client = None
    if _gdelt_circuit_open(gdelt_client):
        from app.workers.rate_limit_retry import retries_exhausted

        if _current_message_is_retry_or_delayed() and not retries_exhausted():
            # Trabajo ya aceptado: NO se ack sin trabajar. Se reprograma
            # tras el TTL del disyuntor (con jitter: los lotes reprogramados
            # no vuelven todos en el mismo segundo); el coalescer libera su
            # claim al propagarse el Retry (except BaseException -> _release).
            # En el ultimo intento se descarta en silencio: otro Retry iria
            # a dead-letter y el siguiente tick repone el lote.
            delay_ms = GDELT_CIRCUIT_TTL_SECONDS * 1000 + _retry_jitter_ms(GDELT_CIRCUIT_TTL_SECONDS * 100)
            logger.warning(
                "%s: disyuntor GDELT abierto, reintento en %ss (motivo=gdelt_circuit_open)",
                actor_name,
                delay_ms // 1000,
            )
            raise dramatiq.Retry(
                "Disyuntor GDELT abierto: lote reprogramado tras su TTL",
                delay=delay_ms,
            )
        return {"status": "skipped", "actor": actor_name, "reason": "gdelt_circuit_open"}
    try:
        from app.services.feed_ingestion_service import FeedIngestionService

        db = _session(tenant_id, user_id)
        try:
            service = FeedIngestionService()
            processed = ingested = 0
            errors: list[dict] = []
            companies = (
                _companies(db, ticker)
                if ticker
                else (_tracked_companies(db) if scope == "tracked" else _companies(db))
            )
            # El middleware TimeLimit mata el actor a los 10 min (TimeLimitExceeded
            # no es Exception): con 429 y pacing de ~5 s el barrido alfabetico
            # moria antes de llegar a ASTS. Prioritarias primero y corte limpio
            # con resultado parcial bajo el limite.
            from app.services.ticker_news_lane import (
                PRIORITY_TICKERS,
                Deadline,
                finalize_status,
                ingest_in_chunks,
            )

            companies = sorted(companies, key=lambda c: (c.ticker.upper() not in PRIORITY_TICKERS, c.ticker))
            # Cierra la transaccion de lectura de _session/_companies ANTES del
            # bucle de red (GDELT tarda segundos por empresa): la lista ya esta
            # materializada y expire_on_commit=False mantiene los atributos.
            db.commit()
            # 300 s: el ultimo query puede entrar con 429+reintentos y 30 items;
            # el margen real hasta los 600 s del TimeLimit es de 5 min.
            deadline = Deadline(300)
            # Catalogo fijado para TODO el barrido: cada tanda de ingesta lo
            # releia entero (medido: 30 lecturas de ~2.100 filas en un barrido
            # de 30 empresas). El pin anidado de la ingesta solo sondea una
            # fila agregada por tanda y relee si el catalogo cambio.
            from app.services.company_catalog import pinned_catalog

            with pinned_catalog(db):
                for company in companies:
                    if deadline.expired():
                        break
                    try:
                        query = _gdelt_company_query(company)
                        # Un refresco explicito de un ticker nunca lee cache.
                        cache_key = (
                            None if ticker else _gdelt_company_cache_key(scope, query, max_records)
                        )
                        result = _gdelt_cache_get(gdelt_client, cache_key) if cache_key else None
                        from_cache = result is not None
                        if result is None:
                            result = _run(
                                service.poll_gdelt(
                                    query,
                                    ticker=company.ticker,
                                    max_records=max_records,
                                )
                            )
                            if cache_key and result.status != "error" and not result.errors:
                                _gdelt_cache_set(
                                    gdelt_client, cache_key, result, _gdelt_company_cache_ttl(scope)
                                )
                        if result.errors:
                            errors.extend(
                                {"ticker": company.ticker, "source": "gdelt", "message": error}
                                for error in result.errors
                            )
                        ingested += ingest_in_chunks(
                            lambda part, _c=company: service.ingest_news_result(db, part, ticker=_c.ticker),
                            result,
                            deadline,
                        )
                        if result.status != "error":
                            processed += 1
                            if not from_cache:
                                _gdelt_success_recorded(gdelt_client)
                    except Exception as exc:
                        _rollback(db)
                        from app.services.connectors.gdelt import GdeltRateLimited

                        if isinstance(exc, GdeltRateLimited):
                            # Ventana cerrada: se para el barrido aqui (no se
                            # quema cuota en las empresas restantes) y el lote se
                            # reencola tras el Retry-After del servidor.
                            _raise_gdelt_retry(exc)
                        errors.append(
                            {
                                "ticker": company.ticker,
                                "source": "gdelt",
                                "type": type(exc).__name__,
                                "message": str(exc),
                            }
                        )
                    deadline.expired()  # post-unidad: la ultima empresa tambien cuenta
            return {
                "status": finalize_status(_batch_status(processed, errors), deadline.truncated),
                "actor": actor_name,
                "scope": scope,
                "companies_processed": processed,
                "news_ingested": ingested,
                "truncated": deadline.truncated,
                "errors": errors,
            }
        finally:
            db.close()
    except dramatiq.Retry:
        raise
    except Exception as exc:
        return _handle_actor_error(
            actor_name,
            exc,
            tenant_id=tenant_id,
            user_id=user_id,
            ticker=ticker,
            max_records=max_records,
        )


def _clears_news_on_add_mark(fn):
    """Al acabar el job de noticias de UN ticker (trabaje, se salte por copia
    fresca o falle), borra su marca «preparando» de la ficha: así el aviso solo
    dura mientras la petición está pendiente. El barrido sin ticker no la toca."""
    import functools
    import inspect

    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        finally:
            values = sig.bind_partial(*args, **kwargs).arguments
            ticker, tenant_id = values.get("ticker"), values.get("tenant_id")
            if ticker and tenant_id is not None:
                from app.services.dca_on_add import clear_news_mark

                clear_news_mark(tenant_id, str(ticker))

    return wrapper


# Empresas cuyos alias por datos se leen o refrescan como mucho en cada
# barrido de noticias por ticker (cada una son unas pocas consultas a
# Wikidata; la caché dura 30 días).
ALIAS_REFRESH_PER_SWEEP = 4


@dramatiq.actor(max_retries=2, min_backoff=15_000, time_limit=2 * 3600 * 1000,
              queue_name=YAHOO_QUEUE_NAME)
@_clears_news_on_add_mark
@_coalesce_on_success(
    "refresh_ticker_news",
    lambda scope="tracked", **_: 20 * 60 if scope == "tracked" else 5 * 3600,
    ("tenant_id", "ticker", "scope"),
)
def refresh_ticker_news(
    tenant_id: int | None = None,
    user_id: str | None = None,
    ticker: str | None = None,
    scope: str = "tracked",
) -> dict[str, Any]:
    """Noticias por ticker desde Yahoo Finance RSS y Google News RSS (sin GDELT).

    tracked: cartera + watchlist + ASTS/SPCX, Yahoo y Google. all: universo,
    solo Yahoo y solo cotizadas en EEUU. Pacing 1,5 s entre peticiones.
    """
    actor_name = "refresh_ticker_news"
    from app.services.provider_brake import PROVIDER_BRAKES, is_open, record_429, record_success

    try:
        brake_client = _redis_client()
    except Exception:  # noqa: BLE001 - fail-open
        brake_client = None
    # Proveedores del barrido segun alcance: scope=all solo usa Yahoo.
    brake_providers = ["yahoo"] if (scope == "all" and not ticker) else ["yahoo", "google-news"]
    if all(is_open(brake_client, p) for p in brake_providers):
        if _current_message_is_retry_or_delayed():
            # Trabajo ya aceptado: no ack sin trabajar; reprogramar tras la pausa.
            cooldown_ms = min(PROVIDER_BRAKES[p].cooldown_s for p in brake_providers) * 1000
            raise dramatiq.Retry(
                "Frenos de proveedor abiertos (429): barrido reprogramado tras la pausa",
                delay=cooldown_ms,
            )
        return {"status": "skipped", "actor": actor_name, "reason": "provider_brakes_open"}
    try:
        from app.services.feed_ingestion_service import (
            FeedIngestionService,
        )
        from app.services.news_service import _ticker_evidence_level
        from app.services.ticker_news_lane import (
            PRIORITY_TICKERS,
            Deadline,
            finalize_status,
            google_lanes,
            is_us_listed,
            label_google,
            label_yahoo,
            sweep,
            yahoo_feed_url,
        )

        db = _session(tenant_id, user_id)
        try:
            service = FeedIngestionService()
            if ticker:
                companies = _companies(db, ticker)
            elif scope == "tracked":
                found = {company.id: company for company in _tracked_companies(db)}
                for company in _companies(db):
                    if company.ticker.upper() in PRIORITY_TICKERS:
                        found[company.id] = company
                # Prioritarias primero: un fallo posterior no las deja sin barrer.
                companies = sorted(
                    found.values(),
                    key=lambda c: (c.ticker.upper() not in PRIORITY_TICKERS, c.ticker),
                )
            else:
                companies = [c for c in _companies(db) if is_us_listed(c)]
            deadline = Deadline(6600)  # margen de 10 min bajo el time_limit de 2 h
            # Alias de cada empresa sacados de datos (Wikidata con QID e
            # informe anual), en caché por tenant: unas pocas por barrido
            # se leen o refrescan; si la fuente cae, el barrido sigue igual.
            alias_records: dict = {}
            if scope == "tracked" or ticker:
                try:
                    from app.services.company_alias_sources import ensure_aliases

                    alias_records = ensure_aliases(db, companies, max_fetch=ALIAS_REFRESH_PER_SWEEP)
                except Exception:  # noqa: BLE001 - fail-open: sin alias de datos
                    _rollback(db)
                    alias_records = {}

            def _record(company):
                return alias_records.get((company.ticker or "").upper())

            def _lanes(company):
                lanes = [("yahoo", yahoo_feed_url(company.ticker))] if is_us_listed(company) else []
                if scope == "tracked" or ticker:
                    from app.services.company_alias_sources import search_terms

                    lanes.extend(
                        google_lanes(
                            company,
                            priority=company.ticker.upper() in PRIORITY_TICKERS,
                            brand_terms=search_terms(_record(company), company_name=company.name),
                        )
                    )
                # Freno por proveedor: el carril pausado (429) ni se intenta.
                return [
                    (lane, url)
                    for lane, url in lanes
                    if not is_open(brake_client, "yahoo" if lane == "yahoo" else "google-news")
                ]

            def _fetch(company, lane, url):
                provider = "yahoo" if lane == "yahoo" else "google-news"
                result = _run(service.poll_rss(url, ticker=company.ticker, max_items=30))
                if result.status == "error":
                    # Solo el 429 alimenta el freno (fallo de cuota del
                    # proveedor); un 404/500 es otro problema.
                    if any(_status_from_message(str(m)) == 429 for m in result.errors):
                        record_429(brake_client, provider)
                else:
                    record_success(brake_client, provider)
                if lane == "yahoo":
                    return label_yahoo(result, company, _ticker_evidence_level)
                record = _record(company)
                return label_google(
                    result, company, _ticker_evidence_level, record.aliases if record is not None else ()
                )

            def _ingest(company, part):
                return service.ingest_news_result(
                    db,
                    part,
                    ticker=company.ticker,
                    news_lane=part.metadata.get("news_lane"),
                )

            # Mismo pin de catalogo que refresh_news: la ingesta anidada
            # sondea una fila por tanda en vez de releer las ~2.100.
            from app.services.company_catalog import pinned_catalog

            with pinned_catalog(db):
                outcome = sweep(
                    companies,
                    _lanes,
                    _fetch,
                    _ingest,
                    deadline,
                    pause=lambda: time.sleep(1.5),
                    on_error=lambda: _rollback(db),
                )
            processed, ingested, errors = (
                outcome["processed"],
                outcome["ingested"],
                outcome["errors"],
            )
            # Noticias a Qdrant (W-G2, app/services/news_rag.py): best-effort
            # y solo si hay algo nuevo; con NEWS_RAG_ENABLED=false no hace
            # nada. Un fallo aqui nunca tumba el barrido de noticias.
            news_rag_stats: dict[str, Any] = {"status": "skipped", "indexed": 0, "skipped": {}}
            if ingested:
                try:
                    from app.services.news_rag import ingest_news_to_rag

                    news_rag_stats = ingest_news_to_rag(
                        db, tickers=[c.ticker for c in companies if c.ticker]
                    )
                except Exception:  # noqa: BLE001 - best-effort, el barrido ya termino
                    logger.warning("news_rag ingest failed actor=%s", actor_name, exc_info=True)
                    news_rag_stats = {"status": "error", "indexed": 0, "skipped": {}}
            return {
                "status": finalize_status(_batch_status(processed, errors), deadline.truncated),
                "actor": actor_name,
                "scope": scope,
                "feeds_processed": processed,
                "news_ingested": ingested,
                "news_rag": news_rag_stats,
                "truncated": deadline.truncated,
                "errors": errors,
            }
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id, user_id=user_id, ticker=ticker)


# --- Universo US: una descarga de red global, persistencia explicita por tenant ---
#
# Medido en prod (9-nov-2026): ticker_news_refresh_universe encolaba una
# pasada del universo US completo POR tenant activo (enqueue_for_all_tenants
# con scope="all"): ~34 min de red cada una y cabeza de cola medida de
# ~104 min. La descarga solo depende del ticker (misma URL de Yahoo para
# todos los tenants); lo estrictamente de tenant es el etiquetado y la
# ingesta. Patron «una descarga global, copias persistidas por tenant»:
# refresh_ticker_news_universe
# descarga cada feed UNA vez y deja el resultado crudo en Redis;
# persist_ticker_news_universe (un mensaje por tenant) etiqueta e ingiere su
# propio universo desde esa cache, con fail-open a red en miss. Ningun
# tenant ve mas ni menos datos que antes: mismo universo, mismo etiquetado,
# misma ingesta y TTL de cache (3 h) menor que la cadencia (6 h).
_YAHOO_UNIVERSE_CACHE_TTL_SECONDS = 3 * 3600


def _yahoo_universe_cache_key(ticker: str) -> str:
    return f"ticker_news:universe:yahoo:{ticker.upper()}"


def _yahoo_universe_cache_get(client, ticker: str):
    """Resultado crudo cacheado del feed Yahoo de un ticker, o None (sin Redis, miss o payload corrupto)."""
    if client is None:
        return None
    try:
        raw = client.get(_yahoo_universe_cache_key(ticker))
    except Exception:  # noqa: BLE001 — cache fail-open
        return None
    if not raw:
        return None
    try:
        import json as _json

        from app.services.connectors.base import ConnectorItem, ConnectorResult

        payload = _json.loads(raw)
        items = [
            ConnectorItem(
                source=item.get("source", "rss"),
                title=item.get("title", ""),
                url=item.get("url"),
                summary=item.get("summary", ""),
                published_at=(
                    datetime.fromisoformat(item["published_at"]) if item.get("published_at") else None
                ),
                ticker=item.get("ticker"),
                item_type=item.get("item_type", "news"),
                external_id=item.get("external_id"),
                headline_from_source=item.get("headline_from_source", True),
                metadata=item.get("metadata") or {},
            )
            for item in payload.get("items", [])
        ]
        return ConnectorResult(
            source=payload.get("source", "rss"),
            items=items,
            errors=list(payload.get("errors", [])),
            metadata={**(payload.get("metadata") or {}), "ticker_news_cache": "hit"},
        )
    except Exception:  # noqa: BLE001 — payload corrupto: como un miss
        return None


def _yahoo_universe_cache_set(client, ticker: str, result) -> None:
    """Cachea el feed crudo (tambien vacio: una respuesta fresca sin items)."""
    if client is None:
        return
    try:
        import json as _json

        payload = {
            "source": result.source,
            "errors": list(result.errors),
            "metadata": dict(result.metadata or {}),
            "items": [
                {**item.as_dict(), "headline_from_source": item.headline_from_source}
                for item in result.items
            ],
        }
        # redis-py depreco setex (DeprecationWarning desde 2.6.12): set con ex=ttl
        client.set(
            _yahoo_universe_cache_key(ticker),
            _json.dumps(payload, ensure_ascii=False),
            ex=_YAHOO_UNIVERSE_CACHE_TTL_SECONDS,
        )
    except Exception:  # noqa: BLE001 — cache fail-open
        return


@dramatiq.actor(max_retries=2, min_backoff=15_000, time_limit=2 * 3600 * 1000,
              queue_name=YAHOO_QUEUE_NAME)
@_coalesce_on_success("refresh_ticker_news_universe", 5 * 3600)
def refresh_ticker_news_universe() -> dict[str, Any]:
    """Descarga global del universo US: cada feed Yahoo UNA vez por ciclo.

    Sin tenant: la URL solo depende del ticker. Al terminar encola un
    persist_ticker_news_universe por tenant activo (copias persistidas
    explicitas). Relevo del antiguo enqueue_for_all_tenants(scope="all").
    """
    actor_name = "refresh_ticker_news_universe"
    from app.services.provider_brake import PROVIDER_BRAKES, is_open, record_429, record_success
    from app.services.ticker_news_lane import Deadline, finalize_status, is_us_listed, yahoo_feed_url

    contexts = tenant_contexts()
    if not contexts:
        return {"status": "skipped", "actor": actor_name, "reason": "no_tenants"}
    try:
        brake_client = _redis_client()
    except Exception:  # noqa: BLE001 - fail-open
        brake_client = None
    if is_open(brake_client, "yahoo"):
        if _current_message_is_retry_or_delayed():
            # Trabajo ya aceptado: no ack sin trabajar; reprogramar tras la pausa.
            raise dramatiq.Retry(
                "Freno de Yahoo abierto (429): descarga global reprogramada tras la pausa",
                delay=PROVIDER_BRAKES["yahoo"].cooldown_s * 1000,
            )
        return {"status": "skipped", "actor": actor_name, "reason": "provider_brakes_open"}
    # Union del universo US de todos los tenants: la URL solo depende del ticker.
    universe: dict[str, str] = {}
    for ctx_tenant, ctx_user in contexts:
        db = _session(ctx_tenant, ctx_user)
        try:
            for company in _companies(db):
                if company.ticker and is_us_listed(company):
                    universe[company.ticker.upper()] = company.ticker
        finally:
            db.close()
    from app.services.feed_ingestion_service import FeedIngestionService

    service = FeedIngestionService()
    deadline = Deadline(6600)  # margen de 10 min bajo el time_limit de 2 h
    processed = 0
    errors: list[dict] = []
    for key in sorted(universe):
        if deadline.expired():
            break
        if is_open(brake_client, "yahoo"):
            # Recheck por unidad: el freno se abrio a mitad de ciclo (429 de
            # un feed anterior). Cortar la descarga en vez de seguir pegando
            # al proveedor; el viejo carril por tenant filtraba con is_open
            # en CADA compania. En mensaje reintentado/retrasado se reprograma
            # el resto tras la pausa; en primer intento se reporta y el hueco
            # lo repone el siguiente ciclo (los tenants ingieren lo cacheado).
            if _current_message_is_retry_or_delayed():
                raise dramatiq.Retry(
                    "Freno de Yahoo abierto (429) a mitad de descarga: resto reprogramado tras la pausa",
                    delay=PROVIDER_BRAKES["yahoo"].cooldown_s * 1000,
                )
            errors.append({
                "source": "yahoo",
                "message": "freno abierto (429) a mitad de ciclo: descarga cortada",
            })
            break
        ticker = universe[key]
        try:
            result = _run(service.poll_rss(yahoo_feed_url(ticker), ticker=ticker, max_items=30))
            errors.extend(
                {"ticker": ticker, "source": "yahoo", "message": message}
                for message in result.errors
            )
            if result.status == "error":
                # Solo el 429 alimenta el freno (fallo de cuota del
                # proveedor); un 404/500 es otro problema.
                if any(_status_from_message(str(m)) == 429 for m in result.errors):
                    record_429(brake_client, "yahoo")
            else:
                record_success(brake_client, "yahoo")
                # Solo se cachea lo descargado con exito: en miss la
                # persistencia por tenant reintenta ese feed (fail-open).
                _yahoo_universe_cache_set(brake_client, ticker, result)
                processed += 1
        except Exception as exc:  # noqa: BLE001 - un feed roto no tumba la descarga
            errors.append(
                {"ticker": ticker, "source": "yahoo",
                 "type": type(exc).__name__, "message": redact_secrets(str(exc))}
            )
        time.sleep(1.5)
        if deadline.expired():  # post-unidad: el ultimo feed tambien cuenta
            break
    # Copias persistidas explicitas por tenant: cada una etiqueta e ingiere
    # su propio universo desde la cache global.
    queued = []
    for ctx_tenant, ctx_user in contexts:
        message = coalesced_send(persist_ticker_news_universe, ctx_tenant, ctx_user)
        entry: dict[str, Any] = {"tenant_id": ctx_tenant, "user_id": ctx_user}
        if message is None:
            entry["suppressed"] = True
        else:
            entry["message_id"] = str(message.message_id)
        queued.append(entry)
    return {
        "status": finalize_status(_batch_status(processed, errors), deadline.truncated),
        "actor": actor_name,
        "universe": len(universe),
        "feeds_fetched": processed,
        "truncated": deadline.truncated,
        "errors": errors,
        "queued": queued,
    }


@dramatiq.actor(max_retries=2, min_backoff=15_000, time_limit=3600 * 1000,
              queue_name=YAHOO_QUEUE_NAME)
@_coalesce_on_success("persist_ticker_news_universe", 5 * 3600, ("tenant_id",))
def persist_ticker_news_universe(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Persistencia por tenant del universo US desde la cache global.

    Etiqueta e ingiere el universo US propio del tenant con los resultados
    crudos que dejo refresh_ticker_news_universe. En miss de cache (Redis
    caido, TTL agotado o feed no descargado por freno o truncado) cae a la
    red SOLO para ese feed: el split nunca deja al tenant con menos datos.
    """
    actor_name = "persist_ticker_news_universe"
    from app.services.provider_brake import is_open, record_429, record_success

    try:
        brake_client = _redis_client()
    except Exception:  # noqa: BLE001 - fail-open
        brake_client = None
    try:
        from app.services.connectors.base import ConnectorResult
        from app.services.feed_ingestion_service import FeedIngestionService
        from app.services.news_service import _ticker_evidence_level
        from app.services.ticker_news_lane import (
            Deadline,
            finalize_status,
            is_us_listed,
            label_yahoo,
            sweep,
            yahoo_feed_url,
        )

        db = _session(tenant_id, user_id)
        try:
            service = FeedIngestionService()
            companies = [c for c in _companies(db) if is_us_listed(c)]
            deadline = Deadline(3300)  # margen de 5 min bajo el time_limit de 1 h
            stats = {"cache_hits": 0, "live_fetches": 0}
            state = {"live": False}

            def _lanes(company):
                return [("yahoo", yahoo_feed_url(company.ticker))]

            def _fetch(company, lane, url):
                state["live"] = False
                cached = _yahoo_universe_cache_get(brake_client, company.ticker)
                if cached is not None:
                    stats["cache_hits"] += 1
                    return label_yahoo(cached, company, _ticker_evidence_level)
                if is_open(brake_client, "yahoo"):
                    # Freno abierto y feed sin cache: no reintentar contra el
                    # proveedor; el siguiente ciclo repone el hueco.
                    return ConnectorResult(
                        source="rss",
                        items=[],
                        errors=["freno yahoo abierto: feed sin cache no reintentado"],
                    )
                result = _run(service.poll_rss(url, ticker=company.ticker, max_items=30))
                stats["live_fetches"] += 1
                state["live"] = True
                if result.status == "error":
                    if any(_status_from_message(str(m)) == 429 for m in result.errors):
                        record_429(brake_client, "yahoo")
                else:
                    record_success(brake_client, "yahoo")
                    _yahoo_universe_cache_set(brake_client, company.ticker, result)
                return label_yahoo(result, company, _ticker_evidence_level)

            def _ingest(company, part):
                return service.ingest_news_result(
                    db,
                    part,
                    ticker=company.ticker,
                    news_lane=part.metadata.get("news_lane"),
                )

            # Mismo pin de catalogo que refresh_news: la ingesta anidada
            # sondea una fila por tanda en vez de releer las ~2.100.
            from app.services.company_catalog import pinned_catalog

            with pinned_catalog(db):
                outcome = sweep(
                    companies,
                    _lanes,
                    _fetch,
                    _ingest,
                    deadline,
                    # La red ya se pago en la descarga global: el pacing de 1,5 s
                    # solo aplica a los fail-open en vivo.
                    pause=lambda: time.sleep(1.5) if state["live"] else None,
                    on_error=lambda: _rollback(db),
                )
            processed, ingested, errors = (
                outcome["processed"],
                outcome["ingested"],
                outcome["errors"],
            )
            return {
                "status": finalize_status(_batch_status(processed, errors), deadline.truncated),
                "actor": actor_name,
                "scope": "all",
                "feeds_processed": processed,
                "news_ingested": ingested,
                "cache_hits": stats["cache_hits"],
                "live_fetches": stats["live_fetches"],
                "truncated": deadline.truncated,
                "errors": errors,
            }
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id, user_id=user_id)


@dramatiq.actor(max_retries=2, min_backoff=15_000, queue_name=ALERT_QUEUE_NAME)
@_coalesce_on_success("reconcile_alert_analyses", 50 * 60, ("tenant_id",), ok_statuses=("ok", "skipped"))
def reconcile_alert_analyses(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Queue AlertAnalysis rows for tracked_news alerts that never got one.

    Independent of NewsEvent eligibility: the evaluate() repair only runs
    while the event passes its filter, so a lost row whose event aged out
    would never be recovered. queue_analysis stays the honest gate.
    """
    actor_name = "reconcile_alert_analyses"
    from app.services.alert_analysis_service import reconcile_missing_analyses

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("reconcile_alert_analyses", exc, tenant_id=tenant_id)
    try:
        lease = acquire_job_lease(
            f"reconcile_alert_analyses:{tenant_id}",
            ttl_seconds=900,
            redis_url=_lease_redis_url(),
        )
    except Exception:
        db.close()
        raise
    if lease is None:
        db.close()
        return {"actor": actor_name, "status": "skipped", "reason": "lease_held"}
    try:
        stats = reconcile_missing_analyses(db)
        return {"actor": actor_name, "status": "ok", **stats}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        release_job_lease(
            f"reconcile_alert_analyses:{tenant_id}",
            lease,
            redis_url=_lease_redis_url(),
        )
        db.close()


# --- Carril macro: dedupe entre tenants y disyuntor ante GDELT caído ---
#
# Medido en prod (30-oct-2026): GDELT inalcanzable desde la VM (HTTP 000 y
# 429 sostenido), 0 eventos macro en 72h y cada ciclo horario quemaba 13
# timeouts por tenant. Dos frenos:
# - Cache Redis por tema (TTL < 1h): el primer tenant que sondea un tema
#   cachea el lote; el resto de tenants ingiere desde cache sin red. N->1
#   llamadas GDELT por ciclo. Fail-open: sin Redis, comportamiento previo.
# - Disyuntor: 2 fallos de transporte seguidos (no-429: timeout, DNS,
#   conexión) abortan el ciclo en vez de quemar las 13 consultas contra una
#   fuente caída. El 429 tipado sigue su vía (reencolar tras la ventana).
_GDELT_MACRO_CACHE_TTL_SECONDS = 55 * 60
_GDELT_MACRO_CIRCUIT_THRESHOLD = 2


def _gdelt_macro_cache_key(theme: str) -> str:
    return f"gdelt:macro:last:{theme}"


def _gdelt_macro_cache_get(client, theme: str):
    """Lote cacheado de un tema, o None (sin Redis, miss o payload corrupto)."""
    result = _gdelt_cache_get(client, _gdelt_macro_cache_key(theme))
    if result is not None:
        result.metadata["macro_cache"] = "hit"
    return result


def _gdelt_cache_get(client, key: str):
    """Lote cacheado bajo ``key``, o None (sin Redis, miss o payload corrupto)."""
    if client is None:
        return None
    try:
        raw = client.get(key)
    except Exception:  # noqa: BLE001 — cache fail-open
        return None
    if not raw:
        return None
    try:
        import json as _json

        from app.services.connectors.base import ConnectorItem, ConnectorResult

        payload = _json.loads(raw)
        items = [
            ConnectorItem(
                source=item.get("source", "gdelt"),
                title=item.get("title", ""),
                url=item.get("url"),
                summary=item.get("summary", ""),
                published_at=(
                    datetime.fromisoformat(item["published_at"]) if item.get("published_at") else None
                ),
                ticker=item.get("ticker"),
                item_type=item.get("item_type", "news"),
                external_id=item.get("external_id"),
                headline_from_source=item.get("headline_from_source", True),
                metadata=item.get("metadata") or {},
            )
            for item in payload.get("items", [])
        ]
        return ConnectorResult(
            source=payload.get("source", "gdelt"),
            items=items,
            errors=list(payload.get("errors", [])),
            metadata={**(payload.get("metadata") or {}), "gdelt_cache": "hit"},
        )
    except Exception:  # noqa: BLE001 — payload corrupto: como un miss
        return None


def _gdelt_macro_cache_set(client, theme: str, result) -> None:
    """Cachea el lote (también vacío: una respuesta fresca sin items)."""
    _gdelt_cache_set(client, _gdelt_macro_cache_key(theme), result, _GDELT_MACRO_CACHE_TTL_SECONDS)


def _gdelt_cache_set(client, key: str, result, ttl_seconds: int) -> None:
    if client is None:
        return
    try:
        import json as _json

        payload = {
            "source": result.source,
            "errors": list(result.errors),
            "metadata": dict(result.metadata or {}),
            "items": [
                {**item.as_dict(), "headline_from_source": item.headline_from_source} for item in result.items
            ],
        }
        # redis-py depreco setex (DeprecationWarning desde 2.6.12): set con ex=ttl
        client.set(key, _json.dumps(payload, ensure_ascii=False), ex=ttl_seconds)
    except Exception:  # noqa: BLE001 — cache fail-open
        return


# Presupuesto del barrido macro: deja ~3 min de margen hasta el TimeLimit
# por defecto (10 min) para el tema en vuelo y su ingesta.
MACRO_NEWS_BUDGET_SECONDS = 420


@dramatiq.actor(max_retries=6, min_backoff=60_000, max_backoff=900_000, queue_name=GDELT_QUEUE_NAME)
@_coalesce_on_success("refresh_macro_news", 50 * 60, ("tenant_id",))
def refresh_macro_news(
    tenant_id: int | None = None,
    user_id: str | None = None,
    max_records: int = 15,
) -> dict[str, Any]:
    """Carril macro: consultas GDELT por tema, sin ticker, news_lane=macro.

    Los eventos quedan con company_id NULL (sin detección de empresa por
    texto) y metadata news_lane/macro_theme en la transacción de creación.
    No alimentan alertas tracked (sin empresa, fail-closed) ni mueven tesis;
    alimentan el feed macro y el análisis de segundo orden.
    """
    actor_name = "refresh_macro_news"
    try:
        gdelt_client = _redis_client()
    except Exception:  # noqa: BLE001 - fail-open
        gdelt_client = None
    if _gdelt_circuit_open(gdelt_client):
        from app.workers.rate_limit_retry import retries_exhausted

        if _current_message_is_retry_or_delayed() and not retries_exhausted():
            # Trabajo ya aceptado: NO se ack sin trabajar. Se reprograma
            # tras el TTL del disyuntor (con jitter: los lotes reprogramados
            # no vuelven todos en el mismo segundo); el coalescer libera su
            # claim al propagarse el Retry (except BaseException -> _release).
            # En el ultimo intento se descarta en silencio: otro Retry iria
            # a dead-letter y el siguiente tick repone el lote.
            delay_ms = GDELT_CIRCUIT_TTL_SECONDS * 1000 + _retry_jitter_ms(GDELT_CIRCUIT_TTL_SECONDS * 100)
            logger.warning(
                "%s: disyuntor GDELT abierto, reintento en %ss (motivo=gdelt_circuit_open)",
                actor_name,
                delay_ms // 1000,
            )
            raise dramatiq.Retry(
                "Disyuntor GDELT abierto: lote reprogramado tras su TTL",
                delay=delay_ms,
            )
        return {"status": "skipped", "actor": actor_name, "reason": "gdelt_circuit_open"}
    try:
        from app.services.feed_ingestion_service import FeedIngestionService
        from app.services.macro_news import MACRO_NEWS_LANE, iter_macro_queries

        db = _session(tenant_id, user_id)
        try:
            lease = acquire_job_lease(
                f"refresh_macro_news:{tenant_id}",
                ttl_seconds=1800,
                redis_url=_lease_redis_url(),
            )
        except Exception:
            db.close()
            raise
        if lease is None:
            db.close()
            return {"actor": actor_name, "status": "skipped", "reason": "lease_held"}
        try:
            service = FeedIngestionService()
            processed = ingested = 0
            errors: list[dict] = []
            consecutive_failures = 0
            try:
                cache_client = _redis_client()
            except Exception:  # noqa: BLE001 — cache fail-open
                cache_client = None
            from app.services.ticker_news_lane import Deadline, finalize_status

            # Sin presupuesto, 10 temas con pacing GDELT (hasta 120 s por
            # consulta) y reintentos 429 en linea pasaban de los 10 min del
            # TimeLimit y el lote moria entero (prod, 1-nov). Corte limpio
            # entre temas: los restantes los cubre el siguiente tick.
            deadline = Deadline(MACRO_NEWS_BUDGET_SECONDS)
            for theme, query in iter_macro_queries():
                if deadline.expired():
                    break
                result = _gdelt_macro_cache_get(cache_client, theme)
                if result is None:
                    # EV-5007: la ingesta del tema anterior puede dejar la
                    # sesion en transaccion (autobegin por SELECT de dedupe).
                    # poll_gdelt hace red con pacing de hasta 120 s, igual al
                    # idle_in_transaction_session_timeout (120000 ms): Postgres
                    # mata la conexion y el siguiente INSERT falla. Se libera
                    # antes de la red; si el commit falla, el except de abajo
                    # hace rollback y cuenta el fallo (fail closed).
                    try:
                        if db.in_transaction():
                            db.commit()
                        result = _run(service.poll_gdelt(query, ticker=None, max_records=max_records))
                    except Exception as exc:
                        _rollback(db)
                        from app.services.connectors.gdelt import GdeltRateLimited

                        if isinstance(exc, GdeltRateLimited):
                            _raise_gdelt_retry(exc)
                        consecutive_failures += 1
                        errors.append(
                            {
                                "theme": theme,
                                "source": "gdelt",
                                "type": type(exc).__name__,
                                "message": str(exc),
                            }
                        )
                        if consecutive_failures >= _GDELT_MACRO_CIRCUIT_THRESHOLD:
                            errors.append(
                                {
                                    "theme": None,
                                    "source": "gdelt",
                                    "type": "circuit_open",
                                    "message": (
                                        "GDELT no responde: ciclo abortado tras "
                                        f"{consecutive_failures} fallos seguidos; "
                                        "los temas restantes quedan para el próximo tick"
                                    ),
                                }
                            )
                            _gdelt_circuit_trip(gdelt_client)
                            break
                        continue
                    if result.status == "error":
                        # El conector no lanza: ante red caída devuelve
                        # ConnectorResult.failed. Sin esto el disyuntor no se
                        # abría nunca y el fallo quedaba cacheado 55 min para
                        # todos los tenants.
                        consecutive_failures += 1
                        errors.extend(
                            {"theme": theme, "source": "gdelt", "message": error} for error in result.errors
                        )
                        if consecutive_failures >= _GDELT_MACRO_CIRCUIT_THRESHOLD:
                            errors.append(
                                {
                                    "theme": None,
                                    "source": "gdelt",
                                    "type": "circuit_open",
                                    "message": (
                                        "GDELT no responde: ciclo abortado tras "
                                        f"{consecutive_failures} fallos seguidos; "
                                        "los temas restantes quedan para el próximo tick"
                                    ),
                                }
                            )
                            _gdelt_circuit_trip(gdelt_client)
                            break
                        continue
                    consecutive_failures = 0
                    _gdelt_success_recorded(gdelt_client)
                    _gdelt_macro_cache_set(cache_client, theme, result)
                if result.errors:
                    errors.extend(
                        {"theme": theme, "source": "gdelt", "message": error} for error in result.errors
                    )
                ingestion = service.ingest_news_result(
                    db,
                    result,
                    ticker=None,
                    news_lane=MACRO_NEWS_LANE,
                    macro_theme=theme,
                    detect_company=False,
                )
                if result.status != "error":
                    processed += 1
                ingested += int(ingestion.get("created", 0))
            return {
                "status": finalize_status(_batch_status(processed, errors), deadline.truncated),
                "actor": actor_name,
                "themes_processed": processed,
                "news_ingested": ingested,
                "truncated": deadline.truncated,
                "errors": errors,
            }
        finally:
            release_job_lease(
                f"refresh_macro_news:{tenant_id}",
                lease,
                redis_url=_lease_redis_url(),
            )
            db.close()
    except dramatiq.Retry:
        raise
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id, user_id=user_id)


@dramatiq.actor(max_retries=3, min_backoff=30_000, queue_name=DOCUMENTS_QUEUE_NAME)
def process_document(
    ticker: str,
    title: str,
    url: str,
    source_type: str,
    published_at: str | None = None,
    tenant_id: int | None = None,
    user_id: str | None = None,
    filing_metadata: dict | None = None,
) -> dict[str, Any]:
    actor_name = "process_document"
    try:
        from app.services.feed_ingestion_service import FeedIngestionService

        published = datetime.fromisoformat(published_at.replace("Z", "+00:00")) if published_at else None
        db = _session(tenant_id, user_id)
        try:
            from app.workers.ingest_slot import document_ingest_slot

            # Una ingesta pesada por proceso (defecto): descarga + Docling +
            # embeddings no se solapan entre hilos del worker (5-nov-2026).
            with document_ingest_slot().hold():
                result = _run(
                    FeedIngestionService().ingest_document_url(
                        db,
                        ticker=ticker,
                        title=title,
                        url=url,
                        source_type=source_type,
                        published_at=published,
                        filing_metadata=filing_metadata,
                    )
                )
            return {"status": result.get("status", "ok"), "actor": actor_name, "result": result}
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error(
            actor_name,
            exc,
            tenant_id=tenant_id,
            user_id=user_id,
            ticker=ticker,
            url=url,
            source_type=source_type,
        )


@dramatiq.actor(max_retries=3, min_backoff=30_000, queue_name=DOCUMENTS_QUEUE_NAME)
def process_document_structured(
    ticker: str,
    title: str,
    url: str,
    source_type: str,
    published_at: str | None = None,
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Carril pesado de ingesta (worker-only): igual que process_document pero
    con el conversor Docling habilitado para PDFs con estructura (tablas/XBRL/
    escaneado, 0.3-3 s/pagina en CPU). NUNCA encolar desde la ruta sincrona de
    FastAPI para servir una respuesta: ahi se usa el carril rapido (o se
    encola este actor para reproceso diferido). Sin docling instalado degrada
    al carril rapido/clasico con warnings, nunca falla opaco.
    """
    actor_name = "process_document_structured"
    try:
        from app.services.docling_pipeline import docling_heavy_context
        from app.services.feed_ingestion_service import FeedIngestionService

        published = datetime.fromisoformat(published_at.replace("Z", "+00:00")) if published_at else None
        db = _session(tenant_id, user_id)
        try:
            from app.workers.ingest_slot import document_ingest_slot

            with document_ingest_slot().hold(), docling_heavy_context():
                result = _run(
                    FeedIngestionService().ingest_document_url(
                        db,
                        ticker=ticker,
                        title=title,
                        url=url,
                        source_type=source_type,
                        published_at=published,
                    )
                )
            return {"status": result.get("status", "ok"), "actor": actor_name, "result": result}
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error(
            actor_name,
            exc,
            tenant_id=tenant_id,
            user_id=user_id,
            ticker=ticker,
            url=url,
            source_type=source_type,
        )


@dramatiq.actor(max_retries=1)
@_coalesce_on_success("consolidate_memory", 20 * 3600, ("tenant_id",))
def consolidate_memory(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    actor_name = "consolidate_memory"
    try:
        from sqlalchemy import select

        from app.models import MemoryItem

        db = _session(tenant_id, user_id)
        try:
            items = list(
                db.scalars(
                    select(MemoryItem).where(MemoryItem.status == "active").order_by(MemoryItem.id)
                ).all()
            )
            canonical: dict[tuple, Any] = {}
            merged = 0
            for item in items:
                normalized = re.sub(r"\s+", " ", item.content.strip().lower())
                key = (item.company_id, item.scope, item.memory_type, normalized)
                existing = canonical.get(key)
                if existing is None:
                    canonical[key] = item
                    continue
                existing.importance = max(existing.importance, item.importance)
                existing.metadata_ = {
                    **(existing.metadata_ or {}),
                    "last_consolidated_at": datetime.now(UTC).isoformat(),
                }
                item.status = "consolidated"
                item.metadata_ = {
                    **(item.metadata_ or {}),
                    "consolidated_into": existing.id,
                }
                merged += 1
            db.commit()
            return {
                "status": "ok",
                "actor": actor_name,
                "active_scanned": len(items),
                "duplicates_consolidated": merged,
            }
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id, user_id=user_id)


@dramatiq.actor(max_retries=1)
@_coalesce_on_success("scan_contradictions", 50 * 60, ("tenant_id",))
def scan_contradictions(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    actor_name = "scan_contradictions"
    try:
        from sqlalchemy import select

        from app.models import Claim, ClaimEvidence, ThesisChange
        from app.services.thesis_change_types import claim_change_type

        db = _session(tenant_id, user_id)
        try:
            # Proyeccion: solo claim_id (las columnas Text de evidencia no se usan).
            evidence_claim_ids = list(
                db.scalars(
                    select(ClaimEvidence.claim_id).where(ClaimEvidence.evidence_type == "contradicts")
                ).all()
            )
            claim_ids = set(evidence_claim_ids)
            claims = list(db.scalars(select(Claim).where(Claim.id.in_(claim_ids))).all()) if claim_ids else []
            # Proyeccion: solo affected_claim_ids (la columna Text summary no se usa).
            existing_affected = list(
                db.scalars(
                    select(ThesisChange.affected_claim_ids).where(
                        ThesisChange.change_type == claim_change_type("contradicted")
                    )
                ).all()
            )
            already_flagged = {
                claim_id for affected in existing_affected for claim_id in (affected or [])
            }
            created = 0
            for claim in claims:
                claim.status = "contradicted"
                claim.last_reviewed_at = datetime.now(UTC)
                if claim.id in already_flagged:
                    continue
                db.add(
                    ThesisChange(
                        company_id=claim.company_id,
                        from_version_id=claim.thesis_version_id,
                        to_version_id=claim.thesis_version_id,
                        change_type=claim_change_type("contradicted"),
                        impact_direction="negative",
                        materiality_score=claim.materiality_score,
                        summary=f"La evidencia automática encontró contradicciones con la afirmación: {claim.statement[:220]}",
                        affected_claim_ids=[claim.id],
                        affected_metrics=[],
                        requires_review=True,
                    )
                )
                created += 1
            db.commit()
            return {
                "status": "ok",
                "actor": actor_name,
                "contradictory_evidence": len(evidence_claim_ids),
                "claims_flagged": len(claims),
                "changes_created": created,
            }
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id, user_id=user_id)


# Margen de 5 min sobre el time_limit de 25 min (1 empresa en vuelo ~120 s + congelado).
COLLECT_ESTIMATES_BUDGET_SECONDS = 1200


@dramatiq.actor(max_retries=2, min_backoff=60_000, time_limit=1_500_000)
@_coalesce_on_success("collect_analyst_estimates", 20 * 3600, ("tenant_id", "ticker"))
def collect_analyst_estimates(
    tenant_id: int | None = None, user_id: str | None = None, ticker: str | None = None
) -> dict[str, Any]:
    """Recogida diaria de estimaciones de analistas citadas en prensa para la watchlist
    del tenant (``analyst_press_estimates``, sin modelo). Acumula el histórico por
    firma y año con el que ``analyst_consensus`` mide la precisión de cada firma."""
    from sqlalchemy import select

    from app.models import Company, WatchItem
    from app.services.analyst_press_estimates import refresh_press_estimates

    try:
        db = _session(tenant_id, user_id)
        try:
            if type(tenant_id) is not int:
                return {"actor": "collect_analyst_estimates", "status": "skipped", "reason": "sin tenant"}
            symbols = [ticker.upper()] if ticker else [w.symbol for w in db.scalars(
                select(WatchItem).where(WatchItem.tenant_id == tenant_id).order_by(WatchItem.id)).all()]
            done: dict[str, Any] = {}
            from app.services.ticker_news_lane import Deadline

            # EV-5012: cada empresa puede tardar hasta ~120 s de red; una
            # watchlist larga superaba el time_limit (25 min) y el actor moria
            # entero. Corte limpio entre empresas: las restantes las cubre el
            # siguiente tick (status "partial": el coalescer no marca fresco).
            deadline = Deadline(COLLECT_ESTIMATES_BUDGET_SECONDS)
            skipped = 0
            from app.services.analyst_press_estimates import order_by_oldest_refresh, record_collect_failure

            companies = db.scalars(select(Company).where(Company.ticker.in_(symbols or ["-"]))).all()
            for company in order_by_oldest_refresh(db, tenant_id, list(companies)):
                if deadline.expired():
                    skipped += 1
                    continue
                try:
                    # Sin savepoint: refresh_press_estimates y ensure_backfill liberan la
                    # transaccion antes de su red (EV-5007); el except hace rollback.
                    res = refresh_press_estimates(db, company, tenant_id, max_articles=15, timeout=120.0)
                    db.commit()
                    done[company.ticker] = len(res.get("stored") or [])
                    # Historial de la guía desde 8-K antiguos (una vez) y foto diaria del consenso
                    # propio: así cada estimación queda congelada antes de su resultado.
                    from app.services.estimate_accuracy import freeze_consensus
                    from app.services.guidance_backfill import ensure_backfill
                    from app.services.own_consensus import build_company_consensus

                    ensure_backfill(db, company, tenant_id)
                    freeze_consensus(db, company, tenant_id, build_company_consensus(db, company, tenant_id))
                    db.commit()
                except Exception as exc:  # noqa: BLE001 - una empresa no para a las demás
                    db.rollback()
                    done[company.ticker] = type(exc).__name__
                    # Backoff: no queda primera para siempre en el orden de la proxima corrida.
                    try:
                        record_collect_failure(db, company, tenant_id, exc)
                        db.commit()
                    except Exception:  # noqa: BLE001 - la marca es best-effort
                        db.rollback()
            if deadline.truncated:
                return {"actor": "collect_analyst_estimates", "status": "partial", "stored": done,
                        "truncated": True, "skipped_companies": skipped}
            return {"actor": "collect_analyst_estimates", "status": "ok", "stored": done}
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error("collect_analyst_estimates", exc, tenant_id=tenant_id)


# Presupuesto por corrida de review_theses: una tesis por empresa con LLM;
# el presupuesto se comprueba ENTRE empresas, asi que el tiempo maximo de la
# corrida es presupuesto + una tesis en vuelo. Con el TimeLimit por defecto de
# Dramatiq (10 min) solo quedaban 4 min para esa tesis y la primera tesis de
# un tenant tarda ~241 s (prod, compose_thesis): 20 de 338 corridas murieron por
# TimeLimitExceeded. El limite explicito deja margen de sobra; el presupuesto
# sigue cortando el barrido y el resto sigue en una continuacion con cursor.
REVIEW_THESES_BUDGET_SECONDS = 360
REVIEW_THESES_TIME_LIMIT_MS = 1_800_000


@dramatiq.actor(max_retries=1, time_limit=300_000)
@_coalesce_on_success("precompute_research", 20 * 3600, ("tenant_id",))
def precompute_research(
    tenant_id: int | None = None, user_id: str | None = None
) -> dict[str, Any]:
    """Cola de precálculo de investigación (P0, tras flag).

    Encola ``review_theses`` por ticker para cartera y watchlist cuya
    evidencia material cambió o cuya tesis venció la ventana de
    frescura; los tickers con caché vigente se saltan sin gastar LLM.
    Apagado por defecto (``research_precompute_enabled``): encenderlo
    adelanta la misma generación que haría la revisión diaria, para que
    la ficha abra con la investigación ya hecha. Tope por corrida en
    ``research_precompute_limit``; el resto queda para la siguiente.
    """
    actor_name = "precompute_research"
    try:
        settings = get_settings()
        if not settings.research_precompute_enabled:
            return {"status": "skipped", "actor": actor_name, "reason": "flag_apagado"}
        if type(tenant_id) is not int or not user_id:
            return {"status": "skipped", "actor": actor_name, "reason": "sin tenant"}
        from app.core.i18n import language_from_db
        from app.services.research_cache import plan_precompute
        from app.services.thesis_service import PROMPT_VERSION

        db = _session(tenant_id, user_id)
        try:
            plan = plan_precompute(
                db,
                prompt_version=PROMPT_VERSION,
                language=language_from_db(db),
                max_age_hours=settings.research_cache_max_age_hours,
                limit=settings.research_precompute_limit,
            )
        finally:
            db.close()
        enqueued: list[str] = []
        suppressed: list[str] = []
        for ticker in plan["to_enqueue"]:
            message = coalesced_send(
                review_theses,
                tenant_id=tenant_id,
                user_id=str(user_id),
                ticker=ticker,
            )
            (enqueued if message is not None else suppressed).append(ticker)
        return {
            "status": "ok",
            "actor": actor_name,
            "considered": plan["considered"],
            "cache_hits": plan["cache_hits"],
            "enqueued": enqueued,
            "suppressed": suppressed,
            "deferred": plan["deferred"],
        }
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)


@dramatiq.actor(max_retries=1, time_limit=300_000)
@_coalesce_on_success("backfill_watchlist_theses", 20 * 3600, ("tenant_id",))
def backfill_watchlist_theses(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Encola (por la via de siempre) la tesis de las empresas de la watchlist
    que no la tienen o se quedaron en «datos insuficientes» hace dias."""
    from app.services.tracked_analysis import backfill_watchlist_theses as backfill

    try:
        db = _session(tenant_id, user_id)
        try:
            result = {"actor": "backfill_watchlist_theses", **backfill(db)}
            try:
                from app.services.tracked_analysis import sweep_universe_theses

                result["universe"] = sweep_universe_theses(db)
            except Exception as exc:  # noqa: BLE001 - el barrido nunca rompe el backfill
                logger.warning("barrido universo tesis fallo: %s", type(exc).__name__)
            return result
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error("backfill_watchlist_theses", exc, tenant_id=tenant_id)


@dramatiq.actor(max_retries=1, time_limit=600_000)
@_coalesce_on_success(
    "sweep_tracked_valuations", 20 * 3600, ("tenant_id",),
    bypass_arg="continuation",
)
def sweep_tracked_valuations(
    tenant_id: int | None = None, user_id: str | None = None,
    continuation: int = 0,
) -> dict[str, Any]:
    """Persiste la valoración determinista (sin LLM) de cartera/watchlist
    sin valor justo fresco: el lote de las listas solo lee corridas
    persistidas y la tesis puede estar bloqueada sin cuota del Cerebro.

    Si el barrido difiere empresas (límite/deadline), encola su
    continuación acotada: sin ella la cola diferida esperaba al tick
    del día siguiente y, con el orden por antigüedad, rotaba sin
    llegar nunca a cubrirse el mismo día. La continuación lleva
    bypass de coalescencia (es trabajo ya aceptado, no un tick nuevo)
    y tope de profundidad para no girar si el motor falla en serie.
    """
    from app.services.valuation_coverage import sweep_tracked_valuations as sweep

    try:
        db = _session(tenant_id, user_id)
        try:
            result = sweep(db)
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error("sweep_tracked_valuations", exc, tenant_id=tenant_id)
    deferred = result.get("deferred") or 0
    if deferred and continuation < 4:
        try:
            sweep_tracked_valuations.send(
                tenant_id, user_id, continuation=continuation + 1,
            )
            result = {**result, "continuation_queued": continuation + 1}
        except Exception:  # noqa: BLE001 - el tick diario repone el barrido
            logger.warning(
                "sweep_tracked_valuations: continuación no encolada "
                "(diferidas=%s)", deferred, exc_info=True,
            )
            result = {**result, "continuation_queued": None}
    return {"actor": "sweep_tracked_valuations", **result}


@dramatiq.actor(max_retries=1, time_limit=REVIEW_THESES_TIME_LIMIT_MS)
# La continuacion por deadline lleva start_after: entra en la clave y
# "partial" (truncado con continuacion encolada) conserva el claim, para que
# una copia duplicada del mismo tramo skippee en vez de re-ejecutarse y
# bifurcar la cadena (misma clase que #8170). Ventana 20 h < cadencia diaria.
@_coalesce_on_success(
    "review_theses",
    20 * 3600,
    ("tenant_id", "ticker", "start_after"),
    ok_statuses=("ok", "partial"),
)
def review_theses(
    tenant_id: int | None = None,
    user_id: str | None = None,
    ticker: str | None = None,
    start_after: str | None = None,
) -> dict[str, Any]:
    actor_name = "review_theses"
    try:
        from sqlalchemy import select

        from app.models import Company, ThesisChange
        from app.services.thesis_service import ThesisService

        db = _session(tenant_id, user_id)
        try:
            pending = list(
                db.scalars(select(ThesisChange).where(ThesisChange.requires_review.is_(True))).all()
            )
            company_ids = {change.company_id for change in pending if change.company_id}
            statement = select(Company)
            if ticker:
                statement = statement.where(Company.ticker == ticker.upper())
            elif company_ids:
                statement = statement.where(Company.id.in_(company_ids))
            else:
                return {
                    "status": "ok",
                    "actor": actor_name,
                    "companies_reviewed": 0,
                    "pending_changes": 0,
                    "reviews": [],
                }
            if start_after:
                statement = statement.where(Company.ticker > start_after)

            from app.services.ticker_news_lane import Deadline, finalize_status

            service = ThesisService()
            reviews: list[dict] = []
            errors: list[dict] = []
            deadline = Deadline(REVIEW_THESES_BUDGET_SECONDS)
            last_ticker: str | None = None
            for company in db.scalars(statement.order_by(Company.ticker)).all():
                if last_ticker is not None and deadline.expired():
                    break
                last_ticker = company.ticker
                try:
                    thesis = service.generate(db, company.ticker, force_new_version=False)
                    resolved = 0
                    for change in pending:
                        if change.company_id != company.id:
                            continue
                        thesis_created_at = thesis.created_at
                        change_created_at = change.created_at
                        if thesis_created_at and thesis_created_at.tzinfo is None:
                            thesis_created_at = thesis_created_at.replace(tzinfo=UTC)
                        if change_created_at and change_created_at.tzinfo is None:
                            change_created_at = change_created_at.replace(tzinfo=UTC)
                        thesis_is_newer = bool(
                            thesis_created_at and change_created_at and thesis_created_at >= change_created_at
                        )
                        if change.from_version_id != thesis.id and thesis_is_newer:
                            change.to_version_id = thesis.id
                            change.requires_review = False
                            resolved += 1
                    db.commit()
                    reviews.append(
                        {
                            "ticker": company.ticker,
                            "thesis_id": thesis.id,
                            "version": thesis.version,
                            "status": thesis.status,
                            "changes_resolved": resolved,
                        }
                    )
                except Exception as exc:
                    _rollback(db)
                    errors.append(
                        {
                            "ticker": company.ticker,
                            "type": type(exc).__name__,
                            "message": str(exc),
                        }
                    )
            if deadline.truncated:
                # Antes todas las empresas iban en una corrida y el TimeLimit
                # (10 min) la mataba a mitad (prod, 1-nov): sigue en otro
                # mensaje desde la ultima empresa tratada.
                review_theses.send(tenant_id=tenant_id, user_id=user_id, ticker=ticker, start_after=last_ticker)
            return {
                "status": finalize_status(_batch_status(len(reviews), errors), deadline.truncated),
                "actor": actor_name,
                "companies_reviewed": len(reviews),
                "pending_changes": len(pending),
                "reviews": reviews,
                "truncated": deadline.truncated,
                "errors": errors,
            }
        finally:
            db.close()
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id, user_id=user_id, ticker=ticker)


@dramatiq.actor(max_retries=1)
@_coalesce_on_success("run_daily_research", 20 * 3600, stale_after_seconds=None)
def run_daily_research() -> dict[str, Any]:
    actor_name = "run_daily_research"
    jobs: list[tuple[str, Any]] = [
        ("market_refresh", refresh_market_pipeline),
        ("sec_refresh", refresh_sec_filings),
        ("ir_refresh", refresh_ir_pages),
        ("rss_refresh", refresh_rss_feeds),
        ("news_refresh", refresh_news),
        ("memory_consolidation", consolidate_memory),
        ("contradiction_scan", scan_contradictions),
        # review_theses NO va aqui: tiene su propio cron (thesis_review, 07:00,
        # tras las noticias de run_daily_research) y estar en las dos listas lo
        # ejecutaba dos veces al dia por tenant.
    ]
    queued: list[dict] = []
    errors: list[dict] = []
    contexts = tenant_contexts()
    for tenant_id, user_id in contexts:
        for job_name, actor in jobs:
            try:
                message = actor.send(tenant_id, user_id)
                queued.append(
                    {
                        "job": job_name,
                        "tenant_id": tenant_id,
                        "user_id": user_id,
                        "message_id": _message_id(message),
                    }
                )
            except Exception as exc:
                errors.append(
                    {
                        "job": job_name,
                        "tenant_id": tenant_id,
                        "user_id": user_id,
                        "type": type(exc).__name__,
                        "message": str(exc),
                    }
                )
    return {
        "status": _batch_status(len(queued), errors),
        "actor": actor_name,
        "workflow": "DailyResearchWorkflow",
        "queued": queued,
        "errors": errors,
    }


@dramatiq.actor(max_retries=2, min_backoff=15_000)
@_coalesce_on_success("scan_insider_watchlist", 12 * 60, ("tenant_id", "lookback", "max_new_fetches"))
def scan_insider_watchlist(
    tenant_id: int | None = None,
    user_id: str | None = None,
    lookback: int = 20,
    max_new_fetches: int = 25,
) -> dict[str, Any]:
    """PR-3: escaneo acotado de Form 4 para la watchlist/cartera.

    Solo emisores seguidos; salta accessions ya persistidos (#82) y deja
    watermark + metricas en connector_states. Reintentos Dramatiq solo para
    fallos transitorios; los permanentes devuelven payload estructurado.
    """
    actor_name = "scan_insider_watchlist"
    try:
        from app.services import insider_monitor

        db = _session(tenant_id, user_id)
        # Ver refresh_market_pipeline: la sesion se abre antes del lease para
        # que un ValueError de _session no lo retenga hasta el TTL.
        try:
            lease = acquire_job_lease(
                f"scan_insider_watchlist:{tenant_id}",
                ttl_seconds=600,
                redis_url=_lease_redis_url(),
            )
        except Exception:
            # Si la adquisicion lanza (Redis caido, red, ...), la sesion abierta
            # justo arriba no puede quedar sin cerrar.
            db.close()
            raise
        if lease is None:
            db.close()
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        try:
            stats = insider_monitor.scan(
                db,
                tenant_id=tenant_id,
                lookback=lookback,
                max_new_fetches=max_new_fetches,
                backfill=True,
            )
        finally:
            release_job_lease(f"scan_insider_watchlist:{tenant_id}", lease, redis_url=_lease_redis_url())
            db.close()
        return {
            "status": stats["status"],
            "actor": actor_name,
            "tickers_scanned": stats["tickers_scanned"],
            "filings_seen": stats["filings_seen"],
            "filings_new": stats["filings_new"],
            "transactions_created": stats["transactions_created"],
            "errors": stats["errors"][:20],
        }
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)


@dramatiq.actor(max_retries=2, min_backoff=15_000)
@_coalesce_on_success("scan_schedule13dg_watchlist", 20 * 3600, ("tenant_id",))
def scan_schedule13dg_watchlist(
    tenant_id: int | None = None,
    user_id: str | None = None,
    lookback: int = 40,
    max_new_fetches: int = 10,
) -> dict[str, Any]:
    """Escaneo acotado de SC 13D/13G (titulares >5%) para la watchlist/cartera.

    Solo emisores seguidos; salta accessions ya persistidos y deja
    watermark + metricas en connector_states. Lo no parseable queda N/D
    (status="unparsed"), nunca inventado. Reintentos Dramatiq solo para
    fallos transitorios; los permanentes devuelven payload estructurado.
    """
    actor_name = "scan_schedule13dg_watchlist"
    try:
        from app.services import schedule13dg_monitor

        db = _session(tenant_id, user_id)
        # Ver refresh_market_pipeline: la sesion se abre antes del lease para
        # que un ValueError de _session no lo retenga hasta el TTL.
        try:
            lease = acquire_job_lease(
                f"scan_schedule13dg_watchlist:{tenant_id}",
                ttl_seconds=600,
                redis_url=_lease_redis_url(),
            )
        except Exception:
            # Si la adquisicion lanza (Redis caido, red, ...), la sesion abierta
            # justo arriba no puede quedar sin cerrar.
            db.close()
            raise
        if lease is None:
            db.close()
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        try:
            stats = schedule13dg_monitor.scan(
                db,
                tenant_id=tenant_id,
                lookback=lookback,
                max_new_fetches=max_new_fetches,
            )
        finally:
            release_job_lease(f"scan_schedule13dg_watchlist:{tenant_id}", lease, redis_url=_lease_redis_url())
            db.close()
        return {
            "status": stats["status"],
            "actor": actor_name,
            "tickers_scanned": stats["tickers_scanned"],
            "filings_seen": stats["filings_seen"],
            "filings_new": stats["filings_new"],
            "filings_unparsed": stats["filings_unparsed"],
            "filings_rejected": stats.get("filings_rejected", 0),
            "errors": stats["errors"][:20],
        }
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)


@dramatiq.actor(max_retries=2, min_backoff=15_000)
@_coalesce_on_success("scan_form144_watchlist", 50 * 60, ("tenant_id",))
def scan_form144_watchlist(
    tenant_id: int | None = None,
    user_id: str | None = None,
    lookback: int = 40,
    max_new_fetches: int = 10,
) -> dict[str, Any]:
    """Escaneo acotado de Form 144 (aviso de venta PROPUESTA) para watchlist/cartera.

    Solo emisores seguidos; salta accessions ya persistidos y deja
    watermark + metricas en connector_states. Lo no parseable queda N/D
    (status="unparsed"), nunca inventado. Un Form 144 jamas se escribe
    como operacion insider: es un aviso previo, no una venta ejecutada.
    Reintentos Dramatiq solo para fallos transitorios; los permanentes
    devuelven payload estructurado.
    """
    actor_name = "scan_form144_watchlist"
    try:
        from app.services import form144_monitor

        db = _session(tenant_id, user_id)
        # Ver refresh_market_pipeline: la sesion se abre antes del lease para
        # que un ValueError de _session no lo retenga hasta el TTL.
        try:
            lease = acquire_job_lease(
                f"scan_form144_watchlist:{tenant_id}",
                ttl_seconds=600,
                redis_url=_lease_redis_url(),
            )
        except Exception:
            # Si la adquisicion lanza (Redis caido, red, ...), la sesion abierta
            # justo arriba no puede quedar sin cerrar.
            db.close()
            raise
        if lease is None:
            db.close()
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        try:
            stats = form144_monitor.scan(
                db,
                tenant_id=tenant_id,
                lookback=lookback,
                max_new_fetches=max_new_fetches,
            )
        finally:
            release_job_lease(f"scan_form144_watchlist:{tenant_id}", lease, redis_url=_lease_redis_url())
            db.close()
        return {
            "status": stats["status"],
            "actor": actor_name,
            "tickers_scanned": stats["tickers_scanned"],
            "filings_seen": stats["filings_seen"],
            "filings_new": stats["filings_new"],
            "filings_unparsed": stats["filings_unparsed"],
            "filings_rejected": stats.get("filings_rejected", 0),
            "errors": stats["errors"][:20],
        }
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)


@dramatiq.actor(max_retries=2, min_backoff=15_000)
@_coalesce_on_success("sync_investor_holdings", 12 * 60 * 60, ("tenant_id",))
def sync_investor_holdings(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Refresco semanal de las carteras de inversores (13F de los gestores
    revisados y Form 4 de Trump/Bezos). Cada fuente falla por separado."""
    actor_name = "sync_investor_holdings"
    try:
        from app.services.investor_sync import sync_investor_holdings as run_sync

        db = _session(tenant_id, user_id)
        try:
            lease = acquire_job_lease(
                f"sync_investor_holdings:{tenant_id}",
                ttl_seconds=1800,
                redis_url=_lease_redis_url(),
            )
        except Exception:
            db.close()
            raise
        if lease is None:
            db.close()
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        try:
            result = run_sync(db)
        finally:
            release_job_lease(f"sync_investor_holdings:{tenant_id}", lease, redis_url=_lease_redis_url())
            db.close()
        return {"actor": actor_name, **result}
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)


@dramatiq.actor(max_retries=2, min_backoff=30_000)
@_coalesce_on_success("ingest_letters_corpus", 6 * 60 * 60, ("tenant_id",))
def ingest_letters_corpus(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Primera carga del corpus libre de cartas para un tenant.

    Se encola desde la UI (POST /api/knowledge/corpus/ingest-async) cuando la
    biblioteca esta vacia: la cuenta nueva no espera a una corrida manual del
    script CLI. Fuentes publicas declaradas; dedupe SHA-256 en la biblioteca.
    """
    actor_name = "ingest_letters_corpus"
    try:
        from app.services.corpus_ingestion_service import ingest_free_corpus

        db = _session(tenant_id, user_id)
        try:
            lease = acquire_job_lease(
                f"ingest_letters_corpus:{tenant_id}",
                ttl_seconds=3600,
                redis_url=_lease_redis_url(),
            )
        except Exception:
            db.close()
            raise
        if lease is None:
            db.close()
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        try:
            result = ingest_free_corpus(db)
        finally:
            release_job_lease(f"ingest_letters_corpus:{tenant_id}", lease, redis_url=_lease_redis_url())
            db.close()
        return {"actor": actor_name, **result}
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)


@dramatiq.actor(max_retries=2, min_backoff=15_000, queue_name=ALERT_QUEUE_NAME)
@_coalesce_on_success("dispatch_insider_alerts", 16 * 60, ("tenant_id",), ok_statuses=("ok", "skipped"))
def dispatch_insider_alerts(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """PR-4: evalua reglas insider sobre lo persistido y escribe el outbox.

    Alert key = rule_version + fingerprint de transaccion: re-evaluar nunca
    duplica; una enmienda 4/A llega con fingerprints propios y genera sus
    propias alertas. Telegram es opt-in (INSIDER_ALERTS_ENABLED).
    """
    actor_name = "dispatch_insider_alerts"
    try:
        from app.services import insider_alerts

        db = _session(tenant_id, user_id)
        # Ver refresh_market_pipeline: la sesion se abre antes del lease para
        # que un ValueError de _session no lo retenga hasta el TTL.
        try:
            lease = acquire_job_lease(
                f"dispatch_insider_alerts:{tenant_id}",
                ttl_seconds=900,
                redis_url=_lease_redis_url(),
            )
        except Exception:
            # Si la adquisicion lanza (Redis caido, red, ...), la sesion abierta
            # justo arriba no puede quedar sin cerrar.
            db.close()
            raise
        if lease is None:
            db.close()
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        try:
            stats = insider_alerts.evaluate(db, tenant_id=tenant_id)
        finally:
            release_job_lease(f"dispatch_insider_alerts:{tenant_id}", lease, redis_url=_lease_redis_url())
            db.close()
        return {
            "status": stats["status"],
            "actor": actor_name,
            "candidates": stats["candidates"],
            "alerts_created": stats["alerts_created"],
            "alerts_existing": stats["alerts_existing"],
            "telegram_sent": stats["telegram_sent"],
            "errors": stats["errors"][:20],
        }
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)


@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=ALERT_QUEUE_NAME)
@_coalesce_on_success(
    "dispatch_earnings_reminders", 20 * 3600, ("tenant_id",),
    stale_after_seconds=None, ok_statuses=("ok", "skipped"),
)
def dispatch_earnings_reminders(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Avisos de proximos resultados (7 / 1 / 0 dias) de cartera + watchlist.

    Lee las fechas YA refrescadas en earnings_dates (no llama a fuentes): si el
    refresco no corrio, no hay fechas frescas y no sale nada, nunca se inventa.
    Persiste una alerta por ticker/fecha/ventana y la despacha por los canales
    con consentimiento (in_app, correo SMTP, Telegram/push con suscripcion).
    """
    actor_name = "dispatch_earnings_reminders"
    db = None
    lease = None
    try:
        from app.services.earnings_reminders import emit_earnings_reminders
        from app.services.outbound_alerts import dispatch_pending

        db = _session(tenant_id, user_id)
        lease = acquire_job_lease(
            f"{actor_name}:{tenant_id}",
            ttl_seconds=300,
            redis_url=_lease_redis_url(),
        )
        if lease is None:
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        stats = emit_earnings_reminders(db)
        pending = dispatch_pending(db)
        return {
            "status": "ok",
            "actor": actor_name,
            "created": stats["created"],
            "existing": stats["existing"],
            "redispatched": pending["redispatched"],
            "errors": pending["errors"][:20],
        }
    except Exception as exc:
        if db is not None:
            _rollback(db)
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        if lease is not None:
            release_job_lease(f"{actor_name}:{tenant_id}", lease, redis_url=_lease_redis_url())
        if db is not None:
            db.close()


@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=ALERT_QUEUE_NAME)
@_coalesce_on_success(
    "dispatch_session_briefings", 12 * 60, ("tenant_id",),
    stale_after_seconds=None, ok_statuses=("ok", "skipped"),
)
def dispatch_session_briefings(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Briefings de apertura, mediodía y cierre, más el resumen del lunes.

    El scheduler solo encola este actor con SESSION_BRIEFINGS_ENABLED. El
    propio emisor vuelve a exigir el flag y el opt-in del usuario: sin ellos
    no hay alerta ni llamada al modelo.
    """
    actor_name = "dispatch_session_briefings"
    db = None
    lease = None
    try:
        from app.services.session_briefings import emit_session_briefings

        db = _session(tenant_id, user_id)
        lease = acquire_job_lease(
            f"{actor_name}:{tenant_id}",
            ttl_seconds=300,
            redis_url=_lease_redis_url(),
        )
        if lease is None:
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        stats = emit_session_briefings(db)
        return {
            "status": "ok",
            "actor": actor_name,
            "enabled": stats["enabled"],
            "created": stats["created"],
            "existing": stats["existing"],
            "slots": stats["slots"],
            "llm_calls": stats["llm_calls"],
            "errors": stats["errors"][:20],
        }
    except Exception as exc:
        if db is not None:
            _rollback(db)
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        if lease is not None:
            release_job_lease(f"{actor_name}:{tenant_id}", lease, redis_url=_lease_redis_url())
        if db is not None:
            db.close()


@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=ALERT_QUEUE_NAME, time_limit=240_000)
@_coalesce_on_success("dispatch_macro_reminders", 8 * 60, ("tenant_id",), ok_statuses=("ok", "skipped"))
def dispatch_macro_reminders(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Recordatorios T-24 h / T-1 h del calendario macro oficial (FOMC, BLS).

    Persiste la alerta una vez por evento y ventana y la despacha por los
    canales con consentimiento. Fuente caida: no emite nada, nunca inventa.
    """
    actor_name = "dispatch_macro_reminders"
    db = None
    lease = None
    try:
        from datetime import timedelta

        from app.services import macro_calendar_service
        from app.services.macro_reminders import emit_macro_reminders
        from app.services.outbound_alerts import dispatch_pending

        db = _session(tenant_id, user_id)
        lease = acquire_job_lease(
            f"dispatch_macro_reminders:{tenant_id}",
            ttl_seconds=300,
            redis_url=_lease_redis_url(),
        )
        if lease is None:
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        today = datetime.now(UTC).date()
        calendar = _run(
            macro_calendar_service.get_macro_events(today - timedelta(days=1), today + timedelta(days=3))
        )
        if calendar["status"] == "unavailable":
            return {"status": "skipped", "actor": actor_name, "reason": "source_unavailable"}
        stats = emit_macro_reminders(db, calendar["events"])
        pending = dispatch_pending(db)
        return {
            "status": "ok",
            "actor": actor_name,
            "calendar_status": calendar["status"],
            "created": stats["created"],
            "existing": stats["existing"],
            "redispatched": pending["redispatched"],
            "errors": pending["errors"][:20],
        }
    except Exception as exc:
        if db is not None:
            _rollback(db)
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        if lease is not None:
            release_job_lease(f"dispatch_macro_reminders:{tenant_id}", lease, redis_url=_lease_redis_url())
        if db is not None:
            db.close()


@dramatiq.actor(max_retries=2, min_backoff=15_000, queue_name=ALERT_QUEUE_NAME, time_limit=240_000)
@_coalesce_on_success("reconcile_alert_deliveries", 8 * 60, ("tenant_id",), ok_statuses=("ok", "skipped"))
def reconcile_alert_deliveries(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Barrido periodico del outbox de entregas de alertas.

    Re-despacha filas 'sending'/'unknown'/'throttled' cuyo claim ya expiro
    (worker muerto, commit fallido, timeout/5xx, 429). Sin este barrido el
    TTL solo ayuda si el emisor original vuelve a entrar para esa alerta.
    'failed' (rechazo 4xx != 429) es permanente y no se toca.
    """
    actor_name = "reconcile_alert_deliveries"
    db = None
    lease = None
    try:
        from app.services.notification_service import NotificationService

        # Sesion ANTES del lease: si _session lanza (tenant inactivo), no hay
        # lease retenido hasta el TTL. El finally libera en cualquier camino
        # posterior a la adquisicion.
        db = _session(tenant_id, user_id)
        lease = acquire_job_lease(
            f"reconcile_alert_deliveries:{tenant_id}",
            ttl_seconds=600,
            redis_url=_lease_redis_url(),
        )
        if lease is None:
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        from app.services.outbound_alerts import dispatch_pending

        pending = dispatch_pending(db)
        stats = NotificationService().reconcile_stale_deliveries(db, tenant_id=tenant_id)
        for key in ("candidates", "redispatched"):
            stats[key] += pending[key]
        stats["errors"].extend(pending["errors"])
        return {
            "status": "ok",
            "actor": actor_name,
            "candidates": stats["candidates"],
            "redispatched": stats["redispatched"],
            "errors": stats["errors"][:20],
        }
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        if lease is not None:
            release_job_lease(
                f"reconcile_alert_deliveries:{tenant_id}",
                lease,
                redis_url=_lease_redis_url(),
            )
        if db is not None:
            db.close()


# Short aliases keep operational imports stable while actor names remain descriptive.
refresh_sec = refresh_sec_filings
refresh_ir = refresh_ir_pages
refresh_rss = refresh_rss_feeds


if __name__ == "__main__":
    print("Dramatiq actors registered. Run with: dramatiq app.workers.dramatiq_app")


# Cola dedicada (F359): los jobs de tesis los dispara el USUARIO y son
# interactivos; en "default" quedaban hambreados detras de la ingesta por
# lotes (7476 mensajes acumulados, 5276 de ellos veneno SEC imposible desde
# OCI). Los consume worker-thesis (-Q thesis); el mapa cola -> worker
# vive en docs/workers-colas.md.
# Plazo explícito: sin él Dramatiq corta a los 10 min por defecto, y el job encadena la tesis, el desglose
# SOTP, el equipo de expertos (tope 300 s) y la tesis v2 (llamada de hasta 600 s, CALL_TIMEOUT_SECONDS).
GENERATE_THESIS_JOB_TIME_LIMIT_MS = 40 * 60 * 1000


@dramatiq.actor(max_retries=2, min_backoff=15_000, queue_name="thesis", time_limit=GENERATE_THESIS_JOB_TIME_LIMIT_MS)
def generate_thesis_job(run_id: int) -> None:
    """Execute one queued async thesis generation job (durable envelope)."""
    from app.services.thesis_job_service import run_thesis_job

    run_thesis_job(run_id)


@dramatiq.actor(max_retries=0, queue_name="thesis", time_limit=300_000)
def generate_sotp_agents_job(run_id: int) -> None:
    """«Generar con expertos» del desglose por partes (valorador SOTP del equipo)."""
    from app.services.sotp_agents_job import run_job

    run_job(run_id)


@dramatiq.actor(max_retries=0, queue_name="thesis", time_limit=300_000)
def generate_expert_team_job(run_id: int) -> None:
    """Panel de expertos de la tesis (fundamental/valoración/riesgo/noticias/fiscal + juez)."""
    from app.services.expert_team.job import run_job

    run_job(run_id)


# Se queda en default (29-oct, revision del piloto): no esta acreditado que
# sea un job corto (hasta 50 quotes de proveedor + sync de acciones
# corporativas por fila; time_limit 900 s) y en el worker-alerts de 2 hilos
# dos refrescos simultaneos podian ocupar ambos hilos y retrasar las alertas.
# La coalescencia hace que las copias encoladas bajo starvation se salten
# casi gratis (patron rss/insider; la ventana 25 min < cadencia de 30 min,
# como en refresh_news tracked).
@dramatiq.actor(max_retries=1, min_backoff=30_000, time_limit=900_000)
@_coalesce_on_success("refresh_paper_trades", 25 * 60, ("tenant_id",))
def refresh_paper_trades(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    from app.services.paper_trading_service import refresh_trades

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("refresh_paper_trades", exc, tenant_id=tenant_id)
    try:
        # status ok explicito: sin el la marca de coalescencia nunca quedaba
        # fresca (el decorador solo conserva el claim con status "ok").
        return {"status": "ok", "actor": "refresh_paper_trades", **refresh_trades(db)}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("refresh_paper_trades", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=0, time_limit=900_000)
@_coalesce_on_success("propose_paper_trades", 20 * 3600, ("tenant_id",), stale_after_seconds=None)
def propose_paper_trades(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Lote de propuestas LLM para el paper book (INFERIDO, solo proveedor gratuito).

    Manual (POST /paper-trading/feed) y programado (cron diario
    paper_proposals_daily): ambos comparten la cuota diaria con el endpoint de
    propuestas; este actor no define tope propio.
    """
    from app.services.paper_feed_service import run_feed

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("propose_paper_trades", exc, tenant_id=tenant_id)
    try:
        return {"actor": "propose_paper_trades", **_run(run_feed(db))}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("propose_paper_trades", exc, tenant_id=tenant_id)
    finally:
        db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000, queue_name=YAHOO_QUEUE_NAME)
@_coalesce_on_success("sync_paper_dividends", 20 * 3600, ("tenant_id",))
def sync_paper_dividends(tenant_id: int | None = None, user_id: str | None = None) -> dict[str, Any]:
    """Ingesta diaria de dividendos declarados de los tickers con paper trades vivos.

    Misma fuente gratuita y servicio que la cartera real (Yahoo, FMP de
    respaldo): sin ellos el devengo del paper book no tiene con que computar.
    """
    from sqlalchemy import select

    from app.models.paper_trading import PaperTrade as _PT
    from app.services.async_bridge import run_from_any_context
    from app.services.dividend_ingestion_service import DividendIngestionService

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("sync_paper_dividends", exc, tenant_id=tenant_id)
    try:
        tickers = [
            t
            for (t,) in db.execute(
                select(_PT.ticker).where(_PT.status.in_(("pending", "open"))).distinct()
            ).all()
        ]
        service = DividendIngestionService()
        synced, unavailable, failed = [], [], []
        for ticker in tickers:
            db.commit()  # sesion libre antes de la red
            try:
                result = run_from_any_context(service.sync_company(db, ticker=ticker))
            except Exception as exc:
                # Un ticker con un dato que no se puede guardar no deja sin
                # dividendos al resto del paper book; lo transitorio (BD o red
                # caidas) si relanza para que Dramatiq reintente todo.
                if _is_transient(exc):
                    raise
                _rollback(db)
                failed.append(ticker)
                logger.warning("sync_paper_dividends: %s fallo: %s", ticker, type(exc).__name__)
                continue
            (synced if result.get("status") == "ok" else unavailable).append(ticker)
        return {
            "actor": "sync_paper_dividends",
            "status": "ok",
            "tickers": len(tickers),
            "synced": synced,
            "unavailable": unavailable,
            "failed": failed,
        }
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("sync_paper_dividends", exc, tenant_id=tenant_id)
    finally:
        db.close()


# Actores en módulos propios (cola «knowledge», foto diaria de la señal y
# «Nuestro acierto»): se registran al importarlos aquí.
import app.workers.decision_ledger_actors  # noqa: E402,F401
import app.workers.knowledge_rag_actors  # noqa: E402,F401
import app.workers.recommendation_history_actors  # noqa: E402,F401
import app.workers.strategy_lab_actors  # noqa: E402,F401
import app.workers.thesis_track_record_actors  # noqa: E402,F401


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=600_000)
@_coalesce_on_success("sync_tenant_ibkr_connections", 20 * 3600, stale_after_seconds=None)
def sync_tenant_ibkr_connections() -> dict[str, Any]:
    """Bounded daily reporting sync, one independently scoped account per tenant."""
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models import IBKRConnection

    try:
        with SessionLocal() as admin:
            ids = set(
                admin.scalars(
                    select(IBKRConnection.tenant_id)
                    .where(
                        IBKRConnection.enabled.is_(True),
                    )
                    .execution_options(include_all_tenants=True)
                ).all()
            )
        scheduled = 0
        for tenant_id, user_id in tenant_contexts():
            if tenant_id in ids:
                actor = (
                    sync_one_tenant_ibkr_dedicated
                    if get_settings().ibkr_dedicated_sync_enabled
                    else sync_one_tenant_ibkr
                )
                actor.send(tenant_id, user_id)
                scheduled += 1
        return {"scheduled": scheduled}
    except Exception as exc:
        # max_retries=2 con backoff solo es real si el transitorio RELANZA:
        # un PG/Redis caido reintenta; el error permanente queda registrado
        # como fallo estructurado sin quemar los reintentos.
        return _handle_actor_error("sync_tenant_ibkr_connections", exc)


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=600_000)
@_coalesce_on_success("retry_deferred_tenant_ibkr_connections", 20 * 3600, stale_after_seconds=None)
def retry_deferred_tenant_ibkr_connections() -> dict[str, Any]:
    """One later daily chance for recent deferred P/L, never failed credentials."""
    from datetime import timedelta

    from sqlalchemy import func, select

    from app.core.database import SessionLocal
    from app.models import IBKRConnection, IBKRSyncReceipt

    try:
        with SessionLocal() as admin:
            latest = (
                select(IBKRSyncReceipt.tenant_id,
                       func.max(IBKRSyncReceipt.id).label("receipt_id"))
                .group_by(IBKRSyncReceipt.tenant_id)
                .subquery()
            )
            from app.services import ibkr_connection_service as ibkr_conn

            candidates = (admin.execute(
                select(IBKRConnection.tenant_id, IBKRConnection.revision)
                .join(latest, latest.c.tenant_id == IBKRConnection.tenant_id)
                .join(IBKRSyncReceipt, IBKRSyncReceipt.id == latest.c.receipt_id)
                .where(
                    IBKRConnection.enabled.is_(True),
                    IBKRConnection.token_ciphertext.is_not(None),
                    IBKRConnection.status == "error",
                    IBKRSyncReceipt.revision == IBKRConnection.revision,
                    IBKRSyncReceipt.result == "error",
                    IBKRSyncReceipt.error_code == "not_ready",
                    IBKRSyncReceipt.started_at >= datetime.now(UTC) - timedelta(hours=24),
                ).execution_options(include_all_tenants=True)
            ).all())
            # Atascados >24 h en not_ready: solo el sync programado diario,
            # sin esta segunda oportunidad (1 intento/dia, no 2).
            ids = {tid for tid, rev in candidates if not ibkr_conn.not_ready_stalled(admin, tid, rev)}
        actor = (sync_one_tenant_ibkr_dedicated
                 if get_settings().ibkr_dedicated_sync_enabled else sync_one_tenant_ibkr)
        scheduled = 0
        for tenant_id, user_id in tenant_contexts():
            if tenant_id in ids:
                actor.send(tenant_id, user_id)
                scheduled += 1
        return {"scheduled": scheduled}
    except Exception as exc:
        return _handle_actor_error("retry_deferred_tenant_ibkr_connections", exc)


@dramatiq.actor(max_retries=2, min_backoff=3_600_000, time_limit=1_800_000)
def sync_one_tenant_ibkr(tenant_id: int, user_id: str) -> dict[str, Any]:
    from app.services import ibkr_connection_service as ibkr

    with _session(tenant_id, user_id) as db:
        revision: int | None = None
        receipt_id: int | None = None
        try:
            with ibkr.sync_lease(db):
                try:
                    token, query_id, account_id, revision = ibkr.credentials(db, get_settings())
                    receipt_id = ibkr.start_receipt(db, revision=revision, origin="scheduled")
                    row = ibkr.connection(db)
                    plan = ibkr.gap_request_plan(row.statement_date if row else None)
                    if plan.capped:
                        ibkr.note_receipt(db, receipt_id, "gap_request_capped", True)
                    xml = _run(ibkr.download(token, query_id, from_date=plan.from_date, to_date=plan.to_date))
                    return ibkr.import_report(db, xml, account_id, revision, receipt_id=receipt_id)
                except Exception as exc:
                    kind = ibkr.error_kind(exc)
                    ibkr.record_failure(db, revision=revision, receipt_id=receipt_id,
                                        error_code=kind, error_reason=ibkr.error_reason(exc))
                    if kind == "not_ready":
                        # IBKR entrego el extracto antes de calcular su PyG:
                        # transitorio por definicion. Mismo trato que el flujo
                        # global sync_ibkr_flex: como mucho max_retries (2)
                        # reintentos, una hora entre intentos, y cada uno pide
                        # un extracto NUEVO (el diferido queda sellado en IBKR).
                        # Solo not_ready reintenta: credentials/report/import no
                        # las arregla la espera y reintentar un timeout en
                        # caliente martillea la Flex Web API.
                        from app.workers.rate_limit_retry import retries_exhausted

                        # Atascado >24 h: ya no es espera, es un atasco. Sin
                        # reintento horario; queda el sync programado diario.
                        stalled = revision is not None and ibkr.not_ready_stalled(
                            db, tenant_id, revision
                        )
                        if not retries_exhausted() and not stalled:
                            raise dramatiq.Retry(
                                "IBKR PyG aun no disponible; reintento en una hora",
                                delay=3_600_000,
                            ) from exc
                        # Ultimo intento: sin otro Retry (iria a dead-letter);
                        # el recibo ya registra not_ready y el siguiente sync
                        # programado lo cubre.
                        return {
                            "status": "error",
                            "reason": "pnl_not_ready",
                            "message": "IBKR aún no tiene la PyG; se reintentará en el próximo sync.",
                        }
                    return {
                        "status": "error",
                        "message": "IBKR no disponible; se conservan los datos anteriores.",
                    }
        except ibkr.SyncBusy:
            return {"status": "busy", "message": "Ya hay una sincronización IBKR en curso."}


@dramatiq.actor(queue_name="dca-manual", max_retries=0, time_limit=1_800_000)
def evaluate_manual_dca(run_id: int, token: str, tenant_id: int, user_id: str) -> dict:
    """Execute an accepted, bounded manual batch outside the HTTP request."""
    from app.services.dca_manual_job import run_manual_job

    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("evaluate_manual_dca", exc, tenant_id=tenant_id)
    try:
        return run_manual_job(db, run_id, token)
    finally:
        db.close()


class DcaOnAddLeaseHeld(RuntimeError):
    """El barrido diario o el manual del tenant está corriendo: reintentar luego."""


@dramatiq.actor(queue_name="dca-manual", max_retries=3, min_backoff=60_000, time_limit=600_000)
def evaluate_dca_on_add(tenant_id: int, user_id: str, symbols: list[str]) -> dict[str, Any]:
    """Señal DCA de los símbolos recién añadidos a watchlist/cartera (sin esperar
    al barrido diario). Misma cola y worker que el manual (una descarga a la
    vez) y mismo lease por tenant que el diario y el manual: si está ocupado,
    reintenta más tarde con backoff (la marca de «preparando» sigue viva
    hasta el último intento)."""
    from app.core.config import get_settings
    from app.services.dca_on_add import run_on_add

    if not get_settings().dca_evaluation_enabled:
        return {"status": "skipped", "actor": "evaluate_dca_on_add", "reason": "disabled"}
    lease_name = f"evaluate_dca_signals:{tenant_id}"
    lease = acquire_job_lease(lease_name, ttl_seconds=600, redis_url=_lease_redis_url())
    if lease is None:
        if _current_message_retries() >= int(evaluate_dca_on_add.options.get("max_retries", 3)):
            # Último intento y el lease sigue ocupado: no habrá más intentos, así
            # que la ficha deja de decir «preparando» (el diario lo cubrirá).
            from app.services.dca_on_add import clear_marks

            clear_marks(tenant_id, symbols)
        raise DcaOnAddLeaseHeld(lease_name)
    db = None
    try:
        db = _session(tenant_id, user_id)
        return {"actor": "evaluate_dca_on_add", **run_on_add(db, list(symbols))}
    except Exception:
        if db is not None:
            _rollback(db)
        raise
    finally:
        release_job_lease(lease_name, lease, redis_url=_lease_redis_url())
        if db is not None:
            db.close()


@dramatiq.actor(queue_name="ibkr-sync", max_retries=2, min_backoff=30_000, time_limit=600_000)
def sync_tenant_ibkr_connections_dedicated() -> dict[str, Any]:
    """Dedicated dispatcher so default backlog cannot delay tenant Flex imports."""
    return sync_tenant_ibkr_connections.fn()


@dramatiq.actor(queue_name="ibkr-sync", max_retries=2, min_backoff=3_600_000, time_limit=1_800_000)
def sync_one_tenant_ibkr_dedicated(tenant_id: int, user_id: str) -> dict[str, Any]:
    """Same revision/date validation, separate bounded read-only consumer."""
    return sync_one_tenant_ibkr.fn(tenant_id, user_id)

@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=ALERT_QUEUE_NAME, time_limit=180_000)
@_coalesce_on_success("dispatch_queue_watchdog", 4 * 60, ("tenant_id",), ok_statuses=("ok", "skipped"))
def dispatch_queue_watchdog(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Alerta in-app al operador cuando una cola se atasca (no drena).

    Mide profundidad y edad del mensaje listo mas antiguo por cola en Redis y
    persiste una ResearchAlert por cola atascada y dia. Coste ~0 (HLEN +
    lectura de la cabeza). Preparacion para la carga del lunes (Nico 1-nov).
    """
    actor_name = "dispatch_queue_watchdog"
    db = None
    lease = None
    try:
        from app.services.queue_watchdog import emit_queue_stuck_alerts

        db = _session(tenant_id, user_id)
        lease = acquire_job_lease(
            f"dispatch_queue_watchdog:{tenant_id}",
            ttl_seconds=120,
            redis_url=_lease_redis_url(),
        )
        if lease is None:
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        stats = emit_queue_stuck_alerts(db)
        return {"status": "ok", "actor": actor_name, **stats}
    except Exception as exc:
        if db is not None:
            _rollback(db)
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        if lease is not None:
            release_job_lease(
                f"dispatch_queue_watchdog:{tenant_id}", lease, redis_url=_lease_redis_url()
            )
        if db is not None:
            db.close()

@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=ALERT_QUEUE_NAME, time_limit=180_000)
@_coalesce_on_success("dispatch_source_health_watchdog", 4 * 60, ("tenant_id",), ok_statuses=("ok", "skipped"))
def dispatch_source_health_watchdog(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Alerta in-app al operador cuando una fuente de datos pasa a degradada/caída.

    Lee el circuit breaker de fuentes del PROCESO del worker (el registry es
    por proceso: ve las transiciones registradas por actores de este worker) y
    persiste una ResearchAlert in-app por fuente, estado y día. Coste 0.
    """
    actor_name = "dispatch_source_health_watchdog"
    db = None
    lease = None
    try:
        from app.services.source_health_watchdog import emit_source_health_alerts

        db = _session(tenant_id, user_id)
        lease = acquire_job_lease(
            f"dispatch_source_health_watchdog:{tenant_id}",
            ttl_seconds=120,
            redis_url=_lease_redis_url(),
        )
        if lease is None:
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        stats = emit_source_health_alerts(db)
        return {"status": "ok", "actor": actor_name, **stats}
    except Exception as exc:
        if db is not None:
            _rollback(db)
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        if lease is not None:
            release_job_lease(
                f"dispatch_source_health_watchdog:{tenant_id}", lease, redis_url=_lease_redis_url()
            )
        if db is not None:
            db.close()


@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=ALERT_QUEUE_NAME, time_limit=180_000)
@_coalesce_on_success("dispatch_source_freshness_watchdog", 50 * 60, ("tenant_id",), ok_statuses=("ok", "skipped"))
def dispatch_source_freshness_watchdog(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Alerta in-app al operador cuando una fuente de datos envejece (stale).

    Reusa el inventario del panel de salud de datos (misma politica de edad
    por capa) y persiste una ResearchAlert por fuente y dia. Nace del
    incidente del 1-nov-2026: dos fuentes llevaban paradas desde el
    2/7-oct-2026 sin que nadie lo viera (detalle y nombres en
    tests/test_source_freshness_watchdog.py). No llama a ningun proveedor:
    solo lee el inventario en base de datos.
    """
    actor_name = "dispatch_source_freshness_watchdog"
    db = None
    lease = None
    try:
        from app.services.source_freshness_watchdog import emit_source_freshness_alerts

        db = _session(tenant_id, user_id)
        lease = acquire_job_lease(
            f"dispatch_source_freshness_watchdog:{tenant_id}",
            ttl_seconds=120,
            redis_url=_lease_redis_url(),
        )
        if lease is None:
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        stats = emit_source_freshness_alerts(db)
        return {"status": "ok", "actor": actor_name, **stats}
    except Exception as exc:
        if db is not None:
            _rollback(db)
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        if lease is not None:
            release_job_lease(
                f"dispatch_source_freshness_watchdog:{tenant_id}", lease, redis_url=_lease_redis_url()
            )
        if db is not None:
            db.close()


@dramatiq.actor(max_retries=1, min_backoff=30_000, queue_name=ALERT_QUEUE_NAME, time_limit=180_000)
@_coalesce_on_success("dispatch_db_connection_watchdog", 4 * 60, ("tenant_id",), ok_statuses=("ok", "skipped"))
def dispatch_db_connection_watchdog(
    tenant_id: int | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Alerta in-app al operador cuando Postgres se degrada (lado servidor).

    Mide pg_stat_activity (sesiones 'idle in transaction' viejas, consultas
    activas viejas, saturacion de max_connections) y persiste una
    ResearchAlert por condicion y dia. Nace del 503 del 15-nov-2026 (pool
    20+10 agotado sin que nadie lo viera). Coste ~0: una consulta agregada.
    """
    actor_name = "dispatch_db_connection_watchdog"
    db = None
    lease = None
    try:
        from app.services.db_connection_watchdog import emit_db_connection_alerts

        db = _session(tenant_id, user_id)
        lease = acquire_job_lease(
            f"dispatch_db_connection_watchdog:{tenant_id}",
            ttl_seconds=120,
            redis_url=_lease_redis_url(),
        )
        if lease is None:
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        stats = emit_db_connection_alerts(db)
        return {"status": "ok", "actor": actor_name, **stats}
    except Exception as exc:
        if db is not None:
            _rollback(db)
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        if lease is not None:
            release_job_lease(
                f"dispatch_db_connection_watchdog:{tenant_id}", lease, redis_url=_lease_redis_url()
            )
        if db is not None:
            db.close()


@dramatiq.actor(max_retries=2, min_backoff=30_000)
# Ventana 5,5 h < cadencia 6 h: con la ventana igual a la cadencia, el tick
# siguiente podia consumirse con el claim anterior aun fresco (jitter y
# arranques adelantados) y skippearse: cadencia efectiva de 12 h intermitente.
# Mismo valor que el resto de ingests de 6 h (sec_bottleneck, ca_insider, pdmr).
@_coalesce_on_success("ingest_house_ptr", 19800, ("tenant_id",))
def ingest_house_ptr(
    tenant_id: int | None = None,
    user_id: str | None = None,
    max_new: int = 120,
) -> dict[str, Any]:
    """Operaciones de politicos: PTR de la Camara (indice XML + PDF), gratis.

    Ano en curso y anterior; como mucho ``max_new`` PDF nuevos por corrida
    (peticiones espaciadas, User-Agent de contacto). Sin modelo.
    """
    actor_name = "ingest_house_ptr"
    db = None
    lease = None
    try:
        from app.services import politician_trades

        db = _session(tenant_id, user_id)
        lease = acquire_job_lease(f"ingest_house_ptr:{tenant_id}", ttl_seconds=1800, redis_url=_lease_redis_url())
        if lease is None:
            return {"status": "skipped", "actor": actor_name, "reason": "lease_held"}
        year = datetime.now(UTC).year
        stats = []
        budget = max_new
        for target in (year, year - 1):
            result = politician_trades.ingest_year(db, target, tenant_id=tenant_id, max_new=budget)
            # ingest_year gasta un PDF de presupuesto por cada PTR electronico
            # intentado, tambien si falla (stats["errors"], no suma a "new"):
            # sin contarlos el tope max_new se superaba entre los dos años.
            budget -= (result["new"] - result["scanned"]) + len(result.get("errors") or [])
            stats.append(result)
            if budget <= 0:
                break
        return {"status": "ok", "actor": actor_name, "years": stats}
    except Exception as exc:
        if db is not None:
            _rollback(db)
        return _handle_actor_error(actor_name, exc, tenant_id=tenant_id)
    finally:
        if lease is not None:
            release_job_lease(f"ingest_house_ptr:{tenant_id}", lease, redis_url=_lease_redis_url())
        if db is not None:
            db.close()


@dramatiq.actor(max_retries=2, min_backoff=60_000, time_limit=30 * 60 * 1000, queue_name=DOCUMENTS_QUEUE_NAME)
def extract_scanned_accounts(
    company_number: str,
    made_up_to: str | None,
    document_url: str,
    company_name: str | None = None,
    ticker: str | None = None,
) -> dict[str, Any]:
    """Lee por OCR (pagina a pagina, un tesseract) los estados primarios de unas cuentas
    escaneadas de Companies House y guarda las cifras validadas con su pagina (cache Redis)."""
    actor_name = "extract_scanned_accounts"
    try:
        from app.services import scanned_accounts
        from app.workers.ingest_slot import document_ingest_slot

        # Mismo cupo que la ingesta pesada: un OCR largo no se solapa con Docling.
        with document_ingest_slot().hold():
            result = scanned_accounts.read_and_cache(company_number, made_up_to, document_url,
                                                     ticker=ticker, company_name=company_name)
        return {"status": result.get("status"), "actor": actor_name, "figures": len(result.get("figures") or []),
                "reason": result.get("reason")}
    except Exception as exc:
        return _handle_actor_error(actor_name, exc, ticker=ticker, url=document_url)


@dramatiq.actor(max_retries=2, min_backoff=30_000, time_limit=600_000, queue_name=COMPUTED_QUEUE_NAME)
@_coalesce_on_success("recompute_management_alignment", 5 * 60, ("tenant_id", "company_id"), stale_after_seconds=None)
def recompute_management_alignment(tenant_id: int | None = None, user_id: str | None = None, company_id: int | None = None) -> dict[str, Any]:
    """Six-hour Research-only aggregation. Reads persisted data, no downloads/LLM."""
    from sqlalchemy import select

    from app.core.tenancy import tenant_filters
    from app.models.entities import Company, ManagementAlignmentSnapshot
    from app.services.earnings_dates_service import followed_companies
    from app.services.management_alignment import recompute_alignment
    try:
        db = _session(tenant_id, user_id)
    except Exception as exc:  # noqa: BLE001
        return _handle_actor_error("recompute_management_alignment", exc, tenant_id=tenant_id)
    try:
        if company_id is not None:
            companies = list(db.scalars(select(Company).where(Company.id == company_id)))
        else:
            ids = {v["company"].id for v in followed_companies(db).values()}
            ids.update(db.scalars(select(ManagementAlignmentSnapshot.company_id).where(*tenant_filters(db, ManagementAlignmentSnapshot))))
            companies = list(db.scalars(select(Company).where(Company.id.in_(ids))))
        for company in companies:
            recompute_alignment(db, company)
        db.commit()
        return {"actor": "recompute_management_alignment", "status": "ok", "companies": len(companies)}
    except Exception as exc:
        _rollback(db)
        return _handle_actor_error("recompute_management_alignment", exc, tenant_id=tenant_id)
    finally:
        db.close()
