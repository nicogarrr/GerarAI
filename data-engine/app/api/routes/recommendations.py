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
_BATCH_TTL_S = 120.0
_BATCH_RETRY_S = 30.0
_BATCH_FIRST_CHUNK = 10
_BATCH_CHUNK = 25
# Entrada: (computed_at_ts, items, complete)
_batch_cache: dict = {}
_batch_inflight: dict = {}
_batch_retry_after: dict = {}
_batch_guard = threading.Lock()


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


def _store_batch(key, items, *, complete: bool = True) -> float:
    computed_at = time.time()
    with _batch_guard:
        if len(_batch_cache) > 32 and key not in _batch_cache:
            _batch_cache.clear()
            _batch_retry_after.clear()
        _batch_cache[key] = (computed_at, items, complete)
        if complete:
            _batch_retry_after.pop(key, None)
    return computed_at


def _compute_batch_background(key, tenant_id, wanted, language, event, *, publish_partial: bool) -> None:
    """Calcula el lote en fondo publicando parciales si se le pide.

    ``publish_partial`` solo en frío (o reanudando un parcial): refrescar
    una copia completa vencida no la sustituye por un parcial peor, la
    copia fechada sigue sirviéndose hasta que el refresco completa.
    Lo ya calculado de un parcial anterior no se repite.
    """
    started = time.monotonic()
    try:
        with _batch_guard:
            entry = _batch_cache.get(key)
        items = dict(entry[1]) if publish_partial and entry is not None and not entry[2] else {}
        remaining = [ticker for ticker in wanted if ticker not in items]
        with _batch_session() as session:
            session.info["tenant_id"] = tenant_id
            for chunk in _chunks(remaining):
                items.update(_compute_batch(session, chunk, language))
                if publish_partial and len(items) < len(wanted):
                    _store_batch(key, dict(items), complete=False)
        _store_batch(key, items, complete=True)
        logger.info(
            "recommendations batch computed in %.2fs (%d tickers)",
            time.monotonic() - started, len(wanted),
        )
    except BaseException:
        logger.warning("recommendations batch compute failed; serving dated copy", exc_info=True)
        with _batch_guard:
            _batch_retry_after[key] = time.monotonic() + _BATCH_RETRY_S
    finally:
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


def _spawn_batch(key, tenant_id, wanted, language, *, publish_partial: bool) -> bool:
    """Arranca el cálculo de fondo si no hay uno; False si no se pudo."""
    with _batch_guard:
        if key in _batch_inflight:
            return True
        if time.monotonic() < _batch_retry_after.get(key, 0.0):
            return False
        event = threading.Event()
        _batch_inflight[key] = event
    try:
        _batch_spawn(lambda: _compute_batch_background(
            key, tenant_id, wanted, language, event,
            publish_partial=publish_partial,
        ))
    except BaseException:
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
    with _batch_guard:
        entry = _batch_cache.get(key)
        inflight = key in _batch_inflight
    if entry is not None and entry[2] and entry[0] + _BATCH_TTL_S > time.time():
        return _batch_response(entry[1], entry[0], wanted, stale=False)
    if entry is not None and entry[2]:
        # Copia completa vencida: fechada al instante + refresco en fondo.
        _spawn_batch(key, tenant_id, wanted, language, publish_partial=False)
        return _batch_response(entry[1], entry[0], wanted, stale=True)
    # Frío o parcial: nunca bloquear la primera pasada. Si no hay cálculo
    # en marcha se arranca (o se reanuda el parcial) y se responde ya.
    started = inflight or _spawn_batch(
        key, tenant_id, wanted, language, publish_partial=True,
    )
    if entry is not None:
        return _batch_response(
            entry[1], entry[0], wanted, stale=True, pending=started,
            unavailable=not started,
        )
    return _batch_response(
        {}, time.time(), wanted, stale=True, pending=started,
        unavailable=not started,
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
