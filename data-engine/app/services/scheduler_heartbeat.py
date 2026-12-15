"""Latido del planificador: quien vigila al vigilante.

Motivo (medido 18-nov-2026): todos los watchdogs in-app (colas, salud de
fuentes, conexiones PG, frescura) los dispara el planificador
(cavaai-scheduler). Si ese proceso muere, se cuelga o un job deja de
registrarse, TODO queda en silencio y el panel parece sano: ningun
watchdog puede alertar de su propia muerte.

Contrato: el planificador registra un listener sobre EVENT_JOB_EXECUTED;
cada job que TERMINA BIEN escribe su latido en Redis (clave
``scheduler:heartbeat:<job_id>``, valor ISO UTC). Un job que falla no
escribe latido. La escritura es fail-open: un Redis caido nunca rompe un
job, se loguea y se devuelve False. El chequeo lo hace
scripts/ops/check-scheduler-heartbeat.sh desde el host por cron: sin
latido, latido ilegible o latido viejo = alerta (exit 1).
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger(__name__)

KEY_PREFIX = "scheduler:heartbeat:"
# Shared by interval scheduling and /health/ready; not a cadence or stale-age limit.
HEARTBEAT_FUTURE_TOLERANCE = timedelta(minutes=5)

_clients: dict[str, Any] = {}
_clients_lock = threading.Lock()
# Enfriamiento de lectura: si Redis no responde, no se paga el timeout por
# cada job al registrar el scheduler, pero tampoco se desactiva la lectura
# para toda la vida del proceso. El latch permanente anterior dejaba sin
# anclaje ni catch-up a todos los jobs si Redis tardaba en estar listo al
# arrancar (deploy): un job largo (news_refresh, 2 h) reiniciaba su contador
# en cada reinicio y podia no disparar nunca con deploys frecuentes,
# degradando readiness por heartbeat_stale_news_refresh (2026-12-15).
READ_FAILURE_COOLDOWN_SECONDS = 60.0
_read_failed_until = 0.0


def heartbeat_key(job_id: str) -> str:
    return f"{KEY_PREFIX}{job_id}"


def record(client: Any, job_id: str, *, now: datetime | None = None) -> None:
    """Escribe el latido con un cliente dado (pura, testeable)."""
    ts = (now or datetime.now(UTC)).isoformat()
    client.set(heartbeat_key(job_id), ts)


def _client_for(redis_url: str) -> Any:
    """Cliente redis por URL, cacheado (los latidos son a escala de minutos).

    El parametro se llama ``redis_url`` a proposito: el guard AST de
    tests/test_redis_auth_clients.py exige que todo from_url de app/ salga
    de Settings.redis_url (la contrasena viaja solo en esa URL, #3232).
    """
    with _clients_lock:
        client = _clients.get(redis_url)
        if client is None:
            import redis as _redis

            from app.core.redis_retry import no_retry

            client = _redis.from_url(
                redis_url, socket_connect_timeout=2, socket_timeout=2,
                retry=no_retry(),
            )
            _clients[redis_url] = client
        return client


def record_job(job_id: str, *, redis_url: str | None = None) -> bool:
    """Latido desde el listener del planificador.

    Fail-open: si Redis no esta o la escritura falla, loguea y devuelve
    False; NUNCA lanza (un job no puede morir por grabar su propio latido).
    """
    try:
        url = redis_url or get_settings().redis_url
        record(_client_for(url), job_id)
        return True
    except Exception:
        logger.warning(
            "scheduler_heartbeat: no se pudo grabar el latido de %s",
            job_id, exc_info=True,
        )
        return False


def last_runs(job_ids: list[str], *, redis_url: str | None = None) -> dict[str, datetime | None]:
    """Latidos de varios jobs en una lectura, para readiness.

    Sin el enfriamiento de ``last_run_state``: aquel protege el registro
    del scheduler de pagar timeouts repetidos, pero aqui un fallo
    transitorio de Redis dejaria el estado publico degradado mas tiempo
    del necesario. Lanza si Redis no responde (el llamador degrada el check);
    un job sin latido o con valor ilegible vale None, nunca una fecha
    inventada.
    """
    url = redis_url or get_settings().redis_url
    client = _client_for(url)
    raw_values = client.mget([heartbeat_key(job_id) for job_id in job_ids])
    result: dict[str, datetime | None] = {}
    for job_id, raw in zip(job_ids, raw_values, strict=True):
        parsed: datetime | None = None
        if raw:
            try:
                text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
                candidate = datetime.fromisoformat(text.strip())
                parsed = candidate if candidate.tzinfo else candidate.replace(tzinfo=UTC)
            except ValueError:
                parsed = None
        result[job_id] = parsed
    return result


def last_run_state(
    job_id: str, *, redis_url: str | None = None
) -> tuple[datetime | None, bool]:
    """(ultimo latido, lectura fiable) de un job.

    La segunda componente distingue "no consta latido" (lectura OK, clave
    ausente o ilegible: no hay cadencia que preservar) de "no se pudo leer"
    (Redis caido o en enfriamiento: la cadencia es desconocida). Quien
    programa el arranque necesita esa diferencia: ante desconocido, un job
    largo debe adelantar una corrida escalonada en vez de esperar otro
    intervalo entero, o cada deploy con Redis aun sin listo lo deja
    famelico. Fail-open: nunca lanza.
    """
    global _read_failed_until
    if time.monotonic() < _read_failed_until:
        return None, False
    try:
        url = redis_url or get_settings().redis_url
        raw = _client_for(url).get(heartbeat_key(job_id))
        if not raw:
            return None, True
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        parsed = datetime.fromisoformat(str(raw).strip())
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)), True
    except ValueError:
        # Valor ilegible con lectura OK: no consta latido, sin enfriamiento.
        return None, True
    except Exception:
        _read_failed_until = time.monotonic() + READ_FAILURE_COOLDOWN_SECONDS
        logger.warning(
            "scheduler_heartbeat: no se pudo leer el latido de %s; "
            "lecturas en enfriamiento %.0fs",
            job_id, READ_FAILURE_COOLDOWN_SECONDS,
            exc_info=True,
        )
        return None, False


def last_run(job_id: str, *, redis_url: str | None = None) -> datetime | None:
    """Ultimo latido de un job, o None si no hay / no se puede leer.

    OJO: None significa "no consta ejecucion", no "seguro que no corrio";
    el catch-up del scheduler lo trata como no ejecutado solo dentro de su
    ventana acotada y con actores idempotentes/coalescidos, asi que un
    duplicado ocasional es el precio de no perder una semana entera. Para
    distinguir ausencia de ilegibilidad, ver last_run_state.
    """
    seen, _reliable = last_run_state(job_id, redis_url=redis_url)
    return seen
