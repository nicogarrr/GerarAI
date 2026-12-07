"""Frescura de afirmaciones vivas de una empresa (solo lectura)."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.claim_freshness_service import DEFAULT_MONTHS, build_claim_freshness
from app.services.company_resolver import resolve_company

router = APIRouter()


@router.get("/{ticker}/claim-freshness")
def company_claim_freshness(
    ticker: str, months: int = Query(DEFAULT_MONTHS, ge=1, le=60), db: Session = Depends(get_db)
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return build_claim_freshness(db, company, months)
