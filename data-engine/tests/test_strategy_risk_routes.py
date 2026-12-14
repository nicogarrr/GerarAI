"""Tests P4: cableado API de Monte Carlo, presupuesto de riesgo y
ejecución sintética. Llamada directa a las funciones (db sin uso: son
POST de lectura sobre entradas declaradas por el cliente)."""

import json

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.routes.strategy_risk import (
    MAX_POSITIONS,
    MAX_RETURNS,
    MonteCarloRequest,
    PaperExecutionRequest,
    RiskBudgetRequest,
    montecarlo,
    paper_execution,
    risk_budget,
)


def _returns(n=252):
    # Serie determinista con volatilidad real, sin aleatoriedad en el test.
    return [0.001 if i % 2 else -0.0005 for i in range(n)]


def test_montecarlo_disponible_determinista_y_etiquetado():
    body = MonteCarloRequest(returns=_returns(), seed=42, paths=1000)
    out = montecarlo(body, db=None)
    assert out["status"] == "disponible"
    assert out["seed"] == 42
    assert "declaradas por el cliente" in out["confianza_entradas"]
    assert montecarlo(body, db=None)["terminal_percentiles"] == out["terminal_percentiles"]
    json.dumps(out, allow_nan=False)


def test_montecarlo_serie_corta_es_sin_datos_no_cero():
    out = montecarlo(MonteCarloRequest(returns=_returns(10), seed=1), db=None)
    assert out["status"] == "sin datos"
    assert out["reason"]


def test_montecarlo_limites_de_peticion():
    with pytest.raises(ValidationError):
        MonteCarloRequest(returns=_returns(MAX_RETURNS + 1), seed=1)
    with pytest.raises(ValidationError):
        MonteCarloRequest(returns=_returns(), seed=1, drift="optimista")
    with pytest.raises(ValidationError):
        MonteCarloRequest(returns=_returns(), seed=1, campo_extra=1)
    # paths x horizonte por encima del tope del motor: 422, no 500.
    with pytest.raises(HTTPException) as exc:
        montecarlo(
            MonteCarloRequest(returns=_returns(), seed=1, paths=50_000, horizon_days=6_300),
            db=None,
        )
    assert exc.value.status_code == 422


def test_risk_budget_reparte_y_excluye_sin_volatilidad():
    body = RiskBudgetRequest(positions=[
        {"id": "A", "volatility": 0.20},
        {"id": "B", "volatility": 0.10},
        {"id": "C", "volatility": None},
    ])
    out = risk_budget(body, db=None)
    assert out["status"] == "disponible"
    assert [e["id"] for e in out["excluded"]] == ["C"]
    weights = out["weights"]
    assert abs(sum(weights.values()) - 1.0) < 1e-6
    # Menor volatilidad, mayor peso a igual presupuesto (correlación 0 declarada).
    assert weights["B"] > weights["A"]
    json.dumps(out, allow_nan=False)


def test_risk_budget_duplicados_y_topes():
    with pytest.raises(HTTPException) as exc:
        risk_budget(RiskBudgetRequest(positions=[
            {"id": "A", "volatility": 0.2},
            {"id": "A", "volatility": 0.3},
        ]), db=None)
    assert exc.value.status_code == 422
    with pytest.raises(ValidationError):
        RiskBudgetRequest(positions=[
            {"id": str(i), "volatility": 0.2} for i in range(MAX_POSITIONS + 1)
        ])


def _paper_body(**over):
    base = {
        "instrument": {
            "symbol": "EXAMPLE", "exchange": "XNYS",
            "currency": "USD", "tick_size": "0.01",
        },
        "order": {
            "side": "buy", "shares": 4,
            "submitted_at": "2026-11-27T15:59:58+00:00",
        },
        "snapshot": {
            "observed_at": "2026-11-27T15:59:59+00:00",
            "available_at": "2026-11-27T16:00:00+00:00",
            "evidence": "synthetic", "trading_state": "active",
            "source": "offline fixture",
            "bid": "99.98", "ask": "100.02", "bid_size": 100, "ask_size": 20,
        },
        "at": "2026-11-27T16:00:00+00:00",
        "assumptions": {
            "commission_flat": "1.25", "commission_bps": "5",
            "slippage_bps": "1", "max_depth_fraction": "0.5",
            "max_quote_age_seconds": 5,
        },
    }
    base.update(over)
    return PaperExecutionRequest(**base)


def test_paper_execution_rellena_con_decimales_como_string():
    out = paper_execution(_paper_body(), db=None)
    assert out["status"] == "filled"
    assert out["remaining"] == 0
    # Mismo escenario que test_paper_execution: ask + slippage redondeado.
    assert out["fill"]["price"] == "100.04"
    assert out["fill"]["cash_delta"] == "-401.61008"
    assert out["fill"]["evidence"] == "synthetic"
    json.dumps(out, allow_nan=False)


def test_paper_execution_sin_snapshot_y_evidencia_no_sintetica():
    out = paper_execution(_paper_body(snapshot=None), db=None)
    assert out["status"] == "unfilled"
    assert out["reason"] == "no_quote"
    assert out["fill"] is None
    body = _paper_body()
    raw = body.model_dump()
    raw["snapshot"]["evidence"] = "live"
    with pytest.raises(ValidationError):
        PaperExecutionRequest(**raw)
