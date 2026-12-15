"""Libro de decisiones: «qué dijimos y qué pasó» a 30/90/365 días.

Solo lectura: el alta y la evaluación las hace el actor diario
``refresh_decision_ledger``; este GET nunca escribe. Acotado al tenant.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.decision_ledger_service import decision_ledger

router = APIRouter()


class DecisionLedgerSummaryOut(BaseModel):
    samples: int
    distinct_companies: int
    median_realized_return: float | None = None
    excess_samples: int
    median_excess_return: float | None = None
    directional_samples: int
    directional_hit_rate: float | None = None


class DecisionLedgerEntryOut(BaseModel):
    id: int
    ticker: str
    decision_type: Literal["thesis", "recommendation", "expert"]
    source_status: str
    decision_date: str
    stance: str
    conviction: float | None = None
    conviction_basis: str
    declared_horizon_days: int | None = None
    thesis_summary: str
    dissent: str
    invalidation: list[str]
    citations: list[dict[str, Any]]
    price_at_decision: float | None = None
    price_currency: str | None = None
    price_as_of: str | None = None
    benchmark_ticker: str
    benchmark_price_at_decision: float | None = None
    evaluations: list[dict[str, Any]]
    outcome: str


class PendingHorizonOut(BaseModel):
    days: int
    target_date: str
    status: Literal["pending"] = "pending"


class PendingSampleOut(BaseModel):
    ticker: str
    decision_type: str
    decision_date: str
    stance: str
    registered: bool = True
    horizons: list[PendingHorizonOut]


class HorizonCountsOut(BaseModel):
    total: int
    verified: int
    pending: int
    unverifiable: int


class DecisionLedgerOut(BaseModel):
    status: Literal["ready", "pending", "no_data"]
    entries_total: int
    pending_total: int = 0
    pending_sample: list[PendingSampleOut] = []
    horizon_counts: dict[str, HorizonCountsOut] = {}
    counts_by_type: dict[str, int]
    benchmark_ticker: str
    horizon_days: list[int]
    first_decision_date: str | None = None
    first_maturity_date: str | None = None
    summary: dict[str, dict[str, DecisionLedgerSummaryOut]]
    biases: list[str]
    entries: list[DecisionLedgerEntryOut]


@router.get("/decision-ledger", response_model=DecisionLedgerOut)
def get_decision_ledger(
    limit: int = Query(50, ge=1, le=200),
    decision_type: Literal["thesis", "recommendation", "expert"] | None = None,
    db: Session = Depends(get_db),
) -> dict:
    """Decisiones congeladas con su resultado y los sesgos declarados."""
    return decision_ledger(db, limit=limit, decision_type=decision_type)
