"""Recomendaciones de inversión explicadas (investigación, no asesoramiento).

Solo lectura: el motor puntúa con los datos persistidos y no persiste la
recomendación ni ejecuta órdenes. Cada respuesta lleva el aviso
«Not financial advice» y, por cada dato, su fuente; lo que falta sale como
``SIN_DATOS``.

La foto diaria permanente de la señal (validación histórica) la toma el
actor ``refresh_recommendation_history``, nunca este GET; aquí solo se lee
su agregado en ``/history``.
"""

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.i18n import current_language
from app.core.redis_client import redis_client_with_backoff, redis_down
from app.models import Company
from app.services.company_resolver import resolve_company
from app.services.recommendation_engine import recommend_for_companies, recommend_for_company
from app.services.recommendation_history_service import recommendation_history

router = APIRouter()
logger = logging.getLogger(__name__)

# --- Lote cacheado SWR fechado + frío no bloqueante ----------------------
# El lote (cartera+watchlist, hasta 60) tardaba 10,8-47,9 s en producción
# y la pantalla corta a los 8 s sin reintento: en frío la primera pasada
# casi siempre caía a «el motor no responde» aunque el cálculo siguiera
# detrás. Ahora ninguna request espera al motor entero:
# - Fresco completo (120 s): se sirve de memoria.
# - Vencido con copia completa: se sirve AL INSTANTE fechada (as_of +
#   stale=True) y un único hilo de fondo refresca con sesión propia.
# - Frío sin copia: se arranca el cálculo en fondo y se responde AL
#   INSTANTE con pending=True (items vacío); el hilo publica parciales
#   por trozos (primero 10, luego de 25 en 25, en el orden pedido:
#   cartera antes que watchlist) y las siguientes lecturas sirven el
#   parcial útil fechado con pending/partial hasta completar. La vista
#   reintenta sola unos segundos y pinta el parcial en cuanto existe.
# - Fallo de cálculo/refresco: se conserva lo que hubiera (copia fechada
#   o parcial) y se reintenta tras 30 s; sin nada que servir se declara
#   unavailable=True, nunca un ranking vacío disfrazado de «sin datos».
# Sin tenant no se cachea (dev/tests sin identidad mezclarían alcances:
# la recomendación depende de cartera/DCA del tenant); ese camino sigue
# síncrono porque no hay identidad a la que atar el fondo.
#
# Dos procesos uvicorn (A23, 2026-12-15): la caché en memoria es POR
# PROCESO, así que el precalentado de Inicio caía en un worker y la
# página en el otro y volvía el frío (pending/degradado) aunque el lote
# ya estuviera calculado. La entrada (completa o parcial) y el marcador
# de cálculo en curso se comparten por Redis, fail-open: sin Redis el
# comportamiento es el de antes, solo memoria local.
_BATCH_TTL_S = 120.0
_BATCH_RETRY_S = 30.0
_BATCH_FIRST_CHUNK = 10
_BATCH_CHUNK = 25
@dataclass(frozen=True)
class _BatchEntry:
    published_at: float
    items: dict
    computed_by_ticker: dict[str, float]
    complete: bool

    @property
    def oldest(self) -> float:
        return min(self.computed_by_ticker.values(), default=self.published_at)


_batch_cache: dict[tuple, _BatchEntry] = {}
_batch_inflight: dict = {}
_batch_retry_after: dict = {}
_batch_guard = threading.Lock()
# Copia completa compartida: vive más que el TTL de frescura para seguir
# sirviéndose fechada (SWR) tras reinicios y entre workers.
_SHARED_COMPLETE_TTL_S = 6 * 3600
_SHARED_PARTIAL_TTL_S = 600
_SHARED_INFLIGHT_TTL_S = 300
_redis_state: dict = {"client": None, "down_until": 0.0}


def _redis():
    return redis_client_with_backoff(
        _redis_state, connect_timeout=0.25, socket_timeout=0.25,
    )


def _shared_key(key) -> str:
    _bind, tenant_id, language, wanted = key
    digest = hashlib.sha256(",".join(wanted).encode()).hexdigest()[:24]
    # Las copias anteriores no distinguen fecha de lote de edad por valor.
    # Separar el formato también impide que un worker antiguo sobrescriba fechas.
    return f"recommendations:batch:v2:{tenant_id}:{language}:{digest}"


