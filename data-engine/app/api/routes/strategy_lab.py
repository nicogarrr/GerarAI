"""Laboratorio de estrategias: calidad de datos (solo lectura)."""
from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.core.ui_errors import ui_error
from app.services.strategy_lab_data_quality import ticker_report, universe_report

router = APIRouter()


@router.get("/data-quality")
async def data_quality(db: Session = Depends(get_db)) -> dict:
    return await run_in_threadpool(universe_report, db)


@router.get("/data-quality/{ticker}")
async def data_quality_ticker(ticker: str = Path(min_length=1, max_length=20), db: Session = Depends(get_db)) -> dict:
    report = await run_in_threadpool(ticker_report, db, ticker)
    if report is None:
        raise HTTPException(status_code=404, detail=ui_error(404, "company_not_registered").detail)
    return report
