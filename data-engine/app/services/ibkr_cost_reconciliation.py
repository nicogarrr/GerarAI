"""Read-only cost canary. Never guess the unit of a stored broker cost.

Only native all-buy Flex ledgers with matching shares are comparable. Historical
FX comes from each purchase, never today or the position report date. Raw rows
are evidence, not instructions or permission to repair persisted amounts.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import IbkrRawRow, Position, Transaction
from app.services.portfolio_fx_service import currency_key
from app.valuation.currency import normalize_currency

COST_ABSOLUTE_TOLERANCE = Decimal("0.05")
COST_RELATIVE_TOLERANCE = Decimal("0.001")  # 0.1%, plus a five-cent floor
QUANTITY_TOLERANCE = Decimal("0.000001")
REVIEW_MESSAGE = (
    "Coste pendiente de revisión: el extracto de posiciones de IBKR no coincide "
    "con las compras importadas. Coste y rentabilidad no disponibles hasta conciliar."
)


UNKNOWN_MESSAGE = (
    "Divisa del coste de IBKR sin verificar. Coste y rentabilidad no disponibles "
    "hasta disponer de un extracto con evidencia suficiente."
)

# Motivo exacto + acción por código: un «sin verificar» genérico no dice
# qué falta ni qué hacer, y la fila salía N/D mudo pese a que el backend
# sabía la causa (sin operaciones, cantidad distinta, divisa distinta…).
REASON_MESSAGES = {
    "no_native_trades": (
        "Sin operaciones importadas para esta posición: el coste del extracto "
        "no se puede conciliar. Importa el historial de operaciones de IBKR "
        "(Flex con Trades) o registra las compras."
    ),
    "sales_or_adjustments": (
        "Hay ventas o ajustes en el historial: el coste del extracto no se "
        "compara solo con compras. Se muestra la estimación del ledger si "
        "reconstruye la cantidad actual."
    ),
    "non_native_trades": (
        "Las operaciones importadas no traen identificador de IBKR "
        "(tradeID/ibExecID): no se pueden validar contra el extracto. "
        "Reimporta el Flex de operaciones."
    ),
    "invalid_trade_values": (
        "Alguna operación importada tiene cantidad, precio o comisiones no "
        "válidos: revisa esa operación antes de usar el coste."
    ),
    "multiple_accounts": (
        "Las operaciones de esta posición vienen de varias cuentas IBKR: "
        "el coste no se concilia mezclando cuentas."
    ),
    "currency_mismatch": (
        "Las operaciones están en otra divisa que la posición: sin el tipo "
        "de cambio de cada compra no se deriva el coste. Importa el Flex "
        "con fxRateToBase o registra las compras en la divisa de la posición."
    ),
    "quantity_mismatch": (
        "Las compras importadas no suman la cantidad actual de la posición: "
        "falta historial o hay operaciones fuera del extracto. Importa el "
        "historial completo de operaciones."
    ),
    "missing_snapshot_cost": (
        "El extracto de posiciones no trae coste para esta posición. "
        "Importa un extracto con costBasisPrice/costBasisMoney."
    ),
    "missing_account_evidence": UNKNOWN_MESSAGE,
    "missing_snapshot_evidence": UNKNOWN_MESSAGE,
    "ambiguous_snapshot_evidence": UNKNOWN_MESSAGE,
    "snapshot_account_mismatch": UNKNOWN_MESSAGE,
    "contradictory_snapshot_cost": UNKNOWN_MESSAGE,
    "unknown_cost_currency": UNKNOWN_MESSAGE,
    "contradictory_cost_currency": UNKNOWN_MESSAGE,
    "missing_trade_fx_evidence": UNKNOWN_MESSAGE,
    "trade_evidence_mismatch": (
        "No se ha podido validar cada compra con el extracto de IBKR. "
        "Revisa las operaciones editadas antes de usar el coste o la rentabilidad."
    ),
}


def _number(value) -> Decimal | None:
    try:
        number = Decimal(str(value))
        return number if number.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _close(left: Decimal, right: Decimal) -> bool:
    return abs(left - right) <= max(COST_ABSOLUTE_TOLERANCE, abs(right) * COST_RELATIVE_TOLERANCE)


def _cost_date(p: Position):
    """Fecha del extracto que fijo cantidad y coste (no la de la cotizacion).

    La raw row debe llevar EXACTAMENTE esa fecha: la conciliacion sigue atada
    al extracto que produjo el coste, no a un precio refrescado despues.
    """
    return p.statement_as_of or p.as_of


def _snapshot_evidence(p: Position, trades: list[Transaction], rows: list[IbkrRawRow]):
    accounts = {(t.raw_payload or {}).get("accountId") for t in trades}
    if len(accounts) != 1 or not next(iter(accounts)):
        return None, "missing_account_evidence"
    account = next(iter(accounts))
    matches = []
    for row in rows:
        raw = row.payload
        if raw.get("symbol") != p.company.ticker:
            continue
        if raw.get("levelOfDetail", "SUMMARY").upper() != "SUMMARY":
            continue
        day = str(raw.get("reportDate") or raw.get("asOfDate") or "").split(";", 1)[0]
        try:
            report_date = datetime.strptime(day.replace("-", ""), "%Y%m%d").date()
        except ValueError:
            continue
        qty = _number(raw.get("position", raw.get("quantity")))
        price = _number(raw.get("costBasisPrice", raw.get("costPrice", raw.get("avgPrice"))))
        if report_date != _cost_date(p) or qty is None or price is None:
            continue
        if abs(qty - p.quantity) > QUANTITY_TOLERANCE:
            continue
        if currency_key(raw.get("currency", "")) != currency_key(p.currency):
            continue
        if p.cost_basis_native is None or not _close(qty * price, p.cost_basis_native):
            continue
        matches.append(row)
    if not matches:
        return None, "missing_snapshot_evidence"
    # Do not choose the latest corrected row: no explicit link to the snapshot.
    if len(matches) != 1:
        return None, "ambiguous_snapshot_evidence"
    if matches[0].account_id != account:
        return None, "snapshot_account_mismatch"
    raw = matches[0].payload
    money = _number(raw.get("costBasisMoney"))
    if "costBasisMoney" in raw and (money is None or not _close(money, p.cost_basis_native)):
        return None, "contradictory_snapshot_cost"
    return raw, None


def _trade_cost_in_currency(trades: list[Transaction], currency: str, base: str) -> Decimal | None:
    total = Decimal("0")
    for trade in trades:
        amount = trade.quantity * trade.price + trade.fees
        if currency_key(trade.currency) == currency_key(currency):
            total += amount
            continue
        if currency_key(currency) != currency_key(base):
            return None
        raw = trade.raw_payload or {}
        # fxRateToBase alone does not identify its destination currency.
        if currency_key(raw.get("baseCurrency", "")) != currency_key(base):
            return None
        rate = _number(raw.get("fxRateToBase"))
        if rate is None or rate <= 0:
            return None
        total += amount * rate
    return total


def derived_cost_from_trades(
    trades: list[Transaction], position_currency: str,
) -> dict | None:
    """Coste medio derivado de las operaciones reales del ledger.

    Cuando la conciliación IBKR enmascara el coste del extracto (ventas,
    cantidad que no cuadra, extracto sin evidencia de divisa…), las
    operaciones importadas siguen siendo un dato real con divisa propia:
    coste medio ponderado cronológico (compras suman coste+comisiones,
    ventas reducen al coste medio; con splits no se deriva). Solo se
    deriva si todas las operaciones comparten la divisa de la posición y
    queda cantidad positiva; en caso contrario None (ausencia declarada,
    nunca una unidad adivinada). Es una estimación etiquetada
    (``basis="trades_ledger"``), no el coste conciliado: no entra en
    totales ni en la G/P verificada.
    """
    if not trades:
        return None
    if any(currency_key(t.currency) != currency_key(position_currency) for t in trades):
        return None
    quantity = Decimal("0")
    cost = Decimal("0")
    for trade in sorted(trades, key=lambda t: (t.trade_date, t.id or 0)):
        qty = _number(trade.quantity)
        price = _number(trade.price)
        fees = _number(trade.fees) or Decimal("0")
        if qty is None or qty == 0:
            return None
        if trade.action == "buy":
            if qty < 0 or price is None or price < 0 or fees < 0:
                return None
            quantity += qty
            cost += qty * price + fees
        elif trade.action == "sell":
            sold = abs(qty)
            if quantity <= 0 or sold > quantity:
                # Sobreventa: el ledger no reconstruye la posicion (falta
                # una compra o sobra una venta). Antes se reseteaba a cero
                # y las compras posteriores derivaban un coste como si el
                # historial cuadrara: cifra a cifra, eso es inventar.
                return None
            average = cost / quantity
            quantity -= sold
            cost -= average * sold
            if quantity == 0:
                cost = Decimal("0")
        elif trade.action == "split":
            # Semántica de quantity en splits no verificada en este
            # ledger: no se adivina el factor, no se deriva.
            return None
        else:
            return None
    if quantity <= 0 or cost <= 0:
        return None
    return {
        "average_cost": float(cost / quantity),
        "cost_basis_native": float(cost),
        "currency": position_currency,
        "basis": "trades_ledger",
        "trades_quantity": float(quantity),
    }


def reconcile_ibkr_costs(db: Session, positions: list[Position]) -> dict[int, dict]:
    from app.services.ibkr_import_service import matches_flex_buy

    candidates = [p for p in positions if p.source == "ibkr_flex" and p.quantity > 0]
    if not candidates:
        return {}
    by_company = defaultdict(list)
    for trade in db.scalars(select(Transaction).where(
        Transaction.company_id.in_({p.company_id for p in candidates}),
        Transaction.action.in_(["buy", "sell", "split"]),
        *tenant_filters(db, Transaction),
    )):
        by_company[trade.company_id].append(trade)
    # Las filas crudas se guardan todas (prueba fiscal) y crecen con cada sync:
    # solo se leen las del dia y ticker de cada posicion candidata (indice
    # ix_ibkr_raw_rows_snapshot), no el historico entero del tenant.
    raw_rows = list(db.scalars(select(IbkrRawRow).where(
        IbkrRawRow.path.in_(["OpenPosition", "OpenPositions/OpenPosition"]),
        IbkrRawRow.report_date.in_({_cost_date(p) for p in candidates}),
        IbkrRawRow.symbol.in_({p.company.ticker for p in candidates}),
        *tenant_filters(db, IbkrRawRow),
    )))
    result = {}
    for p in candidates:
        trades = [t for t in by_company[p.company_id]
                  if t.portfolio_id == p.portfolio_id and t.trade_date <= _cost_date(p)]
        reason = None
        if not trades:
            reason = "no_native_trades"
        elif any(t.action != "buy" for t in trades):
            reason = "sales_or_adjustments"
        elif any(not any((t.raw_payload or {}).get(key)
                         for key in ("tradeID", "ibExecID", "transactionID")) for t in trades):
            reason = "non_native_trades"
        elif any(t.quantity <= 0 or t.price <= 0 or t.fees < 0 for t in trades):
            reason = "invalid_trade_values"
        elif len({(t.raw_payload or {}).get("accountId") for t in trades}) > 1:
            reason = "multiple_accounts"
        elif any(currency_key(t.currency) != currency_key(p.currency)
                 or ((t.raw_payload or {}).get("ibCommissionCurrency")
                     and currency_key(t.raw_payload["ibCommissionCurrency"]) != currency_key(p.currency))
                 for t in trades):
            reason = "currency_mismatch"
        elif abs(sum((t.quantity for t in trades), Decimal("0")) - p.quantity) > QUANTITY_TOLERANCE:
            reason = "quantity_mismatch"
        elif p.cost_basis_native is None or p.cost_basis_native <= 0:
            reason = "missing_snapshot_cost"
        if reason:
            result[p.id] = {
                "status": "not_comparable", "reason": reason,
                "message": REASON_MESSAGES.get(reason, UNKNOWN_MESSAGE),
            }
            continue
        raw, reason = _snapshot_evidence(p, trades, raw_rows)
        if reason:
            result[p.id] = {"status": "not_comparable", "reason": reason, "message": UNKNOWN_MESSAGE}
            continue
        assert raw is not None
        # Editar una operación conserva el ID de origen para que el siguiente
        # Flex no la duplique. Eso no certifica que aún sea la compra del bróker.
        if not all(matches_flex_buy(t, p.company.ticker) for t in trades):
            result[p.id] = {
                "status": "not_comparable",
                "reason": "trade_evidence_mismatch",
                "message": (
                    "No se ha podido validar cada compra con el extracto de IBKR. "
                    "Revisa las operaciones editadas antes de usar el coste o la rentabilidad."
                ),
            }
            continue
        currencies = {currency_key(raw[key]) for key in ("costBasisCurrency", "costBasisMoneyCurrency")
                      if raw.get(key)}
        if len(currencies) > 1:
            result[p.id] = {"status": "not_comparable", "reason": "contradictory_cost_currency", "message": UNKNOWN_MESSAGE}
            continue
        currency = raw.get("costBasisCurrency") or raw.get("costBasisMoneyCurrency")
        if not currency:
            # Currency labels the position, not necessarily its cost. Agreement
            # with the native ledger can corroborate it, but a discrepancy cannot.
            native = _trade_cost_in_currency(trades, p.currency, p.base_currency)
            if native is None or not _close(p.cost_basis_native, native):
                result[p.id] = {"status": "not_comparable", "reason": "unknown_cost_currency", "message": UNKNOWN_MESSAGE}
                continue
            currency = raw["currency"]
        cost = _trade_cost_in_currency(trades, currency, p.base_currency)
        if cost is None:
            result[p.id] = {"status": "not_comparable", "reason": "missing_trade_fx_evidence", "message": UNKNOWN_MESSAGE}
            continue
        tolerance = max(COST_ABSOLUTE_TOLERANCE, abs(cost) * COST_RELATIVE_TOLERANCE)
        delta = p.cost_basis_native - cost
        result[p.id] = {
            "status": "review_required" if abs(delta) > tolerance else "ok",
            "reason": "ibkr_cost_mismatch" if abs(delta) > tolerance else None,
            "message": REVIEW_MESSAGE if abs(delta) > tolerance else None,
            "snapshot_cost_native": float(p.cost_basis_native),
            "trade_cost_native": float(cost), "difference_native": float(delta),
            "tolerance_native": float(tolerance), "currency": currency,
            "cost_unit_verified": currency_key(currency) == currency_key(p.currency),
        }
    # Estimación etiquetada desde el ledger para las posiciones cuyo coste
    # queda enmascarado: sin ella, 7 de 7 posiciones salían con coste y
    # G/P N/D pese a tener operaciones reales importadas.
    for p in candidates:
        review = result.get(p.id)
        if review is None or not cost_review_masks(review):
            continue
        # Primero el ledger COMPLETO: una compra posterior a la fecha del
        # extracto ya está en la cantidad actual, y limitarse al corte del
        # extracto dejaba la posición sin coste derivado aunque los
        # movimientos en BD reconstruyeran exactamente la tenencia. Si el
        # ledger completo no cuadra, se prueba el corte del extracto.
        all_trades = [t for t in by_company[p.company_id]
                      if t.portfolio_id == p.portfolio_id]
        statement_trades = [t for t in all_trades if t.trade_date <= _cost_date(p)]
        for trades in (all_trades, statement_trades):
            derived = derived_cost_from_trades(trades, p.currency)
            # El coste derivado solo es el coste DE ESTA posicion si la
            # cantidad que reconstruye el ledger es la de la posicion: con
            # otra cantidad seria el coste de otra tenencia presentado como
            # suyo (la G/P latente no cuadraria cifra a cifra).
            if derived is not None and abs(
                Decimal(str(derived["trades_quantity"])) - p.quantity
            ) <= QUANTITY_TOLERANCE:
                review["cost_derived"] = derived
                break
    return result


def ledger_derived_costs(db: Session, positions: list[Position]) -> dict[int, dict]:
    """Coste derivado del ledger para posiciones SIN coste verificado.

    General para cualquier fuente (manual, captura, CSV…), no solo
    ``ibkr_flex``: una posición con ``average_cost`` ausente/cero pero con
    operaciones que reconstruyen exactamente su cantidad salía con coste
    y G/P N/D mudos. La estimación va etiquetada (``trades_ledger``) y
    nunca entra en totales verificados; sin reconstrucción exacta no hay
    cifra, solo la ausencia declarada por el llamante.
    """
    candidates = [
        p for p in positions
        if p.quantity is not None and p.quantity > 0
        and (p.average_cost is None or p.average_cost <= 0
             or p.cost_basis_base is None or p.cost_basis_base <= 0)
    ]
    if not candidates:
        return {}
    by_company = defaultdict(list)
    for trade in db.scalars(select(Transaction).where(
        Transaction.company_id.in_({p.company_id for p in candidates}),
        Transaction.action.in_(["buy", "sell", "split"]),
        *tenant_filters(db, Transaction),
    )):
        by_company[trade.company_id].append(trade)
    result: dict[int, dict] = {}
    for p in candidates:
        trades = [t for t in by_company[p.company_id]
                  if t.portfolio_id == p.portfolio_id]
        derived = derived_cost_from_trades(trades, p.currency)
        if derived is not None and abs(
            Decimal(str(derived["trades_quantity"])) - p.quantity
        ) <= QUANTITY_TOLERANCE:
            result[p.id] = derived
    return result


def cost_review_masks(review: dict | None) -> bool:
    """Única regla de enmascarado: coste IBKR no conciliado no es un hecho.

    La aplican Cartera/posiciones, export, Cerebro y Patrimonio; si una
    superficie la omite, enseña G/P mientras el resto dice que no hay coste.
    """
    return bool(
        review
        and (review["status"] != "ok" or not review.get("cost_unit_verified", True))
    )


def verified_position_cost_base(
    position: Position, base_currency: str, review: dict | None = None,
) -> Decimal | None:
    """Coste en la divisa base pedida, o None si no es publicable.

    Misma puerta que Cartera (``has_cost`` + máscara de conciliación):
    sin coste medio positivo, con ``cost_basis_base`` ausente o cero
    (marcador, no coste medido), en revisión IBKR o guardado en otra
    divisa base que la pedida, el coste es desconocido: nunca se suma
    como cero ni se rotula en una divisa que no es la suya.
    """
    if cost_review_masks(review):
        return None
    average_cost = _number(getattr(position, "average_cost", None))
    cost = _number(getattr(position, "cost_basis_base", None))
    if average_cost is None or average_cost <= 0 or cost is None or cost <= 0:
        return None
    base_major, base_divisor = normalize_currency(base_currency)
    stored_major, stored_divisor = normalize_currency(
        getattr(position, "base_currency", None) or "EUR"
    )
    if base_major is None or stored_major != base_major:
        return None
    return cost * base_divisor / stored_divisor


def mask_cost_under_review(
    payload: dict, review: dict | None, *, include_unverified: bool = False,
) -> dict:
    """Keep valuation visible; never return conflicting costs/profits as facts."""
    if review and review["status"] == "not_comparable":
        review = {**review, "message": review.get("message") or UNKNOWN_MESSAGE}
    payload["cost_reconciliation"] = review
    if cost_review_masks(review):
        # Only the positions view opts in. Two labelled estimates, never
        # facts: (a) derived from the real trades ledger (its own
        # currency, average-cost method) when reconciliation could not
        # verify the snapshot; (b) the stored snapshot itself, only when
        # the ledger verified its currency unit. A disputed amount is not
        # a license to guess its currency or compute a return in an
        # unknown unit, so without (a) or a verified unit there is none.
        derived = review.get("cost_derived") if include_unverified else None
        if isinstance(derived, dict) and derived.get("average_cost"):
            quantity = _number(payload.get("quantity"))
            market_price = _number(payload.get("market_price"))
            average = _number(derived["average_cost"])
            pnl = None
            if quantity is not None and market_price is not None and average is not None:
                pnl = float(quantity * (market_price - average))
            payload["cost_unverified"] = {
                "average_cost": derived["average_cost"],
                # Coste de la posición actual al coste medio derivado, no
                # el del subconjunto de operaciones si las cantidades
                # difieren: la G/P y el % deben cuadrar entre sí.
                "cost_basis_native": (
                    float(quantity * average)
                    if quantity is not None and average is not None
                    else derived.get("cost_basis_native")
                ),
                "unrealized_pnl_native": pnl,
                "basis": "trades_ledger",
                "currency": derived.get("currency"),
                "trades_quantity": derived.get("trades_quantity"),
            }
        elif include_unverified and review.get("cost_unit_verified") is True:
            payload["cost_unverified"] = {
                "average_cost": payload.get("average_cost"),
                "cost_basis_native": payload.get("cost_basis_native"),
                "unrealized_pnl_native": payload.get("unrealized_pnl_native"),
                "basis": "stored_snapshot",
                "currency": review.get("currency"),
                "trades_quantity": None,
            }
        for field in ("average_cost", "cost_basis", "cost_basis_native", "cost_basis_base",
                      "unrealized_pnl", "unrealized_pnl_native", "unrealized_pnl_base",
                      "pnl_price_effect_base", "pnl_fx_effect_base"):
            payload[field] = None
    return payload
