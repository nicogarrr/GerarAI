"""Helper compartido de cliente Redis perezoso con backoff.

core/cache.py y services/movers_cache.py llevaban la misma conexion copiada:
estado por modulo ``{"client": None, "down_until": 0.0}``, backoff de 30 s
tras un fallo, timeouts cortos y ``retry=no_retry()`` (ver redis_retry.py).
Aqui vive una sola copia; cada modulo conserva SU estado (sus circuitos son
independientes a proposito) y sus parametros (timeouts, ping inicial, log).

``short_async_redis`` es la variante async para las guardas (rate-limit,
nonce anti-replay): timeouts de 1.0/1.5 s (la contencion de CPU del arranque
en frio puede superar los 250/500 ms) y ``retry=no_retry_async()`` (no
reintentar una escritura ambiguamente confirmada); el fallo lo gestiona el
caller (fail closed o degradado local).

El cliente es COMPARTIDO y con pool, no uno por comprobacion: cada peticion
privada pasa dos guardas (nonce + rate-limit) antes del endpoint, y crear
cliente+pool+conexion TCP y cerrarlos en cada una convertia el preflight en
churn de conexiones sobre el unico proceso uvicorn y el Redis de 0,5 CPU;
bajo fan-out SSR eso se pagaba en cola antes de tocar la BD y los timeouts
del cliente web (8/15 s) llegaban con el backend aun en las guardas. El pool
acota las conexiones vivas, ``health_check_interval`` evita reusar una
conexion muerta tras un reinicio de Redis y un fallo de una comprobacion no
cierra el pool que comparten las demas (redis-py descarta la conexion rota).
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from contextlib import asynccontextmanager
from typing import Any

logger = logging.getLogger(__name__)

REDIS_BACKOFF_S = 30.0

# Techo de conexiones vivas del pool de guardas. Cada peticion usa una cada
# vez (nonce y rate-limit van en serie), asi que 64 concurrentes ya es un
# fan-out muy por encima del threadpool de endpoints; mas alla, la guarda
# falla rapido (fail closed / degradado segun caller) en vez de abrir
# conexiones sin limite contra Redis.
GUARD_POOL_MAX_CONNECTIONS = 64

# Un cliente por (URL, event loop): el pool async queda ligado al loop que lo
# creo. En produccion hay un solo loop; en tests cada asyncio.run/TestClient
# estrena loop y el cliente anterior se sustituye en vez de reusarse roto.
_GUARD_CLIENTS: dict[str, tuple[asyncio.AbstractEventLoop, Any]] = {}
_GUARD_LOCK = threading.Lock()


def _guard_client(redis_url: str):
    loop = asyncio.get_running_loop()
    with _GUARD_LOCK:
        cached = _GUARD_CLIENTS.get(redis_url)
        if cached is not None and cached[0] is loop and not loop.is_closed():
            return cached[1]
        import redis.asyncio as redis

        from app.core.redis_retry import no_retry_async

        client = redis.from_url(
            redis_url,
            socket_connect_timeout=1.0,
            socket_timeout=1.5,
            retry=no_retry_async(),
            max_connections=GUARD_POOL_MAX_CONNECTIONS,
            health_check_interval=30,
            socket_keepalive=True,
        )
        _GUARD_CLIENTS[redis_url] = (loop, client)
        return client


def reset_short_async_redis_cache() -> None:
    """Test helper: olvida los clientes de guarda cacheados sin cerrarlos."""
    with _GUARD_LOCK:
        _GUARD_CLIENTS.clear()


def redis_down(state: dict[str, Any]) -> None:
    """Marca Redis como caido y activa el backoff del modulo."""
    state["client"] = None
    state["down_until"] = time.monotonic() + REDIS_BACKOFF_S


def redis_client_with_backoff(
    state: dict[str, Any],
    *,
    connect_timeout: float,
    socket_timeout: float,
    verify_ping: bool = False,
    unavailable_log: str | None = None,
    log_logger: logging.Logger | None = None,
):
    """Cliente Redis con timeouts cortos; None sin URL o en backoff tras un fallo."""
    if time.monotonic() < state["down_until"]:
        return None
    if state["client"] is not None:
        return state["client"]
    try:
        import redis as _redis_lib

        from app.core.config import get_settings
        from app.core.redis_retry import no_retry

        url = get_settings().redis_url
        if not url:
            return None
        client = _redis_lib.from_url(
            url, socket_connect_timeout=connect_timeout, socket_timeout=socket_timeout, retry=no_retry()
        )
        if verify_ping:
            client.ping()  # Verificar conectividad
    except Exception as exc:
        if unavailable_log:
            (log_logger or logger).warning(f"{unavailable_log}: {exc}")
        redis_down(state)
        return None
    state["client"] = client
    return client


@asynccontextmanager
async def short_async_redis(redis_url: str):
    """Cliente Redis async compartido (pool) para guardas; no se cierra al salir.

    La conexion vuelve al pool al terminar la operacion. Cerrar el cliente
    aqui era el churn por peticion y, con pool compartido, tumbaria las
    comprobaciones concurrentes de otras peticiones.
    """
    yield _guard_client(redis_url)
