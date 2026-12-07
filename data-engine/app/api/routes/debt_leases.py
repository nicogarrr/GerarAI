"""Deuda neta con y sin arrendamientos operativos (solo lectura)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.company_resolver import resolve_company
from app.services.debt_leases_service import build_debt_leases

router = APIRouter()


@router.get("/{ticker}/debt-leases")
def company_debt_leases(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return build_debt_leases(db, company)
