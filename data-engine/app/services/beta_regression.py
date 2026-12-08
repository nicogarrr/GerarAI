"""Beta de mercado por regresion propia contra SPY, solo cuando Yahoo no la da.

Veracidad: la beta sale de cierres AJUSTADOS propios (``market_prices.adj_close``)
y de la serie SPY ingerida (``benchmark_prices``), con exactamente 252 retornos
diarios pareados (``paired_beta``: sin relleno, sin cierres sinteticos). Solo
cotizadas de EEUU en USD: contra SPY la beta de una empresa extranjera no es su
beta. Sin adj_close, sin 252 pares exactos o con la ventana vieja: ``None``
(el input sigue ausente, nunca un valor de relleno). El resultado pasa despues
por el mismo gate de plausibilidad (0,2-3,0) que cualquier beta.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BenchmarkPrice, Company, MarketPrice
from app.services.market_regime_quant import paired_beta

BETA_REGRESSION_SESSIONS = 252
BETA_REGRESSION_BENCHMARK = "SPY"
# Ventana que termina mas de 7 dias antes de la fecha de calculo: precio viejo.
BETA_REGRESSION_MAX_STALE_DAYS = 7
BETA_REGRESSION_SOURCE_TYPE = "regression_spy_252d"
# Margen de dias naturales para reunir 252 sesiones (252 sesiones ~ 365 dias).
_LOOKBACK_DAYS = 420


def _is_us_usd(company: Company) -> bool:
    if (company.currency or "").strip().upper() != "USD":
        return False
    country = (getattr(company, "domicile_country", None) or "").strip().upper()
    if not country:
        isin = (getattr(company, "isin", None) or "").strip().upper()
        country = isin[:2] if len(isin) >= 2 and isin[:2].isalpha() else ""
    return country in {"US", "USA", "UNITED STATES"}


def regression_beta(db: Session, company: Company, as_of: date) -> dict | None:
    """Beta 252d contra SPY con su procedencia, o ``None`` si no hay datos honestos."""
    if not _is_us_usd(company):
        return None
    start = as_of - timedelta(days=_LOOKBACK_DAYS)
    asset = {
        row.date: float(row.adj_close)
        for row in db.execute(
            select(MarketPrice.date, MarketPrice.adj_close).where(
                MarketPrice.company_id == company.id,
                MarketPrice.date >= start,
                MarketPrice.date <= as_of,
                MarketPrice.adj_close.is_not(None),
                MarketPrice.adj_close > 0,
            )
        )
    }
    benchmark = {
        row.date: float(row.adj_close)
        for row in db.execute(
            select(BenchmarkPrice.date, BenchmarkPrice.adj_close).where(
                BenchmarkPrice.symbol == BETA_REGRESSION_BENCHMARK,
                BenchmarkPrice.date >= start,
                BenchmarkPrice.date <= as_of,
                BenchmarkPrice.adj_close.is_not(None),
                BenchmarkPrice.adj_close > 0,
            )
        )
    }
    result = paired_beta(asset, benchmark, BETA_REGRESSION_SESSIONS)
    if result.get("status") != "disponible":
        return None
    window_end = date.fromisoformat(result["to"])
    if (as_of - window_end).days > BETA_REGRESSION_MAX_STALE_DAYS:
        return None
    return {
        "beta": Decimal(str(result["beta"])),
        "from": result["from"],
        "to": result["to"],
        "sessions": result["sessions"],
        "benchmark": BETA_REGRESSION_BENCHMARK,
        "method": result["method"],
    }
