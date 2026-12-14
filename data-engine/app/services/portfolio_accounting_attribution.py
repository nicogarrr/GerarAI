"""Atribución contable del resultado de la cartera (dinero, divisa base).

Selección + entrada/salida + divisa + dividendos + comisiones + impuestos
= P&L total del ledger sobre el horizonte. Definiciones exactas:

- ``selection``: cambio del P&L no realizado en divisa nativa
  (valor final − coste FIFO restante) − (valor inicial − coste FIFO
  al corte), traducido al tipo de cambio final.
- ``entry_exit``: P&L realizado por las ventas del periodo en divisa
  nativa (precio de venta − coste FIFO de los lotes vendidos),
  traducido al tipo de cambio de cada venta. Es el efecto de entrar
  y salir: lo que se cristalizó al vender.
- ``fx``: resto de traducción divisa del P&L de precio en base
  (P&L de precio en base − selección − entrada/salida); incluye el
  término cruzado precio×divisa, como en la atribución estándar.
- ``dividends``: dividendos e intereses registrados (brutos).
- ``fees``: comisiones de compra/venta y filas ``fee`` (negativo).
- ``taxes``: retenciones registradas (negativo). NO incluye el IRPF
  futuro sobre ganancias: eso no está en el ledger y no se inventa.
- El total es independiente: valor final − valor inicial − compras
  brutas + ventas brutas + dividendos − retenciones − comisiones,
  todo en base con FX de la fecha de cada flujo. Las aportaciones y
  retiradas externas NO son P&L: viajan aparte como flujo neto.

Desconocido ≠ 0: si falta un precio inicial, un FX, el ledger no
reconcilia con la posición actual o hay una fila de caja ambigua o
sin clasificar, el componente afectado (y el agregado, que propaga
nulos) queda en ``None`` con su motivo. Un 0 solo aparece cuando el
ledger completo registra 0.

Pieza pura (sin DB ni red); el adaptador vive en
``portfolio_intelligence_service``. Complementa la atribución heurística
en % (#8679) y la rentabilidad histórica contable (#8709): esto reparte
el resultado en dinero por causa.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date
from typing import Any

COMPONENT_KEYS = ("selection", "entry_exit", "fx", "dividends", "fees", "taxes")


@dataclass
class LedgerEvent:
    """Fila del ledger ya normalizada por el adaptador (importes nativos)."""

    day: date
    action: str  # buy | sell | dividend | interest | withholding | fee | cash_misc
    quantity: float = 0.0
    price: float = 0.0  # precio por acción (buy/sell) en divisa nativa
    fees: float = 0.0  # comisión de la operación, divisa nativa
    #: Importe de caja con signo según la convención del ledger (dividendos
    #: +, retención ya como coste con signo en ``withholding_cost``).
    cash_amount: float | None = None
    withholding_cost: float | None = None
    #: Tipo de cambio nativa→base en la fecha del evento; None = sin FX.
    fx_rate: float | None = None
    #: Fila de caja no canónica (quantity fuera de {0,1}): importe ambiguo.
    ambiguous_cash: bool = False
    #: La divisa del evento no es la de la posición: el P&L nativo mezclaría
    #: divisas y deja de ser interpretable.
    foreign_currency: bool = False


@dataclass
class PositionLedger:
    ticker: str
    currency: str
    #: Cantidad al corte y hoy según el ledger (el adaptador reconcilia).
    start_quantity: float
    end_quantity: float
    #: Cierre sin ajustar anterior al corte (nativo); None = sin precio.
    start_price_native: float | None
    #: Valor final nativo y en base; None = sin valoración.
    end_value_native: float | None
    end_value_base: float | None
    #: FX nativa→base al corte (fecha del precio inicial) y hoy.
    fx_start: float | None
    fx_end: float | None
    events: list[LedgerEvent] = field(default_factory=list)
    #: El ledger reconstruye la cantidad actual; si no, el P&L de precio
    #: sería inventado y queda nulo con motivo.
    ledger_complete: bool = True
    incomplete_reason: str | None = None


def _position_attribution(position: PositionLedger, cutoff: date) -> dict[str, Any]:
    reasons: list[str] = []
    if not position.ledger_complete:
        reasons.append(position.incomplete_reason or "incomplete_ledger")

    events = sorted(position.events, key=lambda event: event.day)
    # FIFO sobre todo el ledger; foto de lotes al corte para el coste inicial.
    lots: deque[list[float]] = deque()  # [cantidad, precio nativo]
    lots_at_cutoff: list[list[float]] | None = None
    realized_at_sale_fx = 0.0
    realized_known = True
    buys_base = sells_base = 0.0
    flows_known = True
    dividends_base = fees_base = taxes_cost_base = 0.0
    dividends_known = fees_known = taxes_known = True
    unclassified_cash = False

    for event in events:
        if lots_at_cutoff is None and event.day >= cutoff:
            lots_at_cutoff = [list(lot) for lot in lots]
        in_period = event.day >= cutoff
        action = event.action
        if action in {"buy", "sell"}:
            if event.foreign_currency:
                realized_known = False
                reasons.append("foreign_currency_trade")
            if action == "buy":
                lots.append([event.quantity, event.price])
            else:
                remaining = event.quantity
                while remaining > 1e-12:
                    if not lots:
                        realized_known = False
                        reasons.append("oversell")
                        remaining = 0.0
                        break
                    lot = lots[0]
                    take = min(lot[0], remaining)
                    if in_period:
                        if event.fx_rate is None:
                            realized_known = False
                        else:
                            realized_at_sale_fx += take * (event.price - lot[1]) * event.fx_rate
                    lot[0] -= take
                    remaining -= take
                    if lot[0] <= 1e-12:
                        lots.popleft()
            if in_period:
                if event.fx_rate is None:
                    flows_known = False
                    if event.fees:
                        fees_known = False
                else:
                    gross_base = event.quantity * event.price * event.fx_rate
                    if action == "buy":
                        buys_base += gross_base
                    else:
                        sells_base += gross_base
                    fees_base += abs(event.fees) * event.fx_rate
        elif in_period:
            # Movimientos de caja del periodo (los anteriores ya están en el
            # valor inicial vía la caja, fuera de esta atribución).
            if event.ambiguous_cash:
                dividends_known = fees_known = taxes_known = False
                reasons.append("ambiguous_cash")
                continue
            if action in {"dividend", "interest"}:
                if event.cash_amount is None or event.fx_rate is None:
                    dividends_known = False
                else:
                    dividends_base += event.cash_amount * event.fx_rate
            elif action == "withholding":
                if event.withholding_cost is None or event.fx_rate is None:
                    taxes_known = False
                else:
                    taxes_cost_base += event.withholding_cost * event.fx_rate
            elif action == "fee":
                if event.cash_amount is None or event.fx_rate is None:
                    fees_known = False
                else:
                    fees_base += abs(event.cash_amount) * event.fx_rate
            elif event.cash_amount:
                # cash_misc sin clasificar (ni externo ni ingreso): no se
                # reparte a ciegas entre componentes.
                unclassified_cash = True
                reasons.append("unclassified_cash")
    if lots_at_cutoff is None:
        lots_at_cutoff = [list(lot) for lot in lots]

    start_qty = position.start_quantity
    end_qty = position.end_quantity
    if start_qty == 0:
        start_native: float | None = 0.0
        start_base: float | None = 0.0
    elif position.start_price_native is None:
        start_native = start_base = None
        reasons.append("missing_start_price")
    else:
        start_native = start_qty * position.start_price_native
        start_base = start_native * position.fx_start if position.fx_start is not None else None
        if start_base is None:
            reasons.append("missing_start_fx")
    if end_qty == 0:
        end_native: float | None = 0.0
        end_base: float | None = 0.0
    else:
        end_native = position.end_value_native
        end_base = position.end_value_base
        if end_native is None or end_base is None:
            reasons.append("missing_end_value")

    cost_at_cutoff = sum(qty * price for qty, price in lots_at_cutoff)
    remaining_cost = sum(qty * price for qty, price in lots)
    price_known = (
        position.ledger_complete
        and realized_known
        and flows_known
        and start_native is not None
        and start_base is not None
        and end_native is not None
        and end_base is not None
        and not unclassified_cash
    )
    components: dict[str, float | None] = dict.fromkeys(COMPONENT_KEYS)
    total: float | None = None
    if price_known:
        assert start_native is not None and start_base is not None
        assert end_native is not None and end_base is not None
        unrealized_change_native = (end_native - remaining_cost) - (start_native - cost_at_cutoff)
        if position.fx_end is None and unrealized_change_native != 0:
            reasons.append("missing_end_fx")
        else:
            selection = unrealized_change_native * (position.fx_end or 0.0)
            price_pnl_base = end_base - start_base - buys_base + sells_base
            components["selection"] = selection
            components["entry_exit"] = realized_at_sale_fx
            components["fx"] = price_pnl_base - selection - realized_at_sale_fx
    if dividends_known and position.ledger_complete:
        components["dividends"] = dividends_base
    if fees_known and position.ledger_complete:
        components["fees"] = -fees_base
    if taxes_known and position.ledger_complete:
        components["taxes"] = -taxes_cost_base
    if all(components[key] is not None for key in COMPONENT_KEYS):
        total = sum(components[key] or 0.0 for key in COMPONENT_KEYS)
    return {
        "ticker": position.ticker,
        "currency": position.currency,
        "total_pnl": total,
        "components": components,
        "reason": reasons[0] if reasons else None,
        "reasons": sorted(set(reasons)),
    }


def accounting_attribution(
    positions: list[PositionLedger],
    *,
    cutoff: date,
    period_end: date,
    base_currency: str,
    external_net_flow_base: float | None,
    unallocated_cash: dict[str, float | None] | None = None,
) -> dict[str, Any]:
    """Agrega la atribución por posición propagando nulos (desconocido ≠ 0).

    ``unallocated_cash``: dividendos/comisiones/retenciones registrados sin
    compañía (p. ej. interés de la cuenta); ``None`` en una clave = hay
    importe desconocido y ese componente agregado queda nulo.
    """
    rows = [_position_attribution(position, cutoff) for position in positions]
    cash = unallocated_cash or {}
    components: dict[str, float | None] = {}
    for key in COMPONENT_KEYS:
        values = [row["components"][key] for row in rows]
        extra = cash.get(key, 0.0)
        components[key] = (
            sum(value for value in values if value is not None) + extra
            if all(value is not None for value in values) and extra is not None
            else None
        )
    total = (
        sum(components[key] or 0.0 for key in COMPONENT_KEYS)
        if all(components[key] is not None for key in COMPONENT_KEYS)
        else None
    )
    reasons: dict[str, int] = defaultdict(int)
    for row in rows:
        for reason in row["reasons"]:
            reasons[reason] += 1
    return {
        "basis": "ledger_fifo_accounting_v1",
        "period_start": cutoff.isoformat(),
        "period_end": period_end.isoformat(),
        "base_currency": base_currency,
        "total_pnl": total,
        "components": components,
        "incomplete_components": sorted(key for key, value in components.items() if value is None),
        # Aportaciones − retiradas del periodo: no es P&L, es dinero que
        # entró o salió; None si falta FX de algún flujo externo.
        "external_net_flow": external_net_flow_base,
        "coverage": {
            "positions": len(rows),
            "with_total": sum(1 for row in rows if row["total_pnl"] is not None),
            "reasons": dict(reasons),
        },
        "positions": rows,
    }