def _shared_read(key):
    client = _redis()
    if client is None:
        return None
    try:
        raw = client.get(_shared_key(key))
    except Exception:  # noqa: BLE001 - caché compartida fail-open
        redis_down(_redis_state)
        return None
    if not raw:
        return None
    try:
        payload = json.loads(raw)
        items = payload["items"]
        raw_stamps = payload["computed_by_ticker"]
        published_at = float(payload["published_at"])
        if not isinstance(items, dict) or not isinstance(raw_stamps, dict) or items.keys() != raw_stamps.keys():
            return None
        stamps = {ticker: float(stamp) for ticker, stamp in raw_stamps.items()}
        if not isfinite(published_at) or any(not isfinite(stamp) or stamp > published_at for stamp in stamps.values()):
            return None
        return _BatchEntry(published_at, items, stamps, payload["complete"] is True)
    except (KeyError, TypeError, ValueError):
        return None


def _shared_write(key, entry: _BatchEntry) -> None:
    client = _redis()
    if client is None:
        return
    try:
        client.setex(
            _shared_key(key),
            _SHARED_COMPLETE_TTL_S if entry.complete else _SHARED_PARTIAL_TTL_S,
            json.dumps({
                "published_at": entry.published_at, "items": entry.items,
                "complete": entry.complete, "computed_by_ticker": entry.computed_by_ticker,
            }, default=str),
        )
    except Exception:  # noqa: BLE001 - caché compartida fail-open
        redis_down(_redis_state)


def _best_entry(key):
    """La mejor entrada entre memoria local y Redis (otro worker).

    Completa manda sobre parcial; a igualdad, la más reciente. Sin esto
    un worker servía pending mientras el otro ya tenía el lote entero.
    """
    with _batch_guard:
        local = _batch_cache.get(key)
    shared = _shared_read(key)
    candidates = [entry for entry in (local, shared) if entry is not None]
    if not candidates:
        return None
    return max(candidates, key=lambda entry: (entry.complete, entry.published_at))


def _latest_items(entries, wanted, cutoff: float) -> tuple[dict, dict[str, float]]:
    """Conserva por valor el cálculo más reciente, no la publicación más nueva."""
    items: dict = {}
    stamps: dict[str, float] = {}
    for entry in entries:
        for ticker in wanted:
            calculated = entry.computed_by_ticker.get(ticker)
            if calculated is not None and calculated >= cutoff and (ticker not in stamps or calculated > stamps[ticker]):
                items[ticker] = entry.items[ticker]
                stamps[ticker] = calculated
    return items, stamps


def _salvaged_items(key, wanted, entry) -> tuple[dict, dict[str, float]]:
    """Rescate para mostrar al instante, incluido lo vencido pero fechado."""
    with _batch_guard:
        candidates = [cached for other_key, cached in _batch_cache.items()
                      if other_key != key and other_key[:3] == key[:3]]
    if entry is not None:
        candidates.insert(0, entry)
    return _latest_items(candidates, wanted, time.time() - _SHARED_COMPLETE_TTL_S)


def _shared_claim(key) -> bool | None:
    """True si este proceso reclama el cálculo, False si otro worker ya
    calcula, None sin Redis (se calcula como antes, solo local)."""
    client = _redis()
    if client is None:
        return None
    try:
        return bool(client.set(
            f"{_shared_key(key)}:inflight", "1", nx=True, ex=_SHARED_INFLIGHT_TTL_S,
        ))
    except Exception:  # noqa: BLE001 - caché compartida fail-open
        redis_down(_redis_state)
        return None


def _shared_release(key) -> None:
    client = _redis()
    if client is None:
        return
    try:
        client.delete(f"{_shared_key(key)}:inflight")
    except Exception:  # noqa: BLE001 - el marcador caduca solo
        redis_down(_redis_state)


def _batch_session():
    """Sesión propia para el cálculo de fondo (costura para tests)."""
    return SessionLocal()


def _batch_spawn(target) -> None:
    threading.Thread(
        target=target, daemon=True, name="recommendations-batch-refresh",
    ).start()


def _compute_batch(db, wanted, language) -> dict:
    companies = list(db.scalars(select(Company).where(Company.ticker.in_(wanted))).all())
    return {
        ticker: recommendation.to_dict()
        for ticker, recommendation in recommend_for_companies(
            db, companies, language=language
        ).items()
    }


