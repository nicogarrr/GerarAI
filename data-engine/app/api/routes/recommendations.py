"""Recomendaciones de inversión explicadas (investigación, no asesoramiento).

Solo lectura: el motor puntúa con los datos persistidos y no persiste la
recomendación ni ejecuta órdenes. Cada respuesta lleva el aviso
«Not financial advice» y, por cada dato, su fuente; lo que falta sale como
``SIN_DATOS``.

La foto diaria permanente de la señal (validación histórica) la toma el
actor ``refresh_recommendation_history``, nunca este GET; aquí solo se lee
su agregado en ``/history``.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.i18n import current_language
from app.models import Company
from app.services.company_resolver import resolve_company
from app.services.recommendation_engine import recommend_for_companies, recommend_for_company
from app.services.recommendation_history_service import recommendation_history

router = APIRouter()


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
    companies = list(db.scalars(select(Company).where(Company.ticker.in_(wanted))).all())
    language = current_language()
    return {
        "items": {
            ticker: recommendation.to_dict()
            for ticker, recommendation in recommend_for_companies(
                db, companies, language=language
            ).items()
        }
    }
