"""Read-only portfolio diagnostics. No import, price refresh, backfill or model calls."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.local_date import local_today
from app.models import CashBalance, PortfolioDailySnapshot, Position
from app.services.data_lineage import (
    PRICE_LEVELS,
    export_block_reason,
    latest_quotes,
    observation_lineage,
    price_level,
    terms_for_source,
)
from app.services.portfolio_fx_service import PortfolioFXService

#: Tope de posiciones afectadas listadas; el total va aparte para que la
#: lista no crezca sin límite en carteras grandes.
AFFECTED_CAP = 50


def _price_lineage(db: Session, positions: list[Position]) -> dict[str, Any]:
    """Linaje del precio de cada posición viva: nivel, fuente y derechos.

    Una sola consulta extra (última cotización guardada por empresa, con
    ``close > 0``) para todas las posiciones; no escala con su número.
    Solo lectura: no refresca precios ni escribe nada.
    """
    live = [p for p in positions if p.quantity != 0]
    today = local_today()
    quotes = latest_quotes(db, sorted({p.company_id for p in live}))
    levels = dict.fromkeys(PRICE_LEVELS, 0)
    affected: list[dict[str, Any]] = []
    sources: dict[str, dict[str, Any]] = {}
    blocked: dict[tuple[str, str], dict[str, Any]] = {}
    for position in live:
        quote = quotes.get(position.company_id)
        level, action = price_level(
            market_price=float(position.market_price or 0),
            valuation_hold=bool(position.valuation_hold_reason),
            position_source=position.source,
            position_as_of=position.as_of,
            quote_date=quote.date if quote is not None else None,
            today=today,
        )
        levels[level] += 1
        # La fuente del precio es la de la cotización guardada; sin ella,
        # la de la posición (extracto, registro manual o libro propio).
        source = quote.source if quote is not None else position.source
        terms = terms_for_source(source)
        entry = sources.setdefault(
            source,
            {
                "source": source,
                "provider": terms.provider,
                "license_class": terms.license_class,
                "attribution": terms.attribution,
                "commercial_use_allowed": terms.commercial_use_allowed,
                "redistribution_allowed": terms.redistribution_allowed,
                "export_allowed": terms.export_allowed,
                "positions": 0,
            },
        )
        entry["positions"] += 1
        reason = export_block_reason(terms)
        if reason is not None:
            blocked.setdefault(
                (terms.provider, reason),
                {
                    "field": "market_price",
                    "provider": terms.provider,
                    "license_class": terms.license_class,
                    "reason": reason,
                },
            )
        if level != "market":
            affected.append(
                {
                    "ticker": position.company.ticker if position.company else None,
                    "level": level,
                    "action": action,
                    **observation_lineage(
                        source,
                        dataset="quotes",
                        observed_at=quote.date if quote is not None else position.as_of,
                        fetched_at=quote.updated_at if quote is not None else None,
                        today=today,
                    ),
                }
            )
    affected.sort(key=lambda row: (row["level"], row["ticker"] or ""))
    return {
        "price_levels": levels,
        "affected_total": len(affected),
        "affected": affected[:AFFECTED_CAP],
        "sources": sorted(sources.values(), key=lambda row: row["source"]),
        "export_blocked_fields": sorted(
            blocked.values(), key=lambda row: (row["provider"], row["reason"])
        ),
    }


def portfolio_quality(db: Session) -> dict[str, Any]:
    portfolio = PortfolioFXService().portfolio(db)
    if portfolio is None:
        return {"status": "no_portfolio", "positions": 0, "missing_cost_positions": 0,
                "position_dates": [], "cash_dates": [], "position_sources": [], "cash_sources": [], "cash_native": {},
                "snapshots": 0, "complete_snapshots": 0, "return_observations": 0,
                "latest_snapshot_date": None, "latest_pricing_coverage": None,
                "twr_chain": {"status": "no_snapshots", "unlinked_snapshots": 0, "first_unlinked_date": None},
                "lineage": {"price_levels": dict.fromkeys(PRICE_LEVELS, 0), "affected_total": 0,
                            "affected": [], "sources": [], "export_blocked_fields": []},
                "reasons": ["no_portfolio"]}
    positions = list(db.scalars(select(Position).options(joinedload(Position.company)).where(Position.portfolio_id == portfolio.id)))
    cash = list(db.scalars(select(CashBalance)))
    # Only diagnostic columns, streamed: no historical valuation objects or
    # unrelated JSON payloads. Keep JSON truthiness in Python exactly as before.
    snapshot_rows = db.execute(select(
        PortfolioDailySnapshot.snapshot_date,
        PortfolioDailySnapshot.pricing_coverage,
        PortfolioDailySnapshot.daily_return,
        PortfolioDailySnapshot.cumulative_twr,
        PortfolioDailySnapshot.metadata_["twr_base_after_scope_change"],
    ).where(
        PortfolioDailySnapshot.portfolio_id == portfolio.id,
    ).order_by(PortfolioDailySnapshot.snapshot_date).execution_options(yield_per=500))
    snapshots = complete = returns = unlinked = 0
    first_unlinked_date = None
    latest_snapshot_date = latest_pricing_coverage = None
    for day, coverage, daily_return, cumulative_twr, scope_base in snapshot_rows:
        # The first snapshot is the base, never a broken link. A declared
        # base after a scope change is also exempt, regardless of coverage.
        if snapshots and (daily_return is None or cumulative_twr is None) and not scope_base:
            unlinked += 1
            if first_unlinked_date is None:
                first_unlinked_date = day.isoformat()
        snapshots += 1
        if coverage == Decimal("1"):
            complete += 1
            if daily_return is not None and cumulative_twr is not None:
                returns += 1
        latest_snapshot_date = day.isoformat()
        latest_pricing_coverage = coverage
    missing_cost = sum(1 for p in positions if p.quantity != 0 and (
        p.average_cost <= 0 or p.cost_basis_base is None or p.cost_basis_base == 0
    ))
    pdates = sorted({p.as_of.isoformat() for p in positions})
    cdates = sorted({c.as_of.isoformat() for c in cash})
    twr_chain = {
        "status": "no_snapshots" if not snapshots else "broken" if unlinked else "linked",
        "unlinked_snapshots": unlinked,
        "first_unlinked_date": first_unlinked_date,
    }
    # La suma es dinero: se acumula en Decimal y se convierte a float UNA vez
    # al final. Sumar floats por fila devolvía ruido binario (100.10 + 200.20
    # -> 300.29999999999995) en un endpoint cuyo contrato es la veracidad.
    cash_totals: dict[str, Decimal] = {}
    for row in cash:
        cash_totals[row.currency] = cash_totals.get(row.currency, Decimal("0")) + row.balance
    cash_native = {currency: float(total) for currency, total in cash_totals.items()}
    from app.services.ibkr_cost_reconciliation import reconcile_ibkr_costs

    cost_checks = reconcile_ibkr_costs(db, positions)
    cost_reviews = sum(r["status"] == "review_required" for r in cost_checks.values())
    cost_unverified = sum(r["status"] == "not_comparable" or not r.get("cost_unit_verified", True)
                          for r in cost_checks.values())
    reasons = []
    if cost_unverified:
        reasons.append("ibkr_cost_currency_unverified")
    if cost_reviews:
        reasons.append("ibkr_cost_mismatch")
    if missing_cost:
        reasons.append("missing_cost_basis")
    if len(set(pdates + cdates)) > 1:
        reasons.append("mixed_valuation_dates")
    if snapshots and latest_pricing_coverage != Decimal("1"):
        reasons.append("latest_snapshot_incomplete")
    if returns < 2:
        reasons.append("insufficient_verified_returns")
    if unlinked:
        reasons.append("twr_chain_broken")
    lineage = _price_lineage(db, positions)
    if lineage["affected_total"]:
        reasons.append("stale_or_missing_prices")
    return {
        "status": "incomplete" if reasons else "ok", "positions": len(positions),
        "missing_cost_positions": missing_cost, "cost_review_positions": cost_reviews, "cost_unverified_positions": cost_unverified, "position_dates": pdates, "cash_dates": cdates,
        "cash_native": cash_native,
        "position_sources": sorted({p.source for p in positions}),
        "cash_sources": sorted({c.source for c in cash}),
        "snapshots": snapshots, "complete_snapshots": complete,
        "return_observations": returns,
        "latest_snapshot_date": latest_snapshot_date,
        "latest_pricing_coverage": float(latest_pricing_coverage) if snapshots else None,
        "twr_chain": twr_chain,
        "lineage": lineage,
        "reasons": reasons,
    }
