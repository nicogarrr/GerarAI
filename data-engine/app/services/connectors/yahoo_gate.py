"""Compuerta de ritmo para Yahoo Finance: pacer global con espera acotada.

El breaker (data_source_health) corta cuando Yahoo ya fallo; esto evita llegar
ahi: separa las peticiones entre todos los procesos (Redis, o por proceso sin
Redis) y respeta un Retry-After. La espera tiene TOPE: en una ruta de usuario
nunca se encola sin limite; si no hay hueco a tiempo se lanza ``YahooBusy``
(degradacion explicita, el consumidor trata el RuntimeError como "sin dato").

El intervalo por defecto es una cota conservadora DECLARADA, no medida: no hay
cuota publicada de Yahoo para la chart API. Se ajusta con la telemetria real.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from app.services.connectors.global_pacing import GlobalPacer

logger = logging.getLogger(__name__)

YAHOO_MIN_INTERVAL_SECONDS = 0.2
# Tope de espera por defecto en la ruta de peticion de usuario.
DEFAULT_MAX_WAIT_SECONDS = 1.0
# Tope del cooldown por Retry-After (declarado, no medido).
MAX_COOLDOWN_SECONDS = 120.0


class YahooBusy(RuntimeError):
    """No hubo hueco de ritmo a tiempo (o hay cooldown de Retry-After vigente)."""


def _redis_client():
    try:
        import redis as _redis

        from app.core.config import get_settings
        from app.core.redis_retry import no_retry

        url = get_settings().redis_url
        if not url:
            return None
        return _redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=1.0, retry=no_retry())
    except Exception:  # noqa: BLE001 - sin Redis: pacing local por proceso
        return None


yahoo_pacer = GlobalPacer(
    "yahoo",
    min_interval_seconds=YAHOO_MIN_INTERVAL_SECONDS,
    redis_client_factory=_redis_client,
)


async def pace(max_wait: float = DEFAULT_MAX_WAIT_SECONDS) -> None:
    """Espera su hueco como mucho ``max_wait`` s; si no, ``YahooBusy``.

    Decide ANTES de reservar: un rechazo no consume hueco ni empuja a nadie.
    """
    if not await yahoo_pacer.wait_within(max_wait):
        raise YahooBusy(f"sin hueco de ritmo en {max_wait:.1f}s (o cooldown de Retry-After); sin llamada")


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        seconds = (when - datetime.now(UTC)).total_seconds()
    if math.isnan(seconds) or seconds <= 0:
        return None
    return seconds


def note_retry_after(value: str | None) -> None:
    """Retry-After (segundos o fecha HTTP) -> cooldown global extend-only.

    Tope MAX_COOLDOWN_SECONDS: un valor absurdo ("inf", "1e9") no deja a Yahoo
    cortado para todos durante horas; si el bloqueo es real, el breaker manda.
    """
    seconds = _retry_after_seconds(value)
    if seconds is not None:
        yahoo_pacer.cool_down(min(seconds, MAX_COOLDOWN_SECONDS))
