"""CRUD de argumentos bull/bear con estado, fuente fechada y proxima revision."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.company_resolver import resolve_company
from app.services.thesis_argument_service import (
    ArgumentValidationError,
    create_argument,
    delete_argument,
    list_arguments,
    update_argument,
)

router = APIRouter()


class ArgumentIn(BaseModel):
    side: Literal["bull", "bear"]
    argument: str = Field(min_length=1, max_length=2000)
    test_metric: str | None = Field(default=None, max_length=1000)
    status: Literal["holding", "weakening", "faded", "no_evaluable"] = "no_evaluable"
    source_url: str | None = Field(default=None, max_length=500)
    source_date: date | None = None
    what_to_watch: str | None = Field(default=None, max_length=1000)
    next_check_date: date | None = None


def _today() -> date:
    return datetime.now(UTC).date()


def _company(db: Session, ticker: str):
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


@router.get("/{ticker}/thesis-arguments")
def get_arguments(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = _company(db, ticker)
    return {"ticker": company.ticker, "arguments": list_arguments(db, company.id, _today())}


@router.post("/{ticker}/thesis-arguments", status_code=201)
def post_argument(ticker: str, body: ArgumentIn, db: Session = Depends(get_db)) -> dict:
    company = _company(db, ticker)
    try:
        return create_argument(db, company.id, body.model_dump(), _today())
    except ArgumentValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/{ticker}/thesis-arguments/{argument_id}")
def put_argument(ticker: str, argument_id: int, body: ArgumentIn, db: Session = Depends(get_db)) -> dict:
    company = _company(db, ticker)
    try:
        out = update_argument(db, company.id, argument_id, body.model_dump(), _today())
    except ArgumentValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if out is None:
        raise HTTPException(status_code=404, detail="Argument not found")
    return out


@router.delete("/{ticker}/thesis-arguments/{argument_id}", status_code=204)
def remove_argument(ticker: str, argument_id: int, db: Session = Depends(get_db)) -> None:
    company = _company(db, ticker)
    if not delete_argument(db, company.id, argument_id):
        raise HTTPException(status_code=404, detail="Argument not found")
