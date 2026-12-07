"""Simulador desechable «¿qué pasaría si…?» sobre la cartera real.

Una sola modificación (vender o aportar una posición YA en cartera) y una
recomputación en memoria de concentración, exposición y dividendo proyectado.
No es paper trading (no hay ledger ni operaciones), no es estrés (no hay
escenarios históricos) y no es el plan de aportaciones (no reparte nada):
no persiste nada — solo lee posiciones, registros de dividendos y tipos FX.

Reutiliza, sin tocar la cartera:
- :class:`PortfolioIntelligenceService._exposures` para sector/país/divisa
  (mismas fórmulas de pesos que ``/portfolio/intelligence``),
- :class:`DividendProjectionService.project` para el dividendo anual por
  acción (la réplica de los últimos 12 meses escala linealmente con la
  cantidad, así que la posición hipotética es ``por_acción × cantidad``),
- :class:`PortfolioFXService` para convertir el precio explícito de la
  modificación a divisa base.

Límites de la fase 1 (ver ``docs/PORTFOLIO_WHATIF_SIMULATOR.md``):
- Una sola modificación por simulación y solo sobre un ticker ya en cartera.
- Sin beta ni correlaciones: recalcularlas exigiría rehacer ``build`` con
  pesos hipotéticos (series de precios y reconstrucción); fase 2.
- Sin impuestos ni costes de broker: para el impuesto de una venta está
  ``sale_simulation.py``.
- Una aportación sin precio explícito es SIN_DATOS: el último cierre NO se
  usa como si fuera el precio de compra.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.models import Company, Position
from app.services.dividend_projection_service import DividendProjectionService
from app.services.portfolio_fx_service import PortfolioFXService
from app.services.portfolio_intelligence_service import PortfolioIntelligenceService

MAX_MODIFICATIONS_PER_SIMULATION = 1
_CACHE_TTL_SECONDS = 120
_CACHE_MAX_ENTRIES = 32

_cache: dict[str, tuple[float, dict[str, Any]]] = {}


@dataclass(frozen=True)
class WhatIfModification:
    """Una modificación hipotética. ``price`` es el precio por acción en la
    divisa de la posición; obligatorio para valorar una aportación."""

    ticker: str
    action: str  # "sell" | "contribute"
    quantity: Decimal
    price: Decimal | None = None


class WhatIfError(ValueError):
    """La modificación no se puede simular (ticker ausente, sobreventa…)."""


def _fingerprint(modification: WhatIfModification | None, rows: list[tuple[Position, Company]]) -> str:
    state = [
        [company.ticker, str(position.quantity), str(position.market_value_base)]
        for position, company in rows
    ]
    raw = json.dumps(
        {
            "modification": (
                None
                if modification is None
                else {
                    "ticker": modification.ticker,
                    "action": modification.action,
                    "quantity": str(modification.quantity),
                    "price": None if modification.price is None else str(modification.price),
                }
            ),
            "positions": sorted(state),
        },
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def _concentration(weights: dict[str, float]) -> dict[str, Any]:
    values = sorted(weights.values(), reverse=True)
    return {
        "top_1": values[0] if values else 0.0,
        "top_5": sum(values[:5]),
        "herfindahl": sum(weight**2 for weight in values),
        "weights": dict(weights),
    }


def _snapshot(
    *,
    positions: list[dict[str, Any]],
    total_value_base: float | None,
    base_values: dict[str, float | None],
    rows_for_exposure: list[tuple[Any, Company]],
    dividend_gross_base: float | None,
    dividend_positions: list[dict[str, Any]],
    dividend_sin_datos: list[str],
    valuation_sin_datos: list[str],
    missing_fx: list[str],
) -> dict[str, Any]:
    weights = {
        item["ticker"]: (item["value_base"] / total_value_base if total_value_base else 0.0)
        for item in positions
        if item["value_base"] is not None
    }
    exposures = PortfolioIntelligenceService()._exposures(
        rows_for_exposure,
        total_value_base or 0.0,
        {
            # Clave por Position.id (int), que es lo que _exposures busca
            # con base_values.get(position.id); id() de Python no vale.
            item["_position"].id: base_values[item["ticker"].upper()]
            for item in positions
            if item["value_base"] is not None
        },
    )
    return {
        "total_value_base": total_value_base,
        "positions": [
            {
                "ticker": item["ticker"],
                "quantity": float(item["quantity"]),
                "value_base": item["value_base"],
                "weight": weights.get(item["ticker"]),
            }
            for item in positions
        ],
        "concentration": _concentration(weights),
        "exposures": exposures,
        "dividend": {
            "annual_gross_base": dividend_gross_base,
            "positions": dividend_positions,
            "sin_datos": sorted(dividend_sin_datos),
        },
        "valuation_sin_datos": sorted(valuation_sin_datos),
        "missing_fx": sorted(missing_fx),
    }


class PortfolioWhatIfService:
    """Recomputación en memoria de la cartera con una posición modificada."""

    def simulate(
        self,
        db: Session,
        modification: WhatIfModification | None = None,
        *,
        months: int = 12,
    ) -> dict[str, Any]:
        if modification is not None:
            if modification.action not in {"sell", "contribute"}:
                raise WhatIfError(f"Acción no válida: {modification.action!r} (sell | contribute).")
            if modification.quantity <= 0:
                raise WhatIfError("La cantidad debe ser positiva.")
            if modification.price is not None and modification.price <= 0:
                raise WhatIfError("El precio debe ser positivo.")
        rows = list(
            db.execute(select(Position, Company).join(Company, Position.company_id == Company.id)).all()
        )
        fingerprint = _fingerprint(modification, rows)
        cached = _cache.get(fingerprint)
        if cached is not None and time.monotonic() - cached[0] < _CACHE_TTL_SECONDS:
            result = dict(cached[1])
            result["cached"] = True
            return result

        fx = PortfolioFXService()
        base_currency = fx.base_currency(db)
        today = local_today()
        by_ticker = {company.ticker.upper(): (position, company) for position, company in rows}

        # Dividendo anual por acción (bruto, divisa base) de la cartera real:
        # project() replica los últimos 12 meses, así que es lineal en cantidad.
        projection = DividendProjectionService().project(db, months=months)
        per_share_gross_base: dict[str, float | None] = {}
        for item in projection["positions"]:
            quantity = float(item["quantity"])
            per_share_gross_base[item["ticker"].upper()] = (
                (item["gross_base"] / quantity) if item["gross_base"] is not None and quantity > 0 else None
            )
        dividend_sin_datos = {t.upper() for t in projection["coverage"]["sin_datos"]}

        target: tuple[Position, Company] | None = None
        if modification is not None:
            target = by_ticker.get(modification.ticker.upper())
            if target is None:
                raise WhatIfError(
                    f"{modification.ticker} no está en la cartera: la fase 1 solo "
                    "simula vender o aportar a una posición ya existente."
                )
            position, _company = target
            if modification.action == "sell" and modification.quantity > Decimal(str(position.quantity)):
                raise WhatIfError(
                    f"No se pueden vender {modification.quantity} de {modification.ticker}: "
                    f"la cartera tiene {position.quantity}."
                )

        # Tipo de cambio para valorar la modificación con precio explícito.
        fx_table = fx.fx_table(
            db,
            currencies={position.currency for position, _ in rows},
            base_currency=base_currency,
            as_of_max=today,
        )

        def convert_to_base(position: Position, amount_native: Decimal) -> float | None:
            rate = fx.rate_from_table(
                fx_table, quote_currency=position.currency, base_currency=base_currency, as_of=today
            )
            return float(amount_native * rate) if rate is not None else None

        def build_snapshot(
            quantities: dict[str, Decimal],
            values: dict[str, float | None],
        ) -> dict[str, Any]:
            items: list[dict[str, Any]] = []
            exposure_rows: list[tuple[Any, Company]] = []
            base_values: dict[str, float | None] = {}
            valuation_sin_datos: list[str] = []
            missing_fx: list[str] = []
            dividend_positions: list[dict[str, Any]] = []
            dividend_total: float | None = None
            dividend_missing: set[str] = set()
            for position, company in rows:
                ticker = company.ticker
                if ticker.upper() not in quantities:
                    continue  # vendida por completo: fuera del cálculo
                quantity = quantities[ticker.upper()]
                value = values.get(ticker.upper())
                if value is None:
                    if position.market_value_base is None:
                        missing_fx.append(ticker)
                    else:
                        valuation_sin_datos.append(ticker)
                items.append(
                    {"ticker": ticker, "quantity": quantity, "value_base": value, "_position": position}
                )
                if value is not None:
                    base_values[ticker.upper()] = value
                    exposure_rows.append(
                        (SimpleNamespace(id=position.id, currency=position.currency), company)
                    )
                per_share = per_share_gross_base.get(ticker.upper())
                if ticker.upper() in dividend_sin_datos or per_share is None:
                    dividend_missing.add(ticker)
                    dividend_positions.append(
                        {"ticker": ticker, "annual_gross_base": None, "label": "SIN_DATOS"}
                    )
                else:
                    gross = per_share * float(quantity)
                    dividend_positions.append(
                        {"ticker": ticker, "annual_gross_base": gross, "label": "INFERIDO"}
                    )
                    dividend_total = (dividend_total or 0.0) + gross
            total = sum(value for value in values.values() if value is not None)
            return _snapshot(
                positions=items,
                total_value_base=total if items else 0.0,
                base_values=base_values,
                rows_for_exposure=exposure_rows,
                dividend_gross_base=dividend_total,
                dividend_positions=dividend_positions,
                dividend_sin_datos=dividend_missing,
                valuation_sin_datos=valuation_sin_datos,
                missing_fx=missing_fx,
            )

        current_quantities = {company.ticker.upper(): Decimal(str(position.quantity)) for position, company in rows}
        current_values = {
            company.ticker.upper(): (
                float(position.market_value_base) if position.market_value_base is not None else None
            )
            for position, company in rows
        }
        current = build_snapshot(current_quantities, current_values)

        hypothetical_quantities = dict(current_quantities)
        hypothetical_values = dict(current_values)
        if modification is not None and target is not None:
            position, company = target
            key = company.ticker.upper()
            old_quantity = Decimal(str(position.quantity))
            if modification.action == "sell":
                new_quantity = old_quantity - modification.quantity
                if new_quantity == 0:
                    hypothetical_quantities.pop(key, None)
                    hypothetical_values.pop(key, None)
                else:
                    hypothetical_quantities[key] = new_quantity
                    if modification.price is not None:
                        hypothetical_values[key] = convert_to_base(
                            position, new_quantity * modification.price
                        )
                    elif current_values[key] is not None and old_quantity > 0:
                        # Sin precio de venta: se reescala la valoración
                        # registrada (precio de mercado actual), no se inventa
                        # un precio; la venta no cambia el precio por acción.
                        hypothetical_values[key] = current_values[key] * float(new_quantity / old_quantity)
            else:  # contribute
                hypothetical_quantities[key] = old_quantity + modification.quantity
                if modification.price is None:
                    # SIN_DATOS: el último cierre no es el precio de compra.
                    # La posición queda sin valor hipotético (excluida de
                    # totales y pesos, como missing_fx en intelligence).
                    hypothetical_values[key] = None
                else:
                    added = convert_to_base(position, modification.quantity * modification.price)
                    if added is None:
                        hypothetical_values[key] = None
                    elif current_values[key] is None:
                        hypothetical_values[key] = added
                    else:
                        hypothetical_values[key] = current_values[key] + added
        hypothetical = build_snapshot(hypothetical_quantities, hypothetical_values)

        result: dict[str, Any] = {
            "as_of": today.isoformat(),
            "base_currency": base_currency,
            "not_persisted": True,
            "cached": False,
            "fingerprint": fingerprint,
            "max_modifications": MAX_MODIFICATIONS_PER_SIMULATION,
            "modification": (
                None
                if modification is None
                else {
                    "ticker": modification.ticker.upper(),
                    "action": modification.action,
                    "quantity": float(modification.quantity),
                    "price": None if modification.price is None else float(modification.price),
                }
            ),
            "current": current,
            "hypothetical": hypothetical,
            "limitations": [
                "Simulación desechable sobre la cartera real: no modifica posiciones, operaciones ni ningún dato guardado.",
                "No es una predicción: la concentración y el dividendo se recomputan con los datos actuales.",
                "No incluye impuestos (para el impuesto de una venta, ver la simulación de venta) ni costes de broker.",
                "La fase 1 simula una sola modificación sobre una posición ya en cartera; sin beta ni correlaciones.",
            ],
        }
        if len(_cache) >= _CACHE_MAX_ENTRIES:
            _cache.pop(next(iter(_cache)))
        _cache[fingerprint] = (time.monotonic(), dict(result))
        return result
