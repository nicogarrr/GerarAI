"""Light read-only X-ray for the portfolio card and the alerts page.

Reuses ``RiskService.dashboard`` (the same valuation Inicio/Cartera use) and
the single declarative evaluator in ``portfolio_xray``. No persistence, no
alert rows are emitted: findings are computed on read, so they can never
spam the alerts inbox or disagree with the card.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.services.cached_portfolio_valuation import risk_dashboard
from app.services.portfolio_xray import portfolio_xray, portfolio_xray_enabled


def _age_days(as_of: Any, today: date) -> float | None:
    if isinstance(as_of, date):
        parsed = as_of
    elif isinstance(as_of, str) and as_of:
        try:
            parsed = date.fromisoformat(as_of[:10])
        except ValueError:
            return None
    else:
        return None
    return float(max((today - parsed).days, 0))


def build_portfolio_xray(db: Session, *, today: date | None = None) -> dict[str, Any]:
    today = today or local_today()
    if not portfolio_xray_enabled():
        return {"enabled": False, "as_of": today, "base_currency": "", "rules": []}
    dashboard = risk_dashboard(db)
    positions = dashboard.get("positions") or []
    weights: dict[str, float] = defaultdict(float)
    currencies: dict[str, float] = defaultdict(float)
    accounts: dict[str, float] = defaultdict(float)
    stale_days: dict[str, float] = {}
    for position in positions:
        weight = float(position.get("weight") or 0)
        ticker = str(position.get("ticker") or "").strip()
        if ticker:
            weights[ticker] += weight
            age = _age_days(position.get("as_of"), today)
            if age is not None:
                stale_days[ticker] = max(stale_days.get(ticker, 0.0), age)
        currency = str(position.get("currency") or "").strip()
        if currency:
            currencies[currency] += weight
        account = str(position.get("source") or "").strip()
        if account:
            accounts[account] += weight
    equity = float(dashboard.get("equity_value") or 0)
    cash_assets = float(dashboard.get("cash_assets_base") or 0)
    # Idle cash only means something next to invested money; an all-cash or
    # empty portfolio gets no finding (cash_weight None -> sin_datos, hidden).
    cash_weight = cash_assets / (equity + cash_assets) if equity > 0 and cash_assets >= 0 else None
    rules = portfolio_xray(
        {"weights": dict(weights)},
        {
            "currencies": dict(currencies),
            "sectors": dashboard.get("sector_exposure") or {},
            "countries": {},
        },
        dashboard.get("base_currency"),
        context={
            "accounts": dict(accounts),
            "stale_days": stale_days,
            "cash_weight": cash_weight,
        },
    )
    # Country is not measured on this light path (intelligence owns it);
    # drop its sin_datos line instead of showing a gap the card cannot fill.
    rules = [rule for rule in rules if rule["id"] != "pais_unico"]
    return {
        "enabled": True,
        "as_of": today,
        "base_currency": dashboard.get("base_currency") or "",
        "rules": rules,
    }
