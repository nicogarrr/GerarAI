"""Endpoints P4 de estrategia/riesgo: cableado de los motores offline.

Monte Carlo de patrimonio (#8698), dimensionamiento por presupuesto de
riesgo (#8706) y ejecución sintética (#8705) existían como módulos puros
sin API. Aquí se exponen como POST de lectura: no escriben nada, no leen
la cartera del tenant y no inventan datos — las entradas las aporta el
cliente y se etiquetan como declaradas por el cliente, igual que la
cohorte demo de sim-vs-real. La sesión (get_db) sigue siendo obligatoria:
sin tenant autenticado no hay cálculo.

Dominio: los motores ya son fail-closed (``sin datos`` con motivo o
ValueError fuera de dominio); aquí solo se acota el tamaño de la petición
y se traduce ValueError a 422. Nada de esto es una recomendación
personalizada: los avisos de cada motor viajan en la respuesta.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.equity_montecarlo import simulate_equity
from app.services.paper_execution import (
    Assumptions,
    Instrument,
    StockOrder,
    SyntheticBookSnapshot,
    simulate_stock_execution,
)
from app.services.risk_budget_sizing import SizingInput, size_positions

router = APIRouter()

MAX_RETURNS = 5_040  # 20 años de sesiones: serie diaria suficiente y acotada
MAX_POSITIONS = 50
CLIENT_DECLARED = "entradas declaradas por el cliente, no verificadas por el servidor"


class MonteCarloRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    returns: list[float] = Field(min_length=1, max_length=MAX_RETURNS)
    seed: int = Field(ge=0, le=2**32 - 1)
    horizon_days: int = Field(default=252, ge=1, le=25 * 252)
    paths: int = Field(default=10_000, ge=100, le=50_000)
    drift: Literal["zero", "historical", "rf"] = "zero"
    rf_annual: float = Field(default=0.0, ge=-0.5, le=1.0, allow_inf_nan=False)
    contribution_amount: float = Field(default=0.0, ge=0.0, le=1e12, allow_inf_nan=False)
    contribution_every: int = Field(default=21, ge=1, le=25 * 252)
    goal_multiple: float | None = Field(default=None, gt=0.0, le=1e6, allow_inf_nan=False)
    bust_drawdown: float | None = Field(default=None, gt=-1.0, le=0.0, allow_inf_nan=False)


@router.post("/montecarlo")
def montecarlo(body: MonteCarloRequest, db: Session = Depends(get_db)) -> dict:
    try:
        out = simulate_equity(
            body.returns,
            horizon_days=body.horizon_days,
            paths=body.paths,
            seed=body.seed,
            drift=body.drift,
            rf_annual=body.rf_annual,
            contribution_amount=body.contribution_amount,
            contribution_every=body.contribution_every,
            goal_multiple=body.goal_multiple,
            bust_drawdown=body.bust_drawdown,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    out["confianza_entradas"] = CLIENT_DECLARED
    return out


class SizingPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=40)
    volatility: float | None = Field(default=None, allow_inf_nan=False)
    budget: float | None = Field(default=None, allow_inf_nan=False)


class RiskBudgetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    positions: list[SizingPosition] = Field(min_length=1, max_length=MAX_POSITIONS)
    correlations: list[list[float]] | None = Field(default=None, max_length=MAX_POSITIONS)
    max_weight: float | None = Field(default=None, gt=0.0, le=1.0, allow_inf_nan=False)


@router.post("/risk-budget")
def risk_budget(body: RiskBudgetRequest, db: Session = Depends(get_db)) -> dict:
    if body.correlations is not None and any(
        len(row) > MAX_POSITIONS for row in body.correlations
    ):
        raise HTTPException(status_code=422, detail="matriz de correlaciones demasiado grande")
    try:
        out = size_positions(
            [
                SizingInput(id=p.id, volatility=p.volatility, budget=p.budget)
                for p in body.positions
            ],
            correlations=body.correlations,
            max_weight=body.max_weight,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    out["confianza_entradas"] = CLIENT_DECLARED
    return out


class InstrumentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=20)
    exchange: str = Field(min_length=1, max_length=12)
    currency: str = Field(min_length=3, max_length=3)
    tick_size: Decimal = Field(gt=0)


class OrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    side: Literal["buy", "sell"]
    shares: int = Field(ge=1, le=1_000_000_000)
    submitted_at: datetime
    limit: Decimal | None = Field(default=None, gt=0)


class SnapshotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observed_at: datetime
    available_at: datetime
    # Solo escenario sintético declarado: una cotización real jamás entra
    # por aquí disfrazada (el motor también lo exige).
    evidence: Literal["synthetic"]
    trading_state: Literal["active", "halted", "unknown"]
    source: str = Field(min_length=1, max_length=120)
    bid: Decimal | None = None
    ask: Decimal | None = None
    bid_size: int | None = Field(default=None, ge=0)
    ask_size: int | None = Field(default=None, ge=0)


class AssumptionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    commission_flat: Decimal = Field(ge=0)
    commission_bps: Decimal = Field(ge=0, le=1000)
    slippage_bps: Decimal = Field(ge=0, le=1000)
    max_depth_fraction: Decimal = Field(gt=0, le=1)
    max_quote_age_seconds: float = Field(gt=0.0, le=60.0, allow_inf_nan=False)


class PaperExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instrument: InstrumentIn
    order: OrderIn
    snapshot: SnapshotIn | None = None
    at: datetime
    assumptions: AssumptionsIn


@router.post("/paper-execution")
def paper_execution(body: PaperExecutionRequest, db: Session = Depends(get_db)) -> dict:
    instrument = Instrument(
        symbol=body.instrument.symbol,
        exchange=body.instrument.exchange,
        currency=body.instrument.currency,
        tick_size=body.instrument.tick_size,
    )
    order = StockOrder(
        instrument=instrument,
        side=body.order.side,
        shares=body.order.shares,
        submitted_at=body.order.submitted_at,
        limit=body.order.limit,
    )
    snapshot = None
    if body.snapshot is not None:
        s = body.snapshot
        snapshot = SyntheticBookSnapshot(
            instrument=instrument,
            observed_at=s.observed_at,
            available_at=s.available_at,
            evidence=s.evidence,
            trading_state=s.trading_state,
            source=s.source,
            bid=s.bid,
            ask=s.ask,
            bid_size=s.bid_size,
            ask_size=s.ask_size,
        )
    a = body.assumptions
    attempt = simulate_stock_execution(
        order,
        snapshot,
        at=body.at,
        assumptions=Assumptions(
            commission_flat=a.commission_flat,
            commission_bps=a.commission_bps,
            slippage_bps=a.slippage_bps,
            max_depth_fraction=a.max_depth_fraction,
            max_quote_age=timedelta(seconds=a.max_quote_age_seconds),
        ),
    )
    out: dict = {
        "status": attempt.status,
        "remaining": attempt.remaining,
        "reason": attempt.reason,
        "fill": None,
        "confianza_entradas": CLIENT_DECLARED,
        "warnings": [
            "Ejecución sintética de un solo intento sobre un escenario "
            "declarado: no es una orden, no toca ninguna cuenta y no "
            "reproduce un libro real.",
        ],
    }
    if attempt.fill is not None:
        f = attempt.fill
        # Decimales como string: el JSON no debe redondear dinero.
        out["fill"] = {
            "side": f.side,
            "shares": f.shares,
            "price": str(f.price),
            "currency": f.currency,
            "gross_notional": str(f.gross_notional),
            "commission": str(f.commission),
            "cash_delta": str(f.cash_delta),
            "spread_per_share": str(f.spread_per_share),
            "half_spread_cost": str(f.half_spread_cost),
            "slippage_cost": str(f.slippage_cost),
            "observed_at": f.observed_at.isoformat(),
            "available_at": f.available_at.isoformat(),
            "simulated_at": f.simulated_at.isoformat(),
            "evidence": f.evidence,
            "source": f.source,
            "model": f.model,
        }
    return out
