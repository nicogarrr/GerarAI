"""POST /api/options/monte-carlo: valorador Monte Carlo educativo (sin red, sin LLM)."""
from __future__ import annotations

from typing import Literal, Self

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.options_education import Inputs, european_price
from app.services.options_mc import (
    MAX_PATHS,
    MAX_STEPS,
    MCResult,
    mc_asian,
    mc_barrier,
    mc_european,
)

router = APIRouter()

DISCLAIMER = (
    "Valoracion educativa por simulacion Monte Carlo: no es un precio de mercado ni una "
    "recomendacion. Modelo GBM neutral al riesgo con volatilidad constante; el resultado "
    "tiene error estadistico (intervalo de confianza al 95 %)."
)


def _num(**kw):
    return Field(strict=True, allow_inf_nan=False, **kw)


class MonteCarloRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    style: Literal["european", "asian", "barrier"]
    kind: Literal["call", "put"]
    spot: float = _num(gt=0, le=1e7)
    strike: float = _num(gt=0, le=1e7)
    years: float = _num(ge=0, le=30)
    rate: float = _num(ge=-0.5, le=1)
    dividend_yield: float = _num(default=0.0, ge=0, le=1)
    volatility: float = _num(ge=0, le=5)
    paths: int = Field(default=20_000, strict=True, ge=2, le=MAX_PATHS)
    steps: int = Field(default=52, strict=True, ge=1, le=MAX_STEPS)
    seed: int = Field(default=12345, strict=True, ge=0, le=2**32 - 1)
    antithetic: bool = True
    barrier: float | None = _num(default=None, gt=0, le=1e9)
    barrier_type: Literal["up", "down"] | None = None
    knock: Literal["in", "out"] | None = None

    @model_validator(mode="after")
    def _barrier_fields(self) -> Self:
        given = (self.barrier, self.barrier_type, self.knock)
        if self.style == "barrier" and any(v is None for v in given):
            raise ValueError("barrier, barrier_type and knock are required for style=barrier")
        if self.style != "barrier" and any(v is not None for v in given):
            raise ValueError("barrier fields are only valid for style=barrier")
        return self


class MonteCarloResponse(BaseModel):
    style: str
    price: float
    std_error: float
    ci_low: float
    ci_high: float
    paths: int
    seed: int
    bs_price: float | None
    bs_inside_ci: bool | None
    disclaimer: str
    notice: str


@router.post("/monte-carlo", response_model=MonteCarloResponse)
def monte_carlo(req: MonteCarloRequest) -> dict:
    try:
        x = Inputs(req.spot, req.strike, req.years, req.rate, req.dividend_yield,
                   req.volatility, req.kind)
        common = {"paths": req.paths, "seed": req.seed, "antithetic": req.antithetic}
        if req.style == "european":
            res: MCResult = mc_european(x, **common)
        elif req.style == "asian":
            res = mc_asian(x, steps=req.steps, **common)
        else:
            res = mc_barrier(x, barrier=req.barrier, barrier_type=req.barrier_type,
                             knock=req.knock, steps=req.steps, **common)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    bs = european_price(x) if req.style == "european" else None
    return {
        "style": req.style, "price": res.price, "std_error": res.std_error,
        "ci_low": res.ci_low, "ci_high": res.ci_high, "paths": res.paths, "seed": res.seed,
        "bs_price": bs,
        "bs_inside_ci": None if bs is None else res.ci_low <= bs <= res.ci_high,
        "disclaimer": DISCLAIMER, "notice": res.notice,
    }
