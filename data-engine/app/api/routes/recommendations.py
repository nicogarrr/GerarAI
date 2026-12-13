"""Recomendaciones de inversión explicadas (investigación, no asesoramiento).

Solo lectura: el motor puntúa con los datos persistidos y no persiste la
recomendación ni ejecuta órdenes. Cada respuesta lleva el aviso
«Not financial advice» y, por cada dato, su fuente; lo que falta sale como
``SIN_DATOS``.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.i18n import current_language
from app.models import Company
from app.services.company_resolver import resolve_company
from app.services.recommendation_engine import recommend_for_companies, recommend_for_company

router = APIRouter()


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
