"""Margenes anuales y cambio en puntos (solo lectura)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.company_resolver import resolve_company
from app.services.margin_trend_service import build_margin_trend

router = APIRouter()


@router.get("/{ticker}/margin-trend")
def company_margin_trend(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return build_margin_trend(db, company)