def _chunks(wanted: list) -> list:
    """Trozos del lote: el primero corto para un parcial útil rápido."""
    if len(wanted) <= _BATCH_FIRST_CHUNK:
        return [wanted] if wanted else []
    out = [wanted[:_BATCH_FIRST_CHUNK]]
    rest = wanted[_BATCH_FIRST_CHUNK:]
    out.extend(rest[i:i + _BATCH_CHUNK] for i in range(0, len(rest), _BATCH_CHUNK))
    return out


def _store_batch(key, items, stamps, *, complete: bool) -> None:
    published_at = max(time.time(), max(stamps.values(), default=0.0))
    entry = _BatchEntry(published_at, items, stamps, complete)
    with _batch_guard:
        if len(_batch_cache) > 32 and key not in _batch_cache:
            _batch_cache.clear()
            _batch_retry_after.clear()
        _batch_cache[key] = entry
        if complete:
            _batch_retry_after.pop(key, None)
    _shared_write(key, entry)


def _compute_batch_background(key, tenant_id, wanted, language, event, *, publish_partial: bool, seed=None) -> None:
    """Muestra las filas antiguas mientras vuelve a calcular solo las vencidas o ausentes."""
    started = time.monotonic()
    try:
        entry = _best_entry(key)
        candidates = [candidate for candidate in (entry, seed) if candidate is not None]
        now = time.time()
        fallback, fallback_stamps = _latest_items(candidates, wanted, now - _SHARED_COMPLETE_TTL_S)
        items, stamps = _latest_items(candidates, wanted, float("-inf"))
        # Misma frontera que la respuesta: una fila de exactamente el TTL
        # ya ha vencido, no se debe republicar ni aplazar su recálculo.
        for ticker in list(stamps):
            if stamps[ticker] + _BATCH_TTL_S <= now:
                del stamps[ticker], items[ticker]
        remaining = [ticker for ticker in wanted if ticker not in items]
        if remaining:
            with _batch_session() as session:
                session.info["tenant_id"] = tenant_id
                for chunk in _chunks(remaining):
                    computed = _compute_batch(session, chunk, language)
                    calculated_at = time.time()
                    for ticker in chunk:
                        fallback.pop(ticker, None)
                        fallback_stamps.pop(ticker, None)
                        if ticker in computed:
                            items[ticker] = computed[ticker]
                            stamps[ticker] = calculated_at
                    if publish_partial and len(items) < len(wanted):
                        _store_batch(key, {**fallback, **items}, {**fallback_stamps, **stamps}, complete=False)
        _store_batch(key, items, stamps, complete=True)
        logger.info(
            "recommendations batch computed in %.2fs (%d tickers)",
            time.monotonic() - started, len(wanted),
        )
    except BaseException:
        logger.warning("recommendations batch compute failed; serving dated copy", exc_info=True)
        with _batch_guard:
            _batch_retry_after[key] = time.monotonic() + _BATCH_RETRY_S
    finally:
        _shared_release(key)
        with _batch_guard:
            if _batch_inflight.get(key) is event:
                _batch_inflight.pop(key, None)
        event.set()


def _batch_response(items, computed_at_ts, wanted, *, stale: bool, pending: bool = False,
                    unavailable: bool = False) -> dict:
    return {
        "items": items,
        "as_of": datetime.fromtimestamp(computed_at_ts, tz=UTC).isoformat(),
        "stale": stale,
        # pending: hay un cálculo en fondo; partial: items es un avance
        # útil pero incompleto. computed/total sitúan el avance sin que
        # la vista tenga que adivinarlo contando ausentes.
        "pending": pending,
        "partial": pending and len(items) > 0,
        "computed": len(items),
        "total": len(wanted),
        "unavailable": unavailable,
    }


