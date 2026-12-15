"""Caché corta del cálculo de /api/market/movers con invalidación explícita.

`compute_session_changes(db)` recorre los cierres de todo el universo (~230 ms con
1200 compañías) y Movers lo pedía en cada llamada. El resultado solo cambia
cuando se escriben cierres oficiales (source="yfinance"), y eso pasa por un
único camino: `propicks_price_service.upsert_prices` (sync diario de cierres,
backfill de historia y job F2 de propicks).

- TTL corto (`TTL_SECONDS`): tope de antigüedad aunque falle la invalidación.
- Invalidación explícita: `upsert_prices` marca la sesión con
  `mark_prices_written(db)`; tras el `commit` (nunca antes, para no recachear
  datos viejos entre la invalidación y el commit) se vacía la caché local y se
  sube una versión en Redis (`market_prices:version`).
- Varios procesos: el sync corre en el worker de dramatiq, no en el backend.
  Cada entrada guarda la versión de Redis leída ANTES de calcular; si otro
  proceso la sube, la siguiente petición recalcula. Sin Redis (o caído) la caché
  degrada a TTL puro y Redis no se reintenta durante el backoff de su
  propio circuito (helper de `app.core.redis_client`, 30 s).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.redis_client import redis_client_with_backoff, redis_down

logger = logging.getLogger(__name__)

TTL_SECONDS = 60.0
VERSION_KEY = "market_prices:version"
_SESSION_FLAG = "market_prices_written"
_lock = threading.Lock()
_compute_lock = threading.Lock()
# Lock propio de las entradas anidadas (common_sessions se pide DENTRO del
# cálculo de Movers/changes, que ya tiene _compute_lock: Lock no es reentrante).
_nested_compute_lock = threading.Lock()
_entry: dict[str, Any] | None = None
# Variante por clave (/api/market/changes con conjuntos de tickers): cada
# conjunto tiene su entrada con la misma semántica de TTL + versión.
_entry_by_key: dict[str, dict[str, Any]] = {}
# Tope de conjuntos distintos retenidos (los tickers de watchlist/cartera de
# cada tenant): al superarlo se vacía entero; peor caso = un recálculo.
_KEYED_MAX = 64
_generation = 0
_redis_state: dict[str, Any] = {"client": None, "down_until": 0.0}


def _redis():
    """Cliente Redis con timeouts cortos; None sin URL o en backoff tras un fallo."""
    return redis_client_with_backoff(_redis_state, connect_timeout=0.25, socket_timeout=0.25)


def _redis_down() -> None:
    redis_down(_redis_state)


def _read_version() -> str | None:
    client = _redis()
    if client is None:
        return None
    try:
        raw = client.get(VERSION_KEY)
    except Exception:
        _redis_down()
        return None
    if raw is None:
        return "0"
    return raw.decode() if isinstance(raw, bytes) else str(raw)


def _bump_version() -> None:
    client = _redis()
    if client is None:
        return
    try:
        client.incr(VERSION_KEY)
    except Exception:
        _redis_down()


def invalidate() -> None:
    """Vacía la caché de este proceso y avisa al resto (versión en Redis)."""
    global _entry, _generation
    with _lock:
        _entry = None
        _entry_by_key.clear()
        _generation += 1
    _bump_version()


def clear_local() -> None:
    """Solo la caché local (tests)."""
    global _entry
    with _lock:
        _entry = None
        _entry_by_key.clear()
        _refresh_failed_at.clear()


def get_or_compute(compute: Callable[[], Any], *, ttl: float = TTL_SECONDS) -> Any:
    """Devuelve el cálculo cacheado si es reciente y nadie escribió cierres desde entonces."""
    global _entry
    version = _read_version()
    now = time.monotonic()
    with _lock:
        entry = _entry
    if entry is not None and now - entry["at"] < ttl and entry["version"] == version:
        return entry["value"]
    # Un solo cálculo a la vez: las peticiones simultáneas tras caducar esperan
    # al primero en vez de lanzar N recorridos completos.
    with _compute_lock:
        with _lock:
            entry = _entry
        if entry is not None and time.monotonic() - entry["at"] < ttl and entry["version"] == version:
            return entry["value"]
        with _lock:
            generation = _generation
        started = time.monotonic()
        value = compute()
        with _lock:
            # Si alguien invalidó mientras se calculaba, no se guarda: el valor
            # podría ser anterior a esa escritura.
            if generation == _generation:
                _entry = {"at": started, "version": version, "value": value}
        return value


def get_or_compute_keyed(
    key: str, compute: Callable[[], Any], *, ttl: float = TTL_SECONDS, nested: bool = False
) -> Any:
    """get_or_compute con una entrada por clave (p. ej. conjunto de tickers).

    /api/market/changes recalculaba en cada carga de /watchlist (prod
    2026-11-09: 8-9 s con 12 tickers cuando la BD va lenta). Mismo TTL y la
    misma invalidación por escritura de cierres que la caché de Movers."""
    version = _read_version()
    now = time.monotonic()
    with _lock:
        entry = _entry_by_key.get(key)
    if entry is not None and now - entry["at"] < ttl and entry["version"] == version:
        return entry["value"]
    with (_nested_compute_lock if nested else _compute_lock):
        with _lock:
            entry = _entry_by_key.get(key)
        if entry is not None and time.monotonic() - entry["at"] < ttl and entry["version"] == version:
            return entry["value"]
        with _lock:
            generation = _generation
        started = time.monotonic()
        value = compute()
        with _lock:
            if generation == _generation:
                if len(_entry_by_key) >= _KEYED_MAX:
                    _entry_by_key.clear()
                _entry_by_key[key] = {"at": started, "version": version, "value": value, "generation": generation}
        return value


# Refrescos en segundo plano en curso, por clave (single-flight), y cuando fallo el
# ultimo: tras un fallo no se reintenta durante _REFRESH_RETRY_SECONDS.
_refreshing: set[str] = set()
_refresh_failed_at: dict[str, float] = {}
_REFRESH_RETRY_SECONDS = 30.0


def _background_refresh(
    key: str, refresh: Callable[[], Any], version: str | None, generation: int
) -> None:
    try:
        started = time.monotonic()
        value = refresh()
        with _lock:
            # `generation` es la vigente cuando se decidio servir stale: si alguien
            # invalido desde entonces (antes o durante el calculo), el valor podria
            # ser anterior a esa escritura y no se guarda.
            if generation == _generation:
                # Misma cota que get_or_compute_keyed: sin esto el refresco
                # SWR insertaba claves nuevas sin limite (fuga lenta por
                # conjuntos de tickers distintos entre tenants).
                if key not in _entry_by_key and len(_entry_by_key) >= _KEYED_MAX:
                    _entry_by_key.clear()
                _entry_by_key[key] = {
                    "at": started, "version": version, "value": value, "generation": generation,
                }
            _refresh_failed_at.pop(key, None)
    except Exception:  # noqa: BLE001 - segundo plano: el valor viejo sigue sirviendose
        with _lock:
            if key not in _refresh_failed_at and len(_refresh_failed_at) >= _KEYED_MAX:
                _refresh_failed_at.clear()
            _refresh_failed_at[key] = time.monotonic()
        logger.warning("movers_cache: refresco en segundo plano fallido (%s)", key, exc_info=True)
    finally:
        with _lock:
            _refreshing.discard(key)


def get_or_compute_keyed_swr(
    key: str,
    compute: Callable[[], Any],
    refresh: Callable[[], Any],
    *,
    ttl: float = TTL_SECONDS,
    stale_max: float,
    nested: bool = False,
) -> Any:
    """get_or_compute_keyed con stale-while-revalidate acotado.

    Declarado: con la entrada ya caducada por TTL (``ttl <= edad < stale_max``) y
    SIN escrituras de cierres desde entonces (misma version de Redis y misma
    generacion local), se sirve el ultimo valor AL INSTANTE y se refresca en un hilo
    con ``refresh`` (que debe abrir su propia sesion de BD). Una escritura de cierres
    (version/generacion distinta), una entrada inexistente o una edad >= ``stale_max``
    siguen el camino de siempre: calculo bloqueante. Un fallo del refresco no rompe
    nada: se sigue sirviendo el valor viejo hasta ``stale_max`` y se reintenta tras
    ``_REFRESH_RETRY_SECONDS``.

    Atomicidad: la entrada, su generacion y la decision de servirla se evaluan en
    UN solo bloque bajo ``_lock``; una invalidacion local (que sube la generacion
    bajo ese mismo lock) o ocurre antes (camino bloqueante) o despues (la peticion
    ya estaba en curso). Limite declarado (Redis, entre procesos): la version se
    lee ANTES del bloque y una subida remota posterior no es observable de forma
    atomica; la ventana es la de una peticion en curso (micro-segundos mas un RTT
    Redis), igual que en get_or_compute_keyed, y la siguiente peticion ya ve la
    version nueva."""
    version = _read_version()
    now = time.monotonic()
    spawn = False
    serve_stale = False
    stale_value: Any = None
    generation = _generation
    with _lock:
        entry = _entry_by_key.get(key)
        if (
            entry is not None
            and entry["version"] == version
            and entry.get("generation") == _generation
        ):
            age = now - entry["at"]
            if age < ttl:
                return entry["value"]
            if age < stale_max:
                failed_at = _refresh_failed_at.get(key)
                recently_failed = failed_at is not None and now - failed_at < _REFRESH_RETRY_SECONDS
                spawn = key not in _refreshing and not recently_failed
                if spawn:
                    _refreshing.add(key)
                generation = _generation
                stale_value = entry["value"]
                serve_stale = True
    if serve_stale:
        if spawn:
            threading.Thread(
                target=_background_refresh, args=(key, refresh, version, generation), daemon=True
            ).start()
        return stale_value
    return get_or_compute_keyed(key, compute, ttl=ttl, nested=nested)


def mark_prices_written(db: Session) -> None:
    """Marca la sesión: al hacer commit se invalidará la caché de Movers."""
    db.info[_SESSION_FLAG] = True


@event.listens_for(Session, "after_commit")
def _invalidate_after_commit(session: Session) -> None:
    if session.info.pop(_SESSION_FLAG, False):
        invalidate()


@event.listens_for(Session, "after_rollback")
def _clear_flag_after_rollback(session: Session) -> None:
    session.info.pop(_SESSION_FLAG, None)
