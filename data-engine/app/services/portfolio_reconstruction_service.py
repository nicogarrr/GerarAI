"""Reconstruccion del valor historico diario de la cartera de valores.

El libro solo cubre una ventana reciente (en produccion desde el 8-oct), asi que
la reconstruccion arranca en la primera operacion: la cantidad inicial de cada
valor se deriva como posicion guardada menos el neto del libro (supone que no
hubo otras operaciones fuera del libro). Esa derivacion no es verificable por
si misma; la verificacion independiente es comparar el valor reconstruido del
ultimo dia con el valor guardado de las posiciones (`end_value_check`).

Los snapshots diarios solo valoran un dia si las posiciones se importaron ESE
dia, asi que no forman una serie continua. Esta reconstruccion usa el libro de
operaciones (cantidad en cada fecha) x precio de cierre del dia x FX del dia.

Alcance declarado (se devuelve en `scope` y `accounting`):

- **Contabilidad completa** (`full_accounting_cash_dividends_fees_fx_margin`)
  cuando el libro es de CUENTA: hay aportaciones/retiradas externas
  registradas (misma evidencia que la perspectiva ``account`` del XIRR),
  hay saldo de caja guardado con fecha no anterior al ultimo movimiento y
  ningun movimiento de caja es ambiguo. Entonces el valor diario es el NAV
  contable: posiciones (largos y cortos) + caja por divisa convertida al FX
  del dia (la caja negativa es deuda de margen y resta). Compras, ventas,
  dividendos, intereses, comisiones, retenciones y conversiones de divisa
  son movimientos INTERNOS (mueven caja/posiciones; su efecto en el NAV es
  rentabilidad: un dividendo suma, una comision o el interes de margen
  resta, el FX de la caja extranjera suma o resta). Solo las aportaciones
  y retiradas externas se descuentan del retorno del dia, convertidas al
  FX de su fecha, con convencion de cierre del dia.
  La caja inicial por divisa se deriva como saldo guardado menos el neto
  del libro (mismo supuesto declarado que la cantidad inicial: un
  movimiento fuera del libro queda absorbido en la caja inicial y su
  rentabilidad no se ve; la verificacion independiente sigue siendo el
  valor de posiciones del ultimo dia contra el guardado, dentro del NAV).
- **Solo posiciones** (`positions_only_no_cash_no_dividends`), el alcance
  historico, cuando falta esa evidencia (sin caja guardada, sin flujos
  externos registrados, caja anterior al ultimo movimiento o movimientos
  ambiguos): los bloqueos se declaran en ``accounting.blockers`` y nunca se
  publica un NAV inventado. Los flujos de compra/venta (fees incluidas) se
  descuentan del retorno como hasta ahora.
- Un dia sin precio de cierre exacto o sin FX para alguna posicion o caja
  en cartera queda FUERA de la serie (no se rellena con el dia anterior);
  los flujos externos de los dias excluidos se acumulan al siguiente dia
  valorado.
- Si la cantidad inicial derivada es negativa sin corto guardado que la
  respalde, el NAV valorado es no positivo (rentabilidad no definida con
  patrimonio negativo) o el valor del ultimo dia difiere mas de un 3 % del
  guardado, el estado lo declara y no es usable.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CashBalance, Company, FxConversion, MarketPrice, Position, Transaction
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService, currency_key
from app.services.portfolio_ledger_service import BUY_ACTIONS, SELL_ACTIONS
from app.services.position_value import position_base_value
from app.services.price_units import price_unit_factor
from app.services.tax_report_service import (
    cash_amount,
    cash_quantity_is_canonical,
    withholding_cost,
)

_SAME_UNIT = (Decimal(1), Decimal(1))

METHOD = "ledger_reconstruction"
SCOPE_POSITIONS_ONLY = "positions_only_no_cash_no_dividends"
SCOPE_FULL_ACCOUNTING = "full_accounting_cash_dividends_fees_fx_margin"
#: Alcance historico; el alcance real de cada reconstruccion va en
#: ``Reconstruction.scope`` (puede ser el completo).
SCOPE = SCOPE_POSITIONS_ONLY

#: Tipo de CashTransaction de IBKR Flex para aportaciones y retiradas
#: externas (el importador las guarda como ``cash_misc`` con el atributo
#: crudo ``type`` en las filas antiguas; las nuevas ya son deposit/withdrawal).
_EXTERNAL_TRANSFER_TOKENS = ("deposit", "withdraw")
_DIVIDEND_ACTIONS = frozenset({"dividend", "div", "cash_dividend"})


def is_external_transfer(transaction: Any) -> bool:
    """True si la fila es una aportacion o retirada EXTERNA de la cuenta.

    Helper compartido con el XIRR de ``portfolio_intelligence_service``: la
    misma fila no puede ser externa para una rentabilidad e interna para
    la otra.
    """
    action = (transaction.action or "").lower()
    if action in {"deposit", "withdrawal"}:
        return True
    if action != "cash_misc":
        return False
    payload = transaction.raw_payload or {}
    kind = str(payload.get("type") or payload.get("transactionType") or "").lower()
    return any(token in kind for token in _EXTERNAL_TRANSFER_TOKENS)


def ledger_cash_effect(transaction: Any) -> tuple[Decimal, bool] | None:
    """Efecto en caja (importe nativo con signo, es_externo) de una fila.

    ``None`` = fila ambigua o desconocida: su efecto en caja no se puede
    declarar sin inventarlo y bloquea la contabilidad completa. Signos
    desde la CUENTA (la caja sube en positivo), misma convencion que el
    XIRR y el informe fiscal (helpers compartidos de ``tax_report_service``):

    - compra: -(cantidad x precio + comisiones); venta: +(cantidad x
      precio - comisiones). Internos: la caja se convierte en posicion.
    - dividendo/interes: importe con su signo (el interes de margen de
      IBKR llega negativo y resta). Interno.
    - comision suelta: siempre salida, llegue con el signo que llegue.
    - retencion: -``withholding_cost`` (una reversion suma).
    - deposito/retirada: externo, con signo de cuenta (el importador
      guarda la retirada en negativo y la manual en positivo: una
      retirada resta siempre).
    - ``cash_misc`` externo antiguo: importe con signo de cuenta.
    """
    action = (transaction.action or "").lower()
    fees = transaction.fees or Decimal("0")
    if action in BUY_ACTIONS:
        return -(transaction.quantity * transaction.price + fees), False
    if action in SELL_ACTIONS:
        return transaction.quantity * transaction.price - fees, False
    if action == "deposit":
        return abs(transaction.quantity * transaction.price), True
    if action == "withdrawal":
        return -abs(transaction.quantity * transaction.price), True
    if action in _DIVIDEND_ACTIONS or action in {"interest", "fee", "withholding", "cash_misc"}:
        # Fila cash no canonica (quantity fuera de {0, 1}): el importe es
        # ambiguo, igual que en XIRR/fiscal. No se declara.
        if not cash_quantity_is_canonical(transaction):
            return None
        if action in _DIVIDEND_ACTIONS or action == "interest":
            return cash_amount(transaction), False
        if action == "fee":
            return -abs(cash_amount(transaction)), False
        if action == "withholding":
            return -withholding_cost(transaction), False
        if is_external_transfer(transaction):
            return cash_amount(transaction), True
        return None
    return None

# closes(company_ids, desde) -> filas (company_id, date, close, quote_currency) o None.
ClosesProvider = Callable[[list[int], date], Iterable[tuple[Any, ...]] | None]


@dataclass
class Reconstruction:
    status: str
    series: list[dict[str, Any]] = field(default_factory=list)
    returns: dict[date, float] = field(default_factory=dict)
    excluded_days: list[dict[str, Any]] = field(default_factory=list)
    quantity_check: list[dict[str, Any]] = field(default_factory=list)
    price_check: dict[str, Any] = field(default_factory=dict)
    twr: float | None = None
    scope: str = SCOPE_POSITIONS_ONLY
    accounting: dict[str, Any] = field(default_factory=dict)

    @property
    def usable(self) -> bool:
        return self.status == "ok" and len(self.returns) >= 2

    @property
    def full_accounting(self) -> bool:
        return self.scope == SCOPE_FULL_ACCOUNTING

    def as_dict(self) -> dict[str, Any]:
        return {
            "method": METHOD,
            "scope": self.scope,
            "status": self.status,
            "days_valued": len(self.series),
            "days_excluded": len(self.excluded_days),
            "excluded_days": self.excluded_days[:30],
            "first_date": self.series[0]["date"] if self.series else None,
            "last_date": self.series[-1]["date"] if self.series else None,
            "twr": self.twr,
            "quantity_check": self.quantity_check,
            "price_check": self.price_check,
            "accounting": self.accounting,
        }


class PortfolioReconstructionService:
    def build(
        self,
        db: Session,
        *,
        start: date | None = None,
        rows: list[tuple[Position, Company]] | None = None,
        closes: ClosesProvider | None = None,
    ) -> Reconstruction:
        """``closes``: opcional, ``closes(company_ids, desde)`` devuelve las
        filas (company_id, date, close, quote_currency) de esas empresas desde
        esa fecha (las mismas que la consulta de abajo, en cualquier orden) o
        None para que se lean aqui. Lo usa /portfolio/intelligence para leer
        los cierres una sola vez por peticion."""
        fx = PortfolioFXService()
        base = fx.base_currency(db)
        all_transactions = list(
            db.scalars(select(Transaction).order_by(Transaction.trade_date, Transaction.id)).all()
        )
        transactions = [
            t
            for t in all_transactions
            if t.company_id is not None
            and (t.action or "").lower() in (BUY_ACTIONS | SELL_ACTIONS)
        ]
        if not transactions:
            return Reconstruction(status="no_transactions")
        # --- Contabilidad de caja: ¿el libro es de CUENTA? ---
        # Sin flujos externos registrados no hay evidencia de que la caja
        # guardada contenga el producto de las operaciones (una compra
        # manual no debita caja y una venta solo la acredita si se marco):
        # mezclar perspectivas contaba la caja dos veces o la inventaba,
        # el mismo error que el XIRR evita con su perspectiva ``account``.
        # Con esa evidencia, cada fila del libro tiene efecto en caja
        # declarado (``ledger_cash_effect``) y las conversiones de divisa
        # mueven caja entre divisas sin ser flujo externo.
        cash_rows = list(db.scalars(select(CashBalance)).all())
        fx_conversions = list(
            db.scalars(select(FxConversion).order_by(FxConversion.trade_date, FxConversion.id)).all()
        )
        blockers: list[str] = []
        # (fecha, clave divisa, divisa, efecto nativo, es_externo)
        cash_events: list[tuple[date, str, str, Decimal, bool]] = []
        external_flows = 0
        action_counts: dict[str, int] = defaultdict(int)
        for t in all_transactions:
            action = (t.action or "").lower()
            action_counts[action] += 1
            effect = ledger_cash_effect(t)
            if effect is None:
                blockers.append(f"ambiguous_cash_action:{action or 'empty'}:{t.id}")
                continue
            if action in (BUY_ACTIONS | SELL_ACTIONS) and t.company_id is None:
                # Compra/venta sin empresa: la caja se mueve pero el activo
                # no esta en la serie; el NAV caeria sin explicacion.
                blockers.append(f"trade_without_company:{t.id}")
                continue
            amount, is_external = effect
            external_flows += int(is_external)
            cash_currency = t.currency or "USD"
            cash_events.append(
                (t.trade_date, currency_key(cash_currency), cash_currency, amount, is_external)
            )
        for conversion in fx_conversions:
            action_counts["fx_conversion"] += 1
            if conversion.disposed_amount <= 0 or conversion.acquired_amount <= 0:
                blockers.append(f"fx_conversion_nonpositive_amount:{conversion.id}")
                continue
            cash_events.append(
                (
                    conversion.trade_date,
                    currency_key(conversion.disposed_currency),
                    conversion.disposed_currency,
                    -conversion.disposed_amount,
                    False,
                )
            )
            cash_events.append(
                (
                    conversion.trade_date,
                    currency_key(conversion.acquired_currency),
                    conversion.acquired_currency,
                    conversion.acquired_amount,
                    False,
                )
            )
        cash_events.sort(key=lambda event: event[0])
        if not cash_rows:
            blockers.append("no_cash_balance")
        if not external_flows:
            blockers.append("no_external_flows_recorded")
        cash_as_of = max((row.as_of for row in cash_rows if row.as_of is not None), default=None)
        last_movement = cash_events[-1][0] if cash_events else None
        if cash_rows and last_movement is not None and (cash_as_of is None or cash_as_of < last_movement):
            # El saldo guardado es anterior a movimientos del libro: derivar
            # la caja inicial desde el dejaria esos movimientos fuera del
            # saldo y la serie no reconciliaria con la caja real.
            blockers.append("cash_balance_stale_before_last_movement")
        full_accounting = not blockers
        scope = SCOPE_FULL_ACCOUNTING if full_accounting else SCOPE_POSITIONS_ONLY
        # Caja actual e inicial derivada por divisa (GBP y GBp no se mezclan:
        # la clave es la unidad monetaria, no el codigo a secas).
        current_cash: dict[str, Decimal] = defaultdict(Decimal)
        cash_currency_by_key: dict[str, str] = {}
        for row in cash_rows:
            key = currency_key(row.currency)
            current_cash[key] += row.balance or Decimal("0")
            cash_currency_by_key.setdefault(key, row.currency)
        opening_cash: dict[str, Decimal] = dict(current_cash)
        for _day, key, event_currency, amount, _is_external in cash_events:
            opening_cash[key] = opening_cash.get(key, Decimal("0")) - amount
            cash_currency_by_key.setdefault(key, event_currency)
        accounting: dict[str, Any] = {
            "mode": "full" if full_accounting else "positions_only",
            "blockers": blockers,
            "external_flows": external_flows,
            "cash_balance_as_of": cash_as_of.isoformat() if cash_as_of else None,
            "action_counts": dict(sorted(action_counts.items())),
            "opening_cash_native": (
                {
                    cash_currency_by_key[key]: float(amount)
                    for key, amount in sorted(opening_cash.items())
                }
                if full_accounting
                else {}
            ),
            "current_cash_native": {
                cash_currency_by_key[key]: float(amount)
                for key, amount in sorted(current_cash.items())
            },
        }
        held_positions = (
            [position for position, _ in rows] if rows is not None else list(db.scalars(select(Position)).all())
        )
        # Posiciones sin operaciones en el libro: cantidad constante en la ventana.
        ids: set[int] = {p.company_id for p in held_positions}
        currency: dict[int, str] = {p.company_id: (p.currency or "USD") for p in held_positions}
        for t in transactions:
            if t.company_id is not None:
                ids.add(t.company_id)
                # Solo como reserva para empresas sin posicion viva: la divisa
                # de la posicion manda; una pata del libro en otra divisa (el
                # broker la registro en EUR un titulo en USD) no puede pisarla
                # o los cierres dejan de casar con la unidad destino.
                currency.setdefault(t.company_id, (t.currency or "USD"))
        company_ids = sorted(ids)
        companies_by_id = {company.id: company for _, company in (rows or [])}
        missing = [cid for cid in company_ids if cid not in companies_by_id]
        if missing:
            companies_by_id.update({
                c.id: c for c in db.scalars(select(Company).where(Company.id.in_(missing))).all()
            })
        tickers = {cid: company.ticker for cid, company in companies_by_id.items()}

        # Cada flujo conserva la divisa de SU operacion: un libro con patas en
        # varias divisas no puede convertirse todo al tipo de la ultima.
        signed: list[
            tuple[date, int, Decimal, Decimal, str]
        ] = []  # fecha, company, dqty, flow nativo, divisa
        net: dict[int, Decimal] = defaultdict(Decimal)
        for t in transactions:
            action = (t.action or "").lower()
            gross = t.quantity * t.price
            fees = t.fees or Decimal("0")
            flow_currency = t.currency or "USD"
            if action in BUY_ACTIONS:
                signed.append((t.trade_date, t.company_id, t.quantity, gross + fees, flow_currency))
                net[t.company_id] += t.quantity
            else:
                signed.append((t.trade_date, t.company_id, -t.quantity, -(gross - fees), flow_currency))
                net[t.company_id] -= t.quantity

        positions = {p.company_id: p for p in held_positions}
        # Cantidad inicial derivada: posicion guardada menos neto del libro.
        opening: dict[int, Decimal] = {}
        quantity_check = []
        for company_id in company_ids:
            stored = positions.get(company_id)
            stored_qty = stored.quantity if stored is not None else Decimal("0")
            opening[company_id] = stored_qty - net[company_id]
            quantity_check.append(
                {
                    "ticker": tickers.get(company_id),
                    "opening_derived": float(opening[company_id]),
                    "ledger_net": float(net[company_id]),
                    "position": float(stored_qty),
                }
            )
        # Apertura negativa solo es coherente como corto anterior al libro
        # (posicion guardada tambien negativa); con posicion larga guardada
        # es un libro que no reconcilia, como hasta ahora.
        if any(
            opening[cid] < Decimal("-0.0001")
            and not (positions.get(cid) is not None and positions[cid].quantity < 0)
            for cid in company_ids
        ):
            return Reconstruction(
                status="negative_opening_quantity",
                quantity_check=quantity_check,
                scope=scope,
                accounting=accounting,
            )

        first_trade = signed[0][0]
        lower = max(start, first_trade) if start else first_trade
        warmup = first_trade - timedelta(days=7)
        # Cierres por dia y empresa (no por clave (empresa, dia)): el bucle
        # diario toma el dict del dia una vez y busca cada posicion por su id,
        # sin crear una tupla por posicion y dia; tampoco quedan ~cientos de
        # miles de tuplas vivas que el recolector de basura recorre.
        prices_by_day: dict[date, dict[int, Decimal]] = {}
        # Columnas, no entidades: son años de cierres por valor (decenas de
        # miles de filas) y construir un MarketPrice ORM por fila era el mayor
        # coste de la reconstruccion. MarketPrice no es de tenant.
        # La unidad depende de (empresa, unidad del cierre), no del valor: se
        # resuelve una vez por par y no por cada uno de los miles de cierres.
        unit_factors: dict[tuple[int, str | None], tuple[Decimal, Decimal] | None] = {}
        price_rows = closes(company_ids, warmup) if closes is not None else None
        if price_rows is None:
            price_rows = db.execute(
                select(
                    MarketPrice.company_id,
                    MarketPrice.date,
                    MarketPrice.close,
                    MarketPrice.quote_currency,
                ).where(MarketPrice.company_id.in_(company_ids), MarketPrice.date >= warmup)
            )
        for price_company_id, price_date, close, quote_currency in price_rows:
            if close and close > 0:
                company = companies_by_id.get(price_company_id)
                if company is None:
                    continue
                factor_key = (price_company_id, quote_currency)
                if factor_key in unit_factors:
                    factor = unit_factors[factor_key]
                else:
                    raw_factor = price_unit_factor(
                        quote_currency=quote_currency,
                        target_currency=currency[price_company_id],
                        company=company,
                    )
                    factor = (
                        None
                        if raw_factor is None
                        else (Decimal(raw_factor[0]), Decimal(raw_factor[1]))
                    )
                    unit_factors[factor_key] = factor
                if factor is not None:
                    day_prices = prices_by_day.get(price_date)
                    if day_prices is None:
                        day_prices = prices_by_day[price_date] = {}
                    if factor == _SAME_UNIT:
                        # x 1 / 1 es exacto: el mismo valor sin dos operaciones Decimal.
                        day_prices[price_company_id] = close
                    else:
                        # Mismas operaciones que price_in_currency (x destino / origen).
                        day_prices[price_company_id] = close * factor[0] / factor[1]
        # Splits APLICADOS (corporate_actions_service reescribe las patas a
        # terminos post-split: cantidad*ratio, precio/ratio): los cierres
        # crudos anteriores a la fecha efectiva hay que dividirlos por el
        # factor acumulado o la serie vale el doble antes del split y la TWR
        # inventa un salto (un 2:1 se leia como -50 % el dia del split). Los
        # splits ingeridos pero NO aplicados dejan patas y precios crudos:
        # ajustarlos romperia la coherencia.
        from app.models import CorporateAction
        from app.services.split_adjustment import cumulative_split_factor_after

        applied_events: dict[int, list[tuple[date, Decimal]]] = {}
        for action in db.scalars(
            select(CorporateAction).where(
                CorporateAction.company_id.in_(company_ids),
                CorporateAction.action_type.in_(["split", "reverse_split"]),
                CorporateAction.applied.is_(True),
            )
        ):
            if action.effective_date is not None and action.ratio is not None:
                applied_events.setdefault(action.company_id, []).append(
                    (action.effective_date, Decimal(str(action.ratio)))
                )
        if applied_events:
            prices_by_day = {
                day: {
                    cid: close / cumulative_split_factor_after(applied_events.get(cid, []), day)
                    for cid, close in day_prices.items()
                }
                for day, day_prices in prices_by_day.items()
            }
        days = sorted(d for d in prices_by_day if d >= warmup)
        fx_table = fx.fx_table(
            db,
            currencies=(
                set(currency.values())
                | {flow[4] for flow in signed}
                | {event[2] for event in cash_events}
                | set(cash_currency_by_key.values())
                | {base}
            ),
            base_currency=base,
            as_of_max=days[-1] if days else date.today(),
        )

        price_diffs = []
        for t in transactions:
            trade_day_prices = prices_by_day.get(t.trade_date)
            close = trade_day_prices.get(t.company_id) if trade_day_prices is not None else None
            if close and t.price and t.price > 0:
                price_diffs.append(abs(float(t.price / close - 1)))
        price_check = {
            "compared_trades": len(price_diffs),
            "median_abs_diff_vs_close": round(median(price_diffs), 4) if price_diffs else None,
            "max_abs_diff_vs_close": round(max(price_diffs), 4) if price_diffs else None,
        }

        qty: dict[int, Decimal] = defaultdict(Decimal, opening)
        cash_balances: dict[str, Decimal] = defaultdict(Decimal, opening_cash)
        index = 0
        cash_index = 0
        series: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        returns: dict[date, float] = {}
        # Solo-posiciones: flujo de compra/venta a descontar del retorno.
        # Contabilidad completa: solo el flujo EXTERNO se descuenta; el
        # resto ya esta dentro del NAV (caja <-> posicion, dividendo,
        # comision, retencion, conversion de divisa, interes de margen).
        pending_flow = Decimal("0")
        pending_external = Decimal("0")
        previous_value: Decimal | None = None
        previous_day: date | None = None
        base_row: dict[str, Any] | None = None
        nonpositive_nav = False
        min_cash_value: Decimal | None = None
        for day in days:
            while index < len(signed) and signed[index][0] <= day:
                _, company_id, dqty, flow, flow_currency = signed[index]
                qty[company_id] += dqty
                if not full_accounting:
                    rate_flow = PortfolioFXService.rate_from_table(
                        fx_table, quote_currency=flow_currency, base_currency=base, as_of=signed[index][0],
                        max_age_days=MAX_FX_AGE_DAYS,
                    )
                    if rate_flow is None:
                        return Reconstruction(
                            status="missing_fx_for_flow",
                            quantity_check=quantity_check,
                            price_check=price_check,
                            scope=scope,
                            accounting=accounting,
                        )
                    pending_flow += flow * rate_flow
                index += 1
            if full_accounting:
                while cash_index < len(cash_events) and cash_events[cash_index][0] <= day:
                    event_day, key, event_currency, amount, is_external = cash_events[cash_index]
                    cash_balances[key] += amount
                    if is_external:
                        rate_flow = PortfolioFXService.rate_from_table(
                            fx_table, quote_currency=event_currency, base_currency=base, as_of=event_day,
                            max_age_days=MAX_FX_AGE_DAYS,
                        )
                        if rate_flow is None:
                            return Reconstruction(
                                status="missing_fx_for_flow",
                                quantity_check=quantity_check,
                                price_check=price_check,
                                scope=scope,
                                accounting=accounting,
                            )
                        pending_external += amount * rate_flow
                    cash_index += 1
            # Largos y cortos: un corto es un pasivo y resta en el NAV (antes
            # se ignoraba y, con su producto en caja, el NAV salia inflado).
            held = [(cid, q) for cid, q in qty.items() if q != 0]
            day_prices = prices_by_day[day]
            positions_value = Decimal("0")
            reason = None
            # Un tipo por divisa y dia (no uno por posicion y dia).
            day_rates: dict[str, Decimal | None] = {}
            for cid, held_qty in held:
                close = day_prices.get(cid)
                cid_currency = currency[cid]
                if cid_currency not in day_rates:
                    day_rates[cid_currency] = PortfolioFXService.rate_from_table(
                        fx_table, quote_currency=cid_currency, base_currency=base, as_of=day,
                        max_age_days=MAX_FX_AGE_DAYS,
                    )
                rate = day_rates[cid_currency]
                if close is None:
                    reason = f"sin precio de cierre: {tickers.get(cid)}"
                    break
                if rate is None:
                    reason = f"sin FX {currency[cid]}/{base}: {tickers.get(cid)}"
                    break
                positions_value += held_qty * close * rate
            cash_value: Decimal | None = None
            cash_by_currency: list[dict[str, Any]] = []
            if reason is None and full_accounting:
                cash_value = Decimal("0")
                for key, balance in sorted(cash_balances.items()):
                    cash_currency = cash_currency_by_key[key]
                    if cash_currency not in day_rates:
                        day_rates[cash_currency] = PortfolioFXService.rate_from_table(
                            fx_table, quote_currency=cash_currency, base_currency=base, as_of=day,
                            max_age_days=MAX_FX_AGE_DAYS,
                        )
                    rate = day_rates[cash_currency]
                    if balance == 0:
                        # Saldo cero declarado por divisa (sin exigir FX):
                        # capture() compara contra la foto anterior y una
                        # divisa ausente pareceria un deposito fantasma.
                        cash_by_currency.append(
                            {
                                "currency": cash_currency,
                                "balance_native": 0.0,
                                "fx_rate": float(rate) if rate is not None else None,
                                "balance_base": 0.0,
                            }
                        )
                        continue
                    if rate is None:
                        # Sin FX de una caja con saldo (o deuda de margen en
                        # otra divisa) el NAV de ese dia no se declara.
                        reason = f"sin FX de caja {cash_currency}/{base}"
                        cash_value = None
                        cash_by_currency = []
                        break
                    cash_value += balance * rate
                    cash_by_currency.append(
                        {
                            "currency": cash_currency,
                            "balance_native": float(balance),
                            "fx_rate": float(rate),
                            "balance_base": float(round(balance * rate, 2)),
                        }
                    )
            if reason:
                excluded.append({"date": day.isoformat(), "reason": reason})
                continue
            value = positions_value + (cash_value or Decimal("0"))
            if full_accounting and cash_value is not None:
                min_cash_value = cash_value if min_cash_value is None else min(min_cash_value, cash_value)
            row = {
                "date": day.isoformat(),
                "value_base": float(round(value, 2)),
                "positions_value_base": float(round(positions_value, 2)),
                "cash_value_base": (
                    float(round(cash_value, 2)) if cash_value is not None else None
                ),
                "external_flow_base": float(round(pending_external, 2)),
                "cash_by_currency": cash_by_currency,
            }
            if day < lower:
                previous_value, previous_day = (value if value > 0 else None), day
                pending_flow = Decimal("0")
                pending_external = Decimal("0")
                row["external_flow_base"] = 0.0
                base_row = row
                if full_accounting and value <= 0:
                    nonpositive_nav = True
                continue
            if base_row is not None:
                series.append(base_row)
                base_row = None
            series.append(row)
            if full_accounting and value <= 0:
                nonpositive_nav = True
            if previous_value and previous_value > 0 and previous_day is not None:
                deducted = pending_external if full_accounting else pending_flow
                returns[day] = float((value - deducted) / previous_value - 1)
            previous_value = value if value > 0 else None
            previous_day = day
            pending_flow = Decimal("0")
            pending_external = Decimal("0")

        twr = None
        if returns and not nonpositive_nav:
            compound = 1.0
            for r in returns.values():
                compound *= 1 + r
            twr = compound - 1
        stored_positions = sum(
            (
                v
                for p in positions.values()
                if (v := position_base_value(p, base)) is not None
            ),
            Decimal("0"),
        )
        last_day = date.fromisoformat(series[-1]["date"]) if series else None
        if full_accounting:
            # La caja reconstruida del ultimo dia reconcilia por construccion
            # con el saldo guardado (caja inicial derivada, menos los
            # movimientos posteriores a la serie, que se declaran): la
            # verificacion independiente es el valor de POSICIONES dentro
            # del NAV, con el mismo 3 % de siempre sobre el total guardado.
            accounting["movements_after_last_valued_day"] = (
                sum(1 for event in cash_events if last_day is not None and event[0] > last_day)
            )
            accounting["min_cash_value_base"] = (
                float(round(min_cash_value, 2)) if min_cash_value is not None else None
            )
            accounting["max_margin_debt_base"] = (
                float(round(-min_cash_value, 2))
                if min_cash_value is not None and min_cash_value < 0
                else 0.0
            )
            accounting["end_cash_value_base"] = series[-1]["cash_value_base"] if series else None
            accounting.update(
                self._component_totals_base(
                    all_transactions,
                    fx_table=fx_table,
                    base=base,
                    through=last_day,
                )
            )
        stored_value = stored_positions
        if full_accounting and series:
            stored_value += Decimal(str(series[-1]["cash_value_base"] or 0))
        end_check: dict[str, Any] = {
            "reconstructed": None,
            "stored": float(stored_value),
            "diff_pct": None,
            "stored_positions": float(stored_positions),
            "reconstructed_positions": series[-1]["positions_value_base"] if series else None,
            "reconstructed_cash": series[-1]["cash_value_base"] if series else None,
        }
        status = "ok"
        if series and stored_value > 0:
            last_value = Decimal(str(series[-1]["value_base"]))
            diff = float(last_value / stored_value - 1)
            end_check.update(
                reconstructed=float(last_value),
                diff_pct=round(100 * diff, 2),
                last_date=series[-1]["date"],
            )
            if abs(diff) > 0.03:
                status = "end_value_mismatch"
        elif series:
            status = "end_value_unverifiable"
        if nonpositive_nav:
            # Patrimonio no positivo en algun dia valorado: la cadena TWR
            # no esta definida ahi y no se publica como si lo estuviera.
            status = "nonpositive_nav"
        price_check["end_value_check"] = end_check
        return Reconstruction(
            status=status,
            series=series,
            returns=returns,
            excluded_days=excluded,
            quantity_check=quantity_check,
            price_check=price_check,
            twr=twr,
            scope=scope,
            accounting=accounting,
        )

    @staticmethod
    def _component_totals_base(
        transactions: list[Transaction],
        *,
        fx_table: dict[tuple[str, str], list[tuple[date, Decimal]]],
        base: str,
        through: date | None,
    ) -> dict[str, float | None]:
        """Totales declarados en divisa base hasta el ultimo dia valorado.

        Cada componente se convierte al FX de su fecha; si a alguna fila le
        falta el tipo, ese total es ``None`` (no una suma parcial con
        aspecto de total). Comisiones = sueltas + las de compra/venta.
        """
        totals: dict[str, Decimal | None] = {
            "dividends_base": Decimal("0"),
            "interest_base": Decimal("0"),
            "fees_base": Decimal("0"),
            "withholding_base": Decimal("0"),
            "external_flows_base": Decimal("0"),
        }
        if through is None:
            return {key: None for key in totals}

        def add(key: str, amount: Decimal, currency: str, day: date) -> None:
            current = totals[key]
            if current is None:
                return
            rate = PortfolioFXService.rate_from_table(
                fx_table, quote_currency=currency, base_currency=base, as_of=day,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            totals[key] = None if rate is None else current + amount * rate

        for t in transactions:
            if t.trade_date > through:
                continue
            action = (t.action or "").lower()
            currency = t.currency or "USD"
            effect = ledger_cash_effect(t)
            if effect is not None and effect[1]:
                add("external_flows_base", effect[0], currency, t.trade_date)
            if action in _DIVIDEND_ACTIONS:
                add("dividends_base", cash_amount(t), currency, t.trade_date)
            elif action == "interest":
                add("interest_base", cash_amount(t), currency, t.trade_date)
            elif action == "fee":
                add("fees_base", abs(cash_amount(t)), currency, t.trade_date)
            elif action == "withholding":
                add("withholding_base", withholding_cost(t), currency, t.trade_date)
            if action in (BUY_ACTIONS | SELL_ACTIONS) and t.fees:
                add("fees_base", t.fees, currency, t.trade_date)
        return {
            key: (float(round(value, 2)) if value is not None else None)
            for key, value in totals.items()
        }
