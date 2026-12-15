"""Recomendaciones de inversión explicadas (investigación, no asesoramiento).

Solo lectura: el motor puntúa con los datos persistidos y no persiste la
recomendación ni ejecuta órdenes. Cada respuesta lleva el aviso
«Not financial advice» y, por cada dato, su fuente; lo que falta sale como
``SIN_DATOS``.

La foto diaria permanente de la señal (validación histórica) la toma el
actor ``refresh_recommendation_history``, nunca este GET; aquí solo se lee
su agregado en ``/history``.
"""

import logging
import threading
import time
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.i18n import current_language
from app.models import Company
from app.services.company_resolver import resolve_company
from app.services.recommendation_engine import recommend_for_companies, recommend_for_company
from app.services.recommendation_history_service import recommendation_history

router = APIRouter()
logger = logging.getLogger(__name__)

# --- Lote cacheado SWR fechado -------------------------------------------
# El lote (cartera+watchlist, hasta 60) tardaba 10,8-47,9 s en producción
# y la pantalla corta a los 8 s sin reintento: en frío casi siempre caía
# a la copia local fechada o al aviso de no disponible. Ahora el lote se
# calcula una vez por (tenant, idioma, conjunto de tickers):
# - Fresco 120 s: se sirve de memoria.
# - Vencido con copia: se sirve AL INSTANTE fechada (as_of + stale=True)
#   y un único hilo de fondo refresca con sesión propia; ninguna request
#   en caliente espera al motor entero.
# - Frío sin copia: singleflight bloqueante; los concurrentes del mismo
#   lote comparten cálculo y sueltan su conexión del pool mientras
#   esperan (rollback en un GET), sin presión sobre el pool.
# - Fallo de refresco: se conserva la copia fechada y se reintenta tras
#   30 s; nunca se inventa un ranking vacío.
# Sin tenant no se cachea (dev/tests sin identidad mezclarían alcances:
# la recomendación depende de cartera/DCA del tenant).
_BATCH_TTL_S = 120.0
_BATCH_RETRY_S = 30.0
# Entrada: (computed_at_ts, items)
_batch_cache: dict = {}
_batch_inflight: dict = {}
_batch_retry_after: dict = {}
_batch_guard = threading.Lock()


def _batch_session():
    """Sesión propia para el refresco de fondo (costura para tests)."""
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


def _store_batch(key, items) -> float:
    computed_at = time.time()
    with _batch_guard:
        if len(_batch_cache) > 32 and key not in _batch_cache:
            _batch_cache.clear()
            _batch_retry_after.clear()
        _batch_cache[key] = (computed_at, items)
        _batch_retry_after.pop(key, None)
    return computed_at


def _refresh_batch_background(key, tenant_id, wanted, language, event) -> None:
    started = time.monotonic()
    try:
        with _batch_session() as session:
            session.info["tenant_id"] = tenant_id
            items = _compute_batch(session, wanted, language)
        _store_batch(key, items)
        logger.info(
            "recommendations batch refreshed in %.2fs (%d tickers)",
            time.monotonic() - started, len(wanted),
        )
    except BaseException:
        logger.warning("recommendations batch refresh failed; serving dated copy", exc_info=True)
        with _batch_guard:
            _batch_retry_after[key] = time.monotonic() + _BATCH_RETRY_S
    finally:
        with _batch_guard:
            if _batch_inflight.get(key) is event:
                _batch_inflight.pop(key, None)
        event.set()


def _batch_response(items, computed_at_ts, *, stale: bool) -> dict:
    return {
        "items": items,
        "as_of": datetime.fromtimestamp(computed_at_ts, tz=UTC).isoformat(),
        "stale": stale,
    }


def _recommendations_batch(db, wanted, language) -> dict:
    tenant_id = db.info.get("tenant_id") if hasattr(db, "info") else None
    if tenant_id is None:
        items = _compute_batch(db, wanted, language)
        return _batch_response(items, time.time(), stale=False)
    # El orden pedido no cambia el lote: la clave es el conjunto.
    key = (db.get_bind(), tenant_id, language, tuple(sorted(wanted)))
    while True:
        pending_refresh = None
        with _batch_guard:
            entry = _batch_cache.get(key)
            if entry is not None and entry[0] + _BATCH_TTL_S > time.time():
                return _batch_response(entry[1], entry[0], stale=False)
            event = _batch_inflight.get(key)
            if entry is not None:
                if event is None and time.monotonic() >= _batch_retry_after.get(key, 0.0):
                    event = threading.Event()
                    _batch_inflight[key] = event
                    pending_refresh = event
                stale_entry = entry
        if pending_refresh is not None:
            try:
                _batch_spawn(lambda: _refresh_batch_background(
                    key, tenant_id, wanted, language, pending_refresh,
                ))
            except BaseException:
                logger.warning("recommendations batch refresh spawn failed", exc_info=True)
                with _batch_guard:
                    if _batch_inflight.get(key) is pending_refresh:
                        _batch_inflight.pop(key, None)
                    _batch_retry_after[key] = time.monotonic() + _BATCH_RETRY_S
                pending_refresh.set()
        if entry is not None:
            return _batch_response(stale_entry[1], stale_entry[0], stale=True)
        with _batch_guard:
            entry = _batch_cache.get(key)
            if entry is not None:
                continue
            event = _batch_inflight.get(key)
            if event is None:
                event = threading.Event()
                _batch_inflight[key] = event
                leader = True
            else:
                leader = False
        if not leader:
            # Esperar sin retener conexión del pool.
            db.rollback()
            event.wait()
            continue
        try:
            items = _compute_batch(db, wanted, language)
        except BaseException:
            with _batch_guard:
                if _batch_inflight.get(key) is event:
                    _batch_inflight.pop(key, None)
                _batch_retry_after[key] = time.monotonic() + _BATCH_RETRY_S
            event.set()
            raise
        computed_at = _store_batch(key, items)
        with _batch_guard:
            if _batch_inflight.get(key) is event:
                _batch_inflight.pop(key, None)
        event.set()
        return _batch_response(items, computed_at, stale=False)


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
    real tardaba 10,8-47,9 s en producción (2026-12-13).
    """
    wanted = list(dict.fromkeys(t.strip().upper() for t in tickers.split(",") if t.strip()))[:60]
    return _recommendations_batch(db, wanted, current_language())