def _spawn_batch(key, tenant_id, wanted, language, *, publish_partial: bool, seed=None) -> bool:
    """Arranca el cálculo de fondo si no hay uno; False si no se pudo."""
    with _batch_guard:
        if key in _batch_inflight:
            return True
        if time.monotonic() < _batch_retry_after.get(key, 0.0):
            return False
    # Otro worker ya calcula este lote: pending sin duplicar el cálculo
    # (duplicarlo en los dos procesos era la mitad del frío percibido).
    if _shared_claim(key) is False:
        return True
    with _batch_guard:
        if key in _batch_inflight:
            return True
        event = threading.Event()
        _batch_inflight[key] = event
    try:
        _batch_spawn(lambda: _compute_batch_background(
            key, tenant_id, wanted, language, event,
            publish_partial=publish_partial, seed=seed,
        ))
    except BaseException:
        _shared_release(key)
        logger.warning("recommendations batch spawn failed", exc_info=True)
        with _batch_guard:
            if _batch_inflight.get(key) is event:
                _batch_inflight.pop(key, None)
            _batch_retry_after[key] = time.monotonic() + _BATCH_RETRY_S
        event.set()
        return False
    return True


def _recommendations_batch(db, wanted, language) -> dict:
    tenant_id = db.info.get("tenant_id") if hasattr(db, "info") else None
    if tenant_id is None:
        items = _compute_batch(db, wanted, language)
        return _batch_response(items, time.time(), wanted, stale=False)
    # El orden pedido no cambia el lote: la clave es el conjunto. El
    # orden sí manda en qué trozo parcial llega primero (cartera antes).
    key = (db.get_bind(), tenant_id, language, tuple(sorted(wanted)))
    entry = _best_entry(key)
    with _batch_guard:
        inflight = key in _batch_inflight
    now = time.time()
    if entry is not None and entry.complete:
        stale = entry.oldest + _BATCH_TTL_S <= now
        if stale:
            _spawn_batch(key, tenant_id, wanted, language, publish_partial=False)
        return _batch_response(entry.items, entry.oldest, wanted, stale=stale)
    # El parcial conserva la edad de la fila más antigua que realmente se sirve.
    items, stamps = _salvaged_items(key, wanted, entry)
    seed = _BatchEntry(now, items, stamps, False)
    started = inflight or _spawn_batch(
        key, tenant_id, wanted, language, publish_partial=True, seed=seed,
    )
    return _batch_response(
        items, seed.oldest, wanted, stale=True, pending=started, unavailable=not started and not items,
    )


class RecommendationHorizonSummary(BaseModel):
    samples: int
    distinct_companies: int
    few_samples: bool
    median_realized_return: float | None
    excess_samples: int
    excess_distinct_companies: int
    median_excess_return: float | None
    beat_benchmark_rate: float | None
    beat_benchmark_rate_ci95: list[float] | None
    negative_rate: float | None
    negative_rate_ci95: list[float] | None


class RecommendationHistoryResponse(BaseModel):
    status: str  # ready | pending | no_data
    snapshots: int
    first_snapshot_date: str | None
    last_snapshot_date: str | None
    first_maturity_date: str | None
    benchmark_ticker: str
    engine_versions: list[str]
    min_samples: int
    by_verdict: dict[str, dict[str, RecommendationHorizonSummary]]
    by_score_bucket: dict[str, dict[str, RecommendationHorizonSummary]]
    note: str


# Antes de /{ticker}: «history» no debe leerse como un ticker.
@router.get("/history", response_model=RecommendationHistoryResponse)
def recommendations_history(db: Session = Depends(get_db)) -> dict:
    """Qué pasó después de cada veredicto/score, a 3M/6M/12M vs SPY.

    Solo muestras vencidas ya puntuadas por el actor diario; sin horizontes
    vencidos el estado es ``pending`` con la primera fecha de vencimiento,
    nunca una cifra inventada.
    """
    return recommendation_history(db)


@router.get("/{ticker}")
def recommendation(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Recomendación explicada de un ticker, con sus fuentes y sus huecos."""
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return recommend_for_company(db, company, language=current_language()).to_dict()


@router.get("")
def recommendations(
    tickers: str = Query(..., max_length=1500, description="CSV de tickers, máximo 60"),
    db: Session = Depends(get_db),
) -> dict:
    """Recomendaciones por lotes; sin recálculos ni escrituras.

    El lote comparte las lecturas comunes (cartera, catalizadores, DCA,
    valor justo y RAG en ``search_many``): en serie por ticker el universo
    real tardaba 10,8-47,9 s en producción (2026-12-13). En frío no
    bloquea: responde ``pending`` al instante, calcula en fondo por
    trozos y sirve parciales fechados hasta completar (ver arriba).
    """
    wanted = list(dict.fromkeys(t.strip().upper() for t in tickers.split(",") if t.strip()))[:60]
    return _recommendations_batch(db, wanted, current_language())
