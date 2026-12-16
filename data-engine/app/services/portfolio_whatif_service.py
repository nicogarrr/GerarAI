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
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.models import CashBalance, Company, Position
from app.services.dividend_projection_service import DividendProjectionService
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService
from app.services.portfolio_intelligence_service import (
    PortfolioIntelligenceService,
    _gross_long_concentration,
)
from app.services.portfolio_scenario import ScenarioError, ScenarioPosition, build_scenario
from app.services.position_value import position_base_value
from app.valuation.currency import canonical_currency_code

MAX_MODIFICATIONS_PER_SIMULATION = 2
_CACHE_TTL_SECONDS = 120
_CACHE_MAX_ENTRIES = 32

_cache: dict[str, tuple[float, dict[str, Any]]] = {}


@dataclass(frozen=True)
class WhatIfModification:
    """Una modificación hipotética. ``price`` es el precio por acción en la
    divisa de la posición; obligatorio para valorar una aportación."""

    ticker: str
    action: str  # "sell" | "contribute" | "buy"
    quantity: Decimal
    price: Decimal | None = None


class WhatIfError(ValueError):
    """La modificación no se puede simular (ticker ausente, sobreventa…)."""


def _serialize_mod(modification: WhatIfModification) -> dict[str, Any]:
    return {
        "ticker": modification.ticker.upper(),
        "action": modification.action.strip().lower(),
        "quantity": float(modification.quantity),
        "price": None if modification.price is None else float(modification.price),
    }


