"""Redis caching decorator for market data, portfolio valuations, and DCA schedules.

Provides a unified caching layer with:
- 5-minute TTL for market data
- Dependency-based invalidation for portfolio valuations
- Cache hit rate tracking
- Fail-open behavior (degrades gracefully if Redis is unavailable)
- Tenant isolation

Expected cache hit rate >70% for repeated requests.
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import threading
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any, ParamSpec, TypeVar, cast

from app.core.redis_client import redis_client_with_backoff, redis_down

logger = logging.getLogger(__name__)

P = ParamSpec("P")
T = TypeVar("T")

# TTL por tipo de dato
MARKET_DATA_TTL = 300  # 5 minutos
PORTFOLIO_VALUATION_TTL = 600  # 10 minutos
DCA_SCHEDULE_TTL = 300  # 5 minutos
PEER_RATIOS_TTL = 600  # 10 minutos: el universo de comparables solo cambia con corridas del motor

# Prefijos de cache
MARKET_DATA_PREFIX = "market_data"
PORTFOLIO_VALUATION_PREFIX = "portfolio_valuation"
DCA_SCHEDULE_PREFIX = "dca_schedule"
PEER_RATIOS_PREFIX = "peer_ratios"

# Metricas de cache
_cache_stats: dict[str, dict[str, int]] = {
    "market_data": {"hits": 0, "misses": 0},
    "portfolio_valuation": {"hits": 0, "misses": 0},
    "dca_schedule": {"hits": 0, "misses": 0},
    "peer_ratios": {"hits": 0, "misses": 0},
}
_stats_lock = threading.Lock()

# Cliente Redis con backoff (estado propio del modulo: cliente y circuito
# independientes; solo la implementacion es compartida, en
# app.core.redis_client).
_redis_state: dict[str, Any] = {
    "client": None,
    "down_until": 0.0,
}


def _redis_client():
    """Cliente Redis con timeouts cortos; None sin URL o en backoff tras un fallo."""
    return redis_client_with_backoff(
        _redis_state,
        connect_timeout=0.5,
        socket_timeout=0.5,
        verify_ping=True,
        unavailable_log="Redis unavailable for caching",
        log_logger=logger,
    )


def _redis_down() -> None:
    """Marca Redis como caido y activa el backoff."""
    redis_down(_redis_state)


def _tenant_from_db(db) -> int | None:
    """Extrae tenant_id de db.info o None."""
    if hasattr(db, 'info'):
        return db.info.get("tenant_id")
    return None


def tenant_from_first_db_arg(args: Any, kwargs: Any) -> int | None:
    """extract_tenant para funciones de modulo cuya Session es el primer argumento.

    El decorador asume metodos (self, db, ...); las funciones cacheadas de
    modulo reciben (db, ...) y necesitan este extractor para que la clave
    quede aislada por tenant.
    """
    db = kwargs.get("db") if isinstance(kwargs, dict) else None
    if db is None and args:
        db = args[0]
    return _tenant_from_db(db) if db is not None else None


def tenant_from_method_db_arg(args: Any, kwargs: Any) -> int | None:
    """extract_tenant para metodos cuya Session es el segundo argumento.

    El decorador asume (self, db, ...); este extractor cubre ademas la
    llamada con ``db=``. Lo comparten los servicios cacheados (DCA schedule,
    valoracion de cartera) para que la clave quede aislada por tenant con la
    misma regla.
    """
    db = kwargs.get("db")
    if db is None and len(args) >= 2:
        db = args[1]
    return _tenant_from_db(db) if db is not None else None


def _json_default(value: Any) -> Any:
    """Serializa tipos no-JSON de forma estable entre miss y hit.

    Decimal -> float, date/datetime -> ISO 8601, set -> lista ordenada. Sin
    esto el primer request (miss) devolvia Decimals/objetos date y el segundo
    (hit) strings planos: misma ruta, dos shapes distintos.
    """
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    return str(value)


def _restore_serialized(value: Any) -> Any:
    """Recupera claves int que JSON convirtio a str (p. ej. {company_id: precio})."""
    if isinstance(value, dict) and value and all(
        isinstance(k, str) and k.isdigit() for k in value
    ):
        return {int(k): v for k, v in value.items()}
    return value


def _make_cache_key(prefix: str, tenant_id: int | None, *args: Any, **kwargs: Any) -> str:
    """Genera clave de cache con aislamiento por tenant."""
    # Tenant en la clave para aislamiento
    tenant_part = f"tenant:{tenant_id}" if tenant_id else "unscoped"
    
    # Serializar args y kwargs de forma determinista
    key_data = {
        "args": args,
        "kwargs": {k: v for k, v in sorted(kwargs.items())},
    }
    key_json = json.dumps(key_data, sort_keys=True, default=str)
    key_hash = hashlib.sha256(key_json.encode()).hexdigest()[:16]
    
    return f"{prefix}:{tenant_part}:{key_hash}"


def _record_hit(category: str) -> None:
    """Registra un cache hit en las metricas."""
    with _stats_lock:
        _cache_stats[category]["hits"] += 1


def _record_miss(category: str) -> None:
    """Registra un cache miss en las metricas."""
    with _stats_lock:
        _cache_stats[category]["misses"] += 1


def get_cache_stats() -> dict[str, dict[str, Any]]:
    """Devuelve estadisticas de cache con hit rate."""
    with _stats_lock:
        stats = {}
        for category, counts in _cache_stats.items():
            hits = counts["hits"]
            misses = counts["misses"]
            total = hits + misses
            hit_rate = (hits / total * 100) if total > 0 else 0.0
            stats[category] = {
                "hits": hits,
                "misses": misses,
                "total": total,
                "hit_rate": hit_rate,
            }
        return stats


# Singleflight por clave (P12): sin esto, al caducar una clave caliente
# (valoración de cartera, precios) TODAS las peticiones concurrentes en
# miss recalculaban a la vez (stampede) y saturaban BD/proveedor justo
# cuando la caché debía protegerlos. Un hilo calcula; el resto espera y
# relee la caché. Solo en proceso (entre procesos sigue habiendo un
# cálculo por proceso, no por petición) y solo con Redis disponible:
# sin Redis el que espera no encontraría nada al despertar.
_inflight: dict[str, dict[str, Any]] = {}
_inflight_guard = threading.Lock()
_SINGLEFLIGHT_WAIT_S = 60.0


def _acquire_inflight(key: str) -> threading.Lock | None:
    """Lock por clave o None si hay que calcular sin esperar.

    None en dos casos fail-open: reentrada del mismo hilo (una función
    cacheada que se llama a sí misma con la misma clave no debe
    autobloquearse) y espera agotada (el cálculo en curso tarda más que
    el presupuesto: calcular en paralelo es mejor que colgar).
    """
    tid = threading.get_ident()
    with _inflight_guard:
        entry = _inflight.get(key)
        if entry is None:
            entry = {"lock": threading.Lock(), "refs": 0, "owner": None}
            _inflight[key] = entry
        if entry["owner"] == tid:
            return None
        entry["refs"] += 1
    if not entry["lock"].acquire(timeout=_SINGLEFLIGHT_WAIT_S):
        with _inflight_guard:
            entry["refs"] -= 1
            if entry["refs"] == 0 and _inflight.get(key) is entry:
                del _inflight[key]
        return None
    with _inflight_guard:
        entry["owner"] = tid
    return entry["lock"]


def _release_inflight(key: str, lock: threading.Lock | None) -> None:
    if lock is None:
        return
    with _inflight_guard:
        entry = _inflight.get(key)
        if entry is not None and entry["lock"] is lock:
            entry["owner"] = None
            entry["refs"] -= 1
            if entry["refs"] == 0:
                del _inflight[key]
    lock.release()


def reset_cache_stats() -> None:
    """Resetea las metricas de cache (para tests)."""
    with _stats_lock:
        for category in _cache_stats:
            _cache_stats[category] = {"hits": 0, "misses": 0}


def invalidate_portfolio_cache(tenant_id: int | None = None, db=None) -> None:
    """Invalida cache de valoraciones de cartera por tenant.
    
    Args:
        tenant_id: ID del tenant a invalidar, o None para invalidar todo.
        db: Session opcional para extraer tenant_id de db.info.
    """
    if tenant_id is None and db is not None:
        tenant_id = _tenant_from_db(db)
    client = _redis_client()
    if client is None:
        return
    
    try:
        if tenant_id is not None:
            # Invalidar solo este tenant
            pattern = f"{PORTFOLIO_VALUATION_PREFIX}*:tenant:{tenant_id}:*"
        else:
            # Invalidar todo
            pattern = f"{PORTFOLIO_VALUATION_PREFIX}:*"
        
        cursor = 0
        while True:
            cursor, keys = client.scan(cursor, match=pattern, count=100)
            if keys:
                client.delete(*keys)
            if cursor == 0:
                break
        logger.info(f"Invalidated portfolio cache for tenant_id={tenant_id}")
    except Exception as exc:
        logger.warning(f"Failed to invalidate portfolio cache: {exc}")
        _redis_down()


def invalidate_market_data_cache() -> int | None:
    """Invalida toda la cache de datos de mercado.

    Devuelve el numero de claves borradas (0 si no habia ninguna), o None
    si Redis no esta disponible o el borrado falla. Los llamadores que
    ignoran el retorno conservan el comportamiento de siempre; el script
    de ops lo usa para salir != 0 cuando nada se ha borrado de verdad.
    """
    client = _redis_client()
    if client is None:
        return None

    try:
        pattern = f"{MARKET_DATA_PREFIX}:*"
        deleted = 0
        cursor = 0
        while True:
            cursor, keys = client.scan(cursor, match=pattern, count=100)
            if keys:
                deleted += client.delete(*keys)
            if cursor == 0:
                break
        logger.info(f"Invalidated market data cache ({deleted} keys)")
        return deleted
    except Exception as exc:
        logger.warning(f"Failed to invalidate market data cache: {exc}")
        _redis_down()
        return None


def invalidate_dca_cache(tenant_id: int | None = None, db=None) -> None:
    """Invalida cache de schedules DCA por tenant.
    
    Args:
        tenant_id: ID del tenant a invalidar, o None para invalidar todo.
        db: Session opcional para extraer tenant_id de db.info.
    """
    if tenant_id is None and db is not None:
        tenant_id = _tenant_from_db(db)
    client = _redis_client()
    if client is None:
        return
    
    try:
        if tenant_id is not None:
            pattern = f"{DCA_SCHEDULE_PREFIX}*:tenant:{tenant_id}:*"
        else:
            pattern = f"{DCA_SCHEDULE_PREFIX}:*"
        
        cursor = 0
        while True:
            cursor, keys = client.scan(cursor, match=pattern, count=100)
            if keys:
                client.delete(*keys)
            if cursor == 0:
                break
        logger.info(f"Invalidated DCA cache for tenant_id={tenant_id}")
    except Exception as exc:
        logger.warning(f"Failed to invalidate DCA cache: {exc}")
        _redis_down()


def cached(
    *,
    prefix: str,
    ttl: int,
    category: str,
    extract_tenant: Callable[[Any, Any], int | None] | None = None,
    cache_if: Callable[[T], bool] | None = None,
) -> Callable[[Callable[P, T]], Callable[P, T]]:
    """Decorator para cachear resultados en Redis con fail-open.
    
    Args:
        prefix: Prefijo de la clave de cache.
        ttl: Time-to-live en segundos.
        category: Categoria para metricas (market_data, portfolio_valuation, dca_schedule).
        extract_tenant: Funcion opcional para extraer tenant_id de los argumentos.
        cache_if: Predicado opcional para guardar el resultado como fresco.
    
    Returns:
        Decorator que cachea la funcion.
    """
    def decorator(func: Callable[P, T]) -> Callable[P, T]:
        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            # Extraer tenant_id del primer argumento Session (db)
            tenant_id = None
            db = kwargs.get("db")
            if db is not None:
                tenant_id = _tenant_from_db(db)
            elif len(args) >= 2 and hasattr(args[1], 'info'):  # args[0] es self, args[1] es db
                tenant_id = _tenant_from_db(args[1])
            
            if extract_tenant is not None and tenant_id is None:
                try:
                    tenant_id = extract_tenant(args, kwargs)  # type: ignore[arg-type]
                except Exception:  # noqa: BLE001
                    # Extraccion opcional de tenant_id: degrada a None de forma
                    # segura, pero deja rastro en debug para poder diagnosticarlo.
                    logger.debug(
                        "extract_tenant fallo en cache_tenant_aware; se degrada a clave sin tenant",
                        exc_info=True,
                    )
            
            # Private caches must never read or write a shared unscoped key.
            # Extractor failures still allow computation, but not memoization.
            private_cache = extract_tenant is not None or category in {"portfolio_valuation", "dca_schedule"}
            known_tenant = (
                type(tenant_id) is int and tenant_id > 0
                or isinstance(tenant_id, str) and bool(tenant_id.strip())
            )
            if private_cache and not known_tenant:
                return func(*args, **kwargs)

            # Filtrar self y Session para una clave determinista entre requests
            clean_args = []
            for i, arg in enumerate(args):
                if i == 0 and hasattr(arg, func.__name__):
                    continue
                if hasattr(arg, "info") and (hasattr(arg, "execute") or hasattr(arg, "scalars")):
                    continue
                clean_args.append(arg)

            clean_kwargs = {
                k: v for k, v in kwargs.items()
                if k not in ("db", "session") and not (hasattr(v, "info") and hasattr(v, "scalars"))
            }

            # Generar clave de cache
            cache_key = _make_cache_key(prefix, tenant_id, *clean_args, **clean_kwargs)
            
            client = _redis_client()

            _miss = object()

            def _read_cache() -> Any:
                """Valor cacheado o el centinela de miss (Redis caído: fail-open).

                Centinela y no None: un resultado cacheado puede ser JSON
                null legítimo y debe contar como hit, no recalcular siempre.
                """
                if client is None:
                    return _miss
                try:
                    cached_value = client.get(cache_key)
                except Exception as exc:
                    logger.debug(f"Cache read failed for {cache_key}: {exc}")
                    _redis_down()
                    return _miss
                if cached_value is None:
                    return _miss
                _record_hit(category)
                logger.debug(f"Cache hit: {cache_key}")
                return _restore_serialized(json.loads(cached_value))

            hit = _read_cache()
            if hit is not _miss:
                return cast(T, hit)

            # Miss: un solo hilo calcula por clave (singleflight); los
            # demás esperan y releen. Sin Redis no hay nada que releer,
            # así que no se serializa a nadie.
            lock = _acquire_inflight(cache_key) if client is not None else None
            try:
                if lock is not None:
                    hit = _read_cache()
                    if hit is not _miss:
                        return cast(T, hit)

                _record_miss(category)
                result = func(*args, **kwargs)

                # Misma forma en miss y en hit: la respuesta recien calculada pasa
                # por el mismo ciclo JSON que una leida de cache. Si no se puede
                # serializar (p. ej. referencias circulares), se devuelve tal cual
                # y no se cachea: la cache nunca rompe una respuesta.
                try:
                    serialized = json.dumps(result, default=_json_default)
                    result = cast(T, _restore_serialized(json.loads(serialized)))
                except (TypeError, ValueError) as exc:
                    logger.debug(f"Result not cacheable for {func.__name__}: {exc}")
                    return result

                # Guardar en cache (salvo payload degradado declarado:
                # servirlo sí, fijarlo como fresco durante el TTL no)
                if client is not None and (cache_if is None or cache_if(result)):
                    try:
                        # redis-py depreco setex (DeprecationWarning desde 2.6.12): set con ex=ttl
                        client.set(cache_key, serialized, ex=ttl)
                        logger.debug(f"Cached result: {cache_key} (TTL={ttl}s)")
                    except Exception as exc:
                        logger.debug(f"Cache write failed for {cache_key}: {exc}")
                        _redis_down()

                return result
            finally:
                _release_inflight(cache_key, lock)
        
        return wrapper
    return decorator
