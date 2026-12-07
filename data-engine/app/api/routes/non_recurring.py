"""Partidas no recurrentes etiquetadas por el emisor (solo lectura)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.company_resolver import resolve_company
from app.services.non_recurring_service import build_non_recurring

router = APIRouter()


@router.get("/{ticker}/non-recurring")
def company_non_recurring(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return build_non_recurring(db, company)
