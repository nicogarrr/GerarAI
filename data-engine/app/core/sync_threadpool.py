"""Acota el threadpool síncrono de AnyIO a la capacidad real del pool de BD.

Los endpoints ``def`` de FastAPI (cartera incluida: summary, positions,
history, intelligence, wealth...) y las dependencias síncronas como
``get_db`` corren en el threadpool por defecto de AnyIO, cuyo límite es
40 hilos por proceso. El pool de BD del backend HTTP es 10+5 por proceso
uvicorn (docker-compose.prod.yml, 2 procesos) y las lecturas NO pasan
por la cola de admisión (``db_admission``: solo mutaciones, para que
una navegación normal no reciba 429). Resultado: hasta 40 peticiones
síncronas por proceso compiten por 15 conexiones; las que sobran
esperan dentro del pool hasta ``db_pool_timeout`` (5 s) y salen 503
``Database busy`` ocupando hilo y CPU, y el trabajo CPU de 40 hilos
sobre ~1 núcleo por proceso (GIL, límite cpus 2.00 entre 2 procesos)
retrasa también los hilos de las sondas de salud, que tienen deadline
de 1 s: readiness declara ``database`` caído y /api/backend-status
publica ``down`` con Postgres sano.

La cola correcta es la de AnyIO, antes de sacar conexión: con tantos
tokens como conexiones base del pool, una petición síncrona espera su
turno sin retener conexión ni quemar el ``pool_timeout``, y el
overflow del pool queda reservado para el trabajo de fondo del
proceso (prewarm, warmups) que usa ``SessionLocal`` fuera del
threadpool. Las sondas de salud no se ven afectadas: corren en sus
executors dedicados (main.py), no en este threadpool.

``SYNC_THREADPOOL_TOKENS`` es la vía de escape del operador (entero
>= 1): un valor explícito manda sobre el cálculo, igual que el resto
de techos HTTP de ``app/core/config.py`` respetan el 0 explícito.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping

logger = logging.getLogger(__name__)

# Techo: el defecto histórico de AnyIO. Un pool enorme no debe crear
# más hilos síncronos que antes de este límite.
_MAX_TOKENS = 40
# Suelo: con pools diminutos (tests/dev) el proceso sigue pudiendo
# atender unas pocas peticiones síncronas sin DB a la vez; el
# pool_timeout sigue siendo el límite duro de conexiones.
_MIN_TOKENS = 4


def sync_threadpool_tokens(
    pool_size: int, environ: Mapping[str, str] | None = None
) -> int:
    """Tokens del threadpool síncrono para un pool de ``pool_size``.

    Sin override: ``pool_size`` acotado a [_MIN_TOKENS, _MAX_TOKENS].
    Con ``SYNC_THREADPOOL_TOKENS`` válido (>= 1) manda el operador;
    un valor ilegible o < 1 se ignora (fail-safe al cálculo, nunca a
    un threadpool de 0 que colgaría toda petición síncrona).
    """
    env = os.environ if environ is None else environ
    raw = (env.get("SYNC_THREADPOOL_TOKENS") or "").strip()
    if raw:
        try:
            override = int(raw)
        except ValueError:
            override = 0
        if override >= 1:
            return override
        logger.warning(
            "SYNC_THREADPOOL_TOKENS=%r no es un entero >= 1; se usa el "
            "cálculo desde el pool de BD",
            raw,
        )
    return max(_MIN_TOKENS, min(_MAX_TOKENS, int(pool_size)))


def apply_sync_threadpool_limit(settings) -> int:
    """Fija el límite del threadpool por defecto de AnyIO; devuelve tokens.

    Debe llamarse dentro del event loop que sirve peticiones (lifespan):
    es el limitador que Starlette/FastAPI usan para endpoints ``def`` y
    ``run_in_threadpool``. Fail-open: si AnyIO no estuviera disponible
    se registra y se sigue con su defecto, nunca se tumba el arranque
    por un límite de concurrencia.
    """
    tokens = sync_threadpool_tokens(getattr(settings, "db_pool_size", _MIN_TOKENS))
    try:
        from anyio import to_thread

        to_thread.current_default_thread_limiter().total_tokens = tokens
    except Exception:  # noqa: BLE001 — un límite no debe tumbar el arranque
        logger.warning(
            "no se pudo acotar el threadpool síncrono a %d tokens; "
            "se conserva el defecto de AnyIO",
            tokens,
            exc_info=True,
        )
        return tokens
    logger.info(
        "threadpool síncrono acotado a %d tokens (pool BD base=%s, "
        "overflow reservado a fondo del proceso)",
        tokens,
        getattr(settings, "db_pool_size", "?"),
    )
    return tokens