def _fingerprint(
    modifications: Sequence[WhatIfModification],
    rows: list[tuple[Position, Company]],
    *,
    tenant_scope: str = "",
) -> str:
    state = [
        [company.ticker, str(position.quantity), str(position.market_value_base)]
        for position, company in rows
    ]
    raw = json.dumps(
        {
            "tenant_scope": tenant_scope,
            "modifications": [
                {
                    "ticker": mod.ticker.upper(),
                    "action": mod.action.strip().lower(),
                    "quantity": str(mod.quantity),
                    "price": None if mod.price is None else str(mod.price),
                }
                for mod in modifications
            ],
            "positions": sorted(state),
        },
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def _snapshot(
    *,
    positions: list[dict[str, Any]],
    total_value_base: float | None,
    positions_value_base: float | None = None,
    cash_value_base: float | None = None,
    cash_sin_datos: list[str] | None = None,
    base_values: dict[str, float],
    rows_for_exposure: list[tuple[Any, Company]],
    dividend_gross_base: float | None,
    dividend_positions: list[dict[str, Any]],
    dividend_sin_datos: list[str],
    valuation_sin_datos: list[str],
    missing_fx: list[str],
) -> dict[str, Any]:
    # Pesos firmados sobre lo INVERTIDO (sin caja): vender no diluye el
    # peso de lo que queda entre el efectivo generado. El total, en
    # cambio, es posiciones + caja: vender convierte posicion en efectivo,
    # no hace desaparecer el dinero (fallo navegador 2026-12-12). Solo el
    # bloque concentration usa otra base, la canonica de Patrimonio/Riesgo
    # (bruto de largas, cortos fuera); el reparto firmado de positions y
    # las exposiciones no cambian.
    invested = positions_value_base if positions_value_base is not None else total_value_base
    weights = {
        item["ticker"]: (item["value_base"] / invested if invested else 0.0)
        for item in positions
        if item["value_base"] is not None
    }
    values_by_ticker: dict[str, float] = {}
    for item in positions:
        if item["value_base"] is not None:
            values_by_ticker[item["ticker"]] = (
                values_by_ticker.get(item["ticker"], 0.0) + item["value_base"]
            )
    exposures = PortfolioIntelligenceService()._exposures(
        rows_for_exposure,
        invested or 0.0,
        {
            # Clave por Position.id (int), que es lo que _exposures busca
            # con base_values.get(position.id); id() de Python no vale.
            item["_position"].id: base_values[item["ticker"].upper()]
            for item in positions
            if item["value_base"] is not None
        },
    )
    # Mismo redondeo a céntimos que el total canónico de Inicio/Cartera
    # (RiskService.dashboard): sin él, la misma foto daba totales que
    # diferían en céntimos según la pantalla.
    def _cents(value: float | None) -> float | None:
        if value is None:
            return None
        return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    return {
        "total_value_base": _cents(total_value_base),
        "positions_value_base": _cents(positions_value_base),
        "cash_value_base": _cents(cash_value_base),
        "cash_sin_datos": sorted(cash_sin_datos or []),
        "positions": [
            {
                "ticker": item["ticker"],
                "quantity": float(item["quantity"]),
                "value_base": item["value_base"],
                "weight": weights.get(item["ticker"]),
            }
            for item in positions
        ],
        "concentration": _gross_long_concentration(values_by_ticker),
        "exposures": exposures,
        "dividend": {
            "annual_gross_base": dividend_gross_base,
            "positions": dividend_positions,
            "sin_datos": sorted(dividend_sin_datos),
        },
        "valuation_sin_datos": sorted(valuation_sin_datos),
        "missing_fx": sorted(missing_fx),
    }


def _cash_rows(db: Session) -> list[CashBalance]:
    return list(db.scalars(select(CashBalance).where(*tenant_filters(db, CashBalance))))


def _cash_by_currency(db: Session) -> dict[str, Decimal]:
    """Efectivo agregado por divisa tal cual (GBp no es GBP)."""
    out: dict[str, Decimal] = {}
    for cash in _cash_rows(db):
        key = canonical_currency_code(cash.currency)
        if key:
            out[key] = out.get(key, Decimal("0")) + Decimal(str(cash.balance))
    return {code: balance for code, balance in out.items() if balance}


def _cash_converted_rows(
    db: Session, fx: PortfolioFXService, base_currency: str
) -> list[tuple[str, Decimal | None, Any]]:
    """(divisa, importe en base o None sin FX, fecha de la foto) por saldo.

    Misma regla que el total canónico de Inicio/Cartera
    (RiskService.dashboard): cada saldo se convierte con el tipo en o
    antes de SU fecha (cash_as_of), no con el de hoy. Convertir la caja
    del 11/12 con el FX del 15/12 hacía que What-If diera otro total
    que Inicio para la misma foto, sin explicación en pantalla.
    """
    rows = _cash_rows(db)
    table = fx.fx_table(
        db,
        currencies={row.currency for row in rows if row.currency},
        base_currency=base_currency,
        as_of_max=max((row.as_of for row in rows if row.as_of), default=None)
        or local_today(),
    ) if rows else {}
    out: list[tuple[str, Decimal | None, Any]] = []
    for row in rows:
        code = canonical_currency_code(row.currency)
        if not code or not Decimal(str(row.balance)):
            continue
        rate = PortfolioFXService.rate_from_table(
            table,
            quote_currency=row.currency,
            base_currency=base_currency,
            as_of=row.as_of or local_today(),
            max_age_days=MAX_FX_AGE_DAYS,
        )
        converted = None if rate is None else Decimal(str(row.balance)) * rate
        out.append((code, converted, row.as_of))
    return out


def _cash_base(
    db: Session, fx: PortfolioFXService, base_currency: str, today: Any = None
) -> tuple[float, list[str], dict[str, Decimal]]:
    """(caja conocida en divisa base, divisas sin FX, saldos por divisa).

    Sin FX guardado una divisa no se convierte a tipo 1: queda fuera de la
    caja conocida y se declara en sin_datos. ``today`` se conserva por
    compatibilidad de firma; ya no fecha la conversión (ver
    _cash_converted_rows).
    """
    balances = _cash_by_currency(db)
    known = Decimal("0")
    sin_datos: list[str] = []
    for code, converted, _as_of in _cash_converted_rows(db, fx, base_currency):
        if converted is None:
            if code not in sin_datos:
                sin_datos.append(code)
        else:
            known += converted
    return float(known), sin_datos, balances

def _foto_as_of(db: Session, rows: list[tuple[Any, Company]]) -> str:
    """Fecha más antigua de la foto que valora el caso base.

    Posiciones y caja pueden venir de días distintos (p. ej. posiciones
    14/12 y caja 11/12): ``as_of`` es esa fecha más antigua, nunca hoy.
    Hoy solo es cuándo se calculó; etiquetar la foto como de hoy hacía
    leer el total como intradía. Sin ninguna fecha conocida se devuelve
    hoy como fecha de cálculo y las limitaciones lo declaran.
    """
    dates = [
        getattr(position, "as_of", None) for position, _company in rows
    ] + [row.as_of for row in _cash_rows(db)]
    known = [d for d in dates if d is not None]
    return (min(known) if known else local_today()).isoformat()


class PortfolioWhatIfService:
    """Recomputación en memoria de la cartera con hasta dos modificaciones (p. ej. rotación)."""

    def simulate(
        self,
        db: Session,
        modification: WhatIfModification | None = None,
        *,
        modifications: Sequence[WhatIfModification] | None = None,
        months: int = 12,
    ) -> dict[str, Any]:
        if modification is not None and modifications is not None:
            raise WhatIfError("Pasa 'modification' o 'modifications', no ambos.")
        mods: list[WhatIfModification] = (
            [modification] if modification is not None else list(modifications or ())
        )
        if len(mods) > MAX_MODIFICATIONS_PER_SIMULATION:
            raise WhatIfError(
                f"Máximo {MAX_MODIFICATIONS_PER_SIMULATION} modificaciones por simulación."
            )
        for mod in mods:
            action = (mod.action or "").strip().lower()
            if action not in {"sell", "contribute", "buy"}:
                raise WhatIfError(
                    f"Acción no válida: {mod.action!r} (sell | contribute | buy)."
                )
            if mod.quantity <= 0:
                raise WhatIfError("La cantidad debe ser positiva.")
            if mod.price is not None and mod.price <= 0:
                raise WhatIfError("El precio debe ser positivo.")
        rows: list[tuple[Position, Company]] = [
            (position, company)
            for position, company in db.execute(
                select(Position, Company).join(Company, Position.company_id == Company.id)
            ).all()
        ]
        tenant_scope = str(db.info.get("tenant_id") or "")
        fx = PortfolioFXService()
        base_currency = fx.base_currency(db)
        today = local_today()
        # Una corrección FX cambia la caja en base sin tocar el saldo nativo.
        # Resolverla una sola vez: la clave y la simulación usan la misma foto.
        cash_now, cash_sin_datos, cash_balances = _cash_base(db, fx, base_currency, today)
        fingerprint = _fingerprint(mods, rows, tenant_scope=tenant_scope) + ":" + ",".join(
            f"{code}={balance}" for code, balance in sorted(cash_balances.items())
        ) + (
            f":base={base_currency}:{today}:cash={cash_now}:{','.join(cash_sin_datos)}"
            ":aggdup=canonical"
        )
        cached = _cache.get(fingerprint)
        if cached is not None and time.monotonic() - cached[0] < _CACHE_TTL_SECONDS:
            result = dict(cached[1])
            result["cached"] = True
            return result

        # Position no tiene unicidad (portfolio, company) y el resumen de
        # cartera suma TODAS las filas del tenant. Sin agregar,
        # by_ticker/sim_quantities/current_values colapsaban filas
        # duplicadas del mismo ticker (la última ganaba) y el caso base
        # del What-If no cuadraba con el total canónico de Cartera/Inicio
        # (auditoría 2026-12-15: 5.745,38 € frente a 5.715 €). Agregar es
        # la regla canónica, no un flag: las filas del mismo ticker se
        # suman (cantidad y valor base; valor SIN_DATOS si alguna fila no
        # tiene valor base) antes de cualquier cálculo.
        aggregated: dict[str, tuple[Any, Company]] = {}
        for position, company in rows:
            key = company.ticker.upper()
            if key not in aggregated:
                aggregated[key] = (
                    SimpleNamespace(
                        id=position.id,
                        currency=position.currency,
                        quantity=Decimal(str(position.quantity)),
                        # Valor canonico en la base pedida (no el
                        # market_value_base crudo, que puede estar en
                        # otra divisa o faltar con conversion exacta
                        # GBp->GBP disponible).
                        market_value_base=position_base_value(position, base_currency),
                        base_currency=base_currency,
                        market_value=None,
                        market_value_native=None,
                        valuation_hold_reason=getattr(
                            position, "valuation_hold_reason", None
                        ),
                        as_of=getattr(position, "as_of", None),
                    ),
                    company,
                )
                continue
            merged, _company = aggregated[key]
            merged.quantity += Decimal(str(position.quantity))
            row_as_of = getattr(position, "as_of", None)
            if row_as_of is not None and (
                merged.as_of is None or row_as_of < merged.as_of
            ):
                merged.as_of = row_as_of
            if getattr(position, "valuation_hold_reason", None):
                merged.valuation_hold_reason = position.valuation_hold_reason
            row_value = position_base_value(position, base_currency)
            if merged.market_value_base is None or row_value is None:
                merged.market_value_base = None
            else:
                merged.market_value_base += row_value
        rows = list(aggregated.values())
        by_ticker: dict[str, tuple[Any, Company]] = {
            company.ticker.upper(): (position, company) for position, company in rows
        }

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

        extra_rows: list[tuple[Any, Company]] = []
        sim_quantities = {company.ticker.upper(): Decimal(str(position.quantity)) for position, company in rows}
        for mod in mods:
            key = mod.ticker.strip().upper()
            action = mod.action.strip().lower()
            target = by_ticker.get(key)
            if action == "sell":
                if target is None:
                    raise WhatIfError(
                        f"{mod.ticker} no está en la cartera: solo se puede vender una posición existente."
                    )
                held = sim_quantities.get(key, Decimal("0"))
                if mod.quantity > held:
                    raise WhatIfError(
                        f"No se pueden vender {mod.quantity} de {mod.ticker}: "
                        f"la cartera tiene {held}."
                    )
                sim_quantities[key] = held - mod.quantity
            else:
                if target is None:
                    # En una rotación (p. ej. vender A para comprar B), permitimos aportar
                    # a una compañía conocida del catálogo; nunca se inventa precio.
                    company_row = db.scalar(select(Company).where(Company.ticker == key))
                    if company_row is None or len(mods) < 2:
                        raise WhatIfError(
                            f"{mod.ticker} no está en la cartera: una aportación individual "
                            "solo simula una posición ya existente."
                        )
                    synthetic_pos = SimpleNamespace(
                        id=-int(company_row.id),
                        currency=canonical_currency_code(company_row.currency or base_currency),
                        market_value_base=None,
                    )
                    by_ticker[key] = (synthetic_pos, company_row)
                    extra_rows.append((synthetic_pos, company_row))
                sim_quantities[key] = sim_quantities.get(key, Decimal("0")) + mod.quantity

        all_rows: list[tuple[Any, Company]] = [*rows, *extra_rows]
        # Tipo de cambio para valorar modificaciones con precio explícito.
        fx_table = fx.fx_table(
            db,
            currencies={position.currency for position, _ in all_rows},
            base_currency=base_currency,
            as_of_max=today,
        )

        def convert_to_base(position: Any, amount_native: Decimal) -> float | None:
            rate = fx.rate_from_table(
                fx_table, quote_currency=position.currency, base_currency=base_currency, as_of=today,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            return float(amount_native * rate) if rate is not None else None

        def build_snapshot(
            quantities: dict[str, Decimal],
            values: dict[str, float | None],
            snapshot_rows: list[tuple[Any, Company]],
            *,
            price_missing: set[str] | None = None,
            cash_value: float | None = None,
            cash_sin_datos: list[str] | None = None,
        ) -> dict[str, Any]:
            items: list[dict[str, Any]] = []
            exposure_rows: list[tuple[Any, Company]] = []
            base_values: dict[str, float] = {}
            valuation_sin_datos: list[str] = []
            missing_fx: list[str] = []
            dividend_positions: list[dict[str, Any]] = []
            dividend_total: float | None = None
            dividend_missing: set[str] = set()
            unpriced = price_missing or set()
            for position, company in snapshot_rows:
                ticker = company.ticker
                key = ticker.upper()
                if key not in quantities:
                    continue  # vendida por completo o no añadida: fuera del cálculo
                quantity = quantities[key]
                value = values.get(key)
                if value is None:
                    if getattr(position, "valuation_hold_reason", None) or key in unpriced:
                        valuation_sin_datos.append(ticker)
                    elif position.market_value_base is None:
                        missing_fx.append(ticker)
                    else:
                        valuation_sin_datos.append(ticker)
                items.append(
                    {"ticker": ticker, "quantity": quantity, "value_base": value, "_position": position}
                )
                if value is not None:
                    base_values[key] = value
                    exposure_rows.append(
                        (SimpleNamespace(id=position.id, currency=position.currency), company)
                    )
                per_share = per_share_gross_base.get(key)
                if key in dividend_sin_datos or per_share is None:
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
            # Una suma conocida no es el total si falta valorar algún
            # activo o convertir caja (puede ser deuda, no solo saldo positivo).
            positions_total = sum(base_values.values(), 0.0) if base_values or not items else None
            if cash_sin_datos:
                cash_value = None
            total = (
                positions_total + cash_value
                if positions_total is not None and cash_value is not None
                and not (missing_fx or valuation_sin_datos) else None
            )
            return _snapshot(
                positions=items,
                total_value_base=total,
                positions_value_base=positions_total,
                cash_value_base=cash_value,
                cash_sin_datos=cash_sin_datos,
                base_values=base_values,
                rows_for_exposure=exposure_rows,
                dividend_gross_base=dividend_total,
                dividend_positions=dividend_positions,
                dividend_sin_datos=dividend_missing,
                valuation_sin_datos=valuation_sin_datos,
                missing_fx=missing_fx,
            )

        current_quantities = {company.ticker.upper(): Decimal(str(position.quantity)) for position, company in rows}
        # Caso base con la regla canonica de cifra unica, como el
        # escenario (build_scenario) y Cartera: el market_value_base crudo
        # sumaba importes en otra divisa como si fueran la base, contaba
        # posiciones en suspension a su ultimo valor y dejaba fuera la
        # conversion exacta GBp->GBP sin valor del ledger.
        current_values = {}
        for position, company in rows:
            canonical = position_base_value(position, base_currency)
            current_values[company.ticker.upper()] = (
                float(canonical) if canonical is not None else None
            )
        current = build_snapshot(
            current_quantities, current_values, rows,
            cash_value=cash_now, cash_sin_datos=cash_sin_datos,
        )
        # La caja hipotetica parte de la real: vender suma el importe,
        # comprar/aportar lo resta (puede quedar negativa: financiacion
        # necesaria, se declara en limitations). Si el importe de una pata
        # no se puede valorar, la caja hipotetica es SIN_DATOS (None).
        cash_delta: float | None = 0.0

        hypothetical_quantities = dict(current_quantities)
        hypothetical_values = dict(current_values)
        price_missing: set[str] = set()
        for mod in mods:
            key = mod.ticker.strip().upper()
            action = mod.action.strip().lower()
            position, _company = by_ticker[key]
            old_quantity = hypothetical_quantities.get(key, Decimal("0"))
            old_value = hypothetical_values.get(key)
            if action == "sell":
                if cash_delta is not None:
                    if mod.price is not None:
                        proceeds = convert_to_base(position, mod.quantity * mod.price)
                    elif old_value is not None and old_quantity > 0:
                        proceeds = old_value * float(mod.quantity / old_quantity)
                    else:
                        proceeds = None
                    cash_delta = None if proceeds is None else cash_delta + proceeds
                new_quantity = old_quantity - mod.quantity
                if new_quantity == 0:
                    hypothetical_quantities.pop(key, None)
                    hypothetical_values.pop(key, None)
                    price_missing.discard(key)
                else:
                    hypothetical_quantities[key] = new_quantity
                    if mod.price is not None:
                        hypothetical_values[key] = convert_to_base(
                            position, new_quantity * mod.price
                        )
                    elif old_value is not None and old_quantity > 0:
                        # Sin precio de venta: se reescala la valoración
                        # registrada (precio de mercado actual), no se inventa
                        # un precio; la venta no cambia el precio por acción.
                        hypothetical_values[key] = old_value * float(new_quantity / old_quantity)
            else:  # contribute / buy
                if cash_delta is not None:
                    if mod.price is None:
                        cash_delta = None
                    else:
                        cost = convert_to_base(position, mod.quantity * mod.price)
                        cash_delta = None if cost is None else cash_delta - cost
                hypothetical_quantities[key] = old_quantity + mod.quantity
                if mod.price is None:
                    # SIN_DATOS: el último cierre no es el precio de compra.
                    # La posición queda sin valor hipotético (excluida de
                    # totales y pesos, como missing_fx en intelligence).
                    hypothetical_values[key] = None
                    price_missing.add(key)
                else:
                    added = convert_to_base(position, mod.quantity * mod.price)
                    if added is None or (old_quantity > 0 and old_value is None):
                        # Conocer el coste de lo nuevo no valora las acciones
                        # anteriores que siguen sin datos.
                        hypothetical_values[key] = None
                    else:
                        hypothetical_values[key] = (old_value or 0.0) + added
        hypothetical = build_snapshot(
            hypothetical_quantities,
            hypothetical_values,
            all_rows,
            price_missing=price_missing,
            cash_value=None if cash_delta is None else cash_now + cash_delta,
            cash_sin_datos=cash_sin_datos if cash_delta is not None else [*cash_sin_datos, "modificacion_sin_precio"],
        )

        serialized_mods = [_serialize_mod(mod) for mod in mods]
        result: dict[str, Any] = {
            # Fecha de la foto (la más antigua de posiciones/caja), no
            # hoy: los valores son los guardados de esa foto.
            "as_of": _foto_as_of(db, rows),
            "base_currency": base_currency,
            "not_persisted": True,
            "cached": False,
            "fingerprint": fingerprint,
            "max_modifications": MAX_MODIFICATIONS_PER_SIMULATION,
            "modification": serialized_mods[0] if len(serialized_mods) == 1 else None,
            "modifications": serialized_mods,
            "current": current,
            "hypothetical": hypothetical,
            "limitations": [
                "Simulación desechable sobre la cartera real: no modifica posiciones, operaciones ni ningún dato guardado.",
                "No es una predicción: la concentración y el dividendo se recomputan con los datos actuales.",
                "No incluye impuestos (para el impuesto de una venta, ver la simulación de venta) ni costes de broker.",
                "Simula hasta dos modificaciones (p. ej. venta de A y compra/aportación en B); sin beta ni correlaciones.",
                "El total es posiciones + efectivo y queda SIN_DATOS si falla alguna valoración o conversión. Vender suma caja y comprar la resta (caja negativa = financiación necesaria). Pesos y concentración solo incluyen posiciones valoradas, sin caja.",
                "Si la cobertura es completa, el caso base usa la misma foto y la misma regla que el total canónico de Inicio/Cartera (filas duplicadas sumadas, caja convertida con el FX de su fecha, redondeo a céntimos); as_of es la fecha más antigua de esa foto, no el día del cálculo.",
            ],
        }
        if len(_cache) >= _CACHE_MAX_ENTRIES:
            _cache.pop(next(iter(_cache)))
        _cache[fingerprint] = (time.monotonic(), dict(result))
        return result


    def simulate_scenario(
        self,
        db: Session,
        *,
        kind: str,
        shock_pct: Decimal | None = None,
        currency: str | None = None,
        shock_pp: Decimal | None = None,
    ) -> dict[str, Any]:
        """Choque divisa/concentración/tipos con atribución por posición.

        Misma foto y misma regla que ``simulate``: solo lee posiciones y la
        divisa base, no persiste nada y compara contra el caso base (la
        cartera tal cual). La aritmética y los contratos de honestidad
        viven en ``portfolio_scenario.build_scenario``.
        """
        rows: list[tuple[Position, Company]] = [
            (position, company)
            for position, company in db.execute(
                select(Position, Company).join(Company, Position.company_id == Company.id)
            ).all()
            if position.quantity
        ]
        fx = PortfolioFXService()
        base_currency = fx.base_currency(db)
        # Efectivo por divisa agregado (misma agregacion que la foto de
        # cartera): sin el, un choque de divisa ignoraba la caja extranjera
        # y la cobertura podia decir «completa». Sin FX guardado la fila
        # entra SIN_DATOS, nunca a cero ni a tipo 1 inventado.
        # Misma conversión de caja que el total canónico: FX de la fecha
        # de cada saldo, no el de hoy (si no, el caso base del escenario
        # tampoco cuadraba con Inicio/Cartera).
        cash_positions = [
            ScenarioPosition(
                ticker=f"Efectivo {code}",
                currency=code,
                value_base=converted,
                is_cash=True,
            )
            for code, converted, _as_of in _cash_converted_rows(db, fx, base_currency)
        ]
        try:
            result = build_scenario(
                [
                    ScenarioPosition(
                        ticker=company.ticker,
                        currency=position.currency or base_currency,
                        value_base=position_base_value(position, base_currency),
                    )
                    for position, company in rows
                ] + cash_positions,
                kind=kind,
                base_currency=base_currency,
                shock_pct=shock_pct,
                currency=currency,
                shock_pp=shock_pp,
            )
        except ScenarioError as exc:
            raise WhatIfError(str(exc)) from exc
        result["as_of"] = _foto_as_of(db, rows)
        return result
