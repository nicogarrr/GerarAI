"""Patrimonio financiero consolidado multibróker y decisiones sobre él.

Cierra cinco huecos que antes vivían dispersos o no existían:

1. Consolidación multibróker: la misma empresa en varios brókers/carteras
   se suma una sola vez, con el desglose por fuente que la compone.
2. Patrimonio global financiero: posiciones + caja - deuda de margen,
   concentración (HHI), exposición por divisa/sector/bróker y cobertura.
   La deuda, los inmuebles y la cripto declarados a mano
   (manual_net_worth_items) se suman aparte como patrimonio personal
   DECLARADO y sin verificar, con su fecha; sin partidas declaradas salen
   SIN_DATOS, nunca como cero, y el total financiero no los incluye.
3. Rebalanceo inteligente: objetivos del plan de inversión (ticker/sector),
   banda de tolerancia, reserva de liquidez, operación mínima, comisiones
   declaradas por el usuario, coste fiscal estimado de vender (escenario
   IRPF del ahorro si la base es EUR y el coste se conoce; si no, SIN_DATOS)
   y liquidez por volumen medio (días para operar al 10 % del volumen).
   Prioriza vender primero lo de menor ganancia latente. No ejecuta nada.
4. Previsión de ingresos: dividendos proyectados (servicio existente,
   INFERIDO) + intereses de caja con tipo conocido, con escenarios de
   recorte de dividendo y de bajada de tipos. Sin tipo conocido no se
   inventa interés: la caja sale listada como sin datos.
5. Decisiones reales vs alternativas: cada compra/venta guardada contra
   «mantener la caja» (compra) o «no vender» (venta), con dividendos
   cobrados/perdidos desde la operación y precio actual guardado. Sin
   precio comparable, con split posterior o divisa distinta: SIN_DATOS
   con motivo, nunca una cifra fabricada.

Nada de esto es asesoramiento financiero ni fiscal: es investigación
sobre los datos guardados del propio usuario, con supuestos a la vista.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.models.entities import (
    CashBalance,
    Company,
    CorporateAction,
    DividendRecord,
    InvestmentPlan,
    ManualNetWorthItem,
    MarketPrice,
    Portfolio,
    Position,
    Transaction,
)
from app.services.dividend_projection_service import DividendProjectionService
from app.services.ibkr_cost_reconciliation import (
    reconcile_ibkr_costs,
    verified_position_cost_base,
)
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService
from app.services.portfolio_ledger_service import trade_price_fallback_marks
from app.services.position_value import position_base_value
from app.services.tax_irpf_filing import calculate_savings_tax

ZERO = Decimal("0")
#: Participación máxima supuesta del volumen diario al estimar días de
#: ejecución. Es un supuesto declarado, no un dato de mercado.
PARTICIPATION = Decimal("0.10")
PRICE_STALE_DAYS = 30
BUY_ACTIONS = {"buy", "compra"}
SELL_ACTIONS = {"sell", "venta"}

DISCLAIMER = (
    "Investigación sobre tus datos guardados, no asesoramiento financiero "
    "ni fiscal. El rebalanceo no ejecuta órdenes; el coste fiscal es un "
    "escenario (escala del ahorro vigente, única renta del ahorro) y las "
    "comisiones son las que declares en los parámetros."
)


def _f(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


CENT = Decimal("0.01")


def _cents(value: Decimal) -> Decimal:
    """Redondeo a céntimos mitad hacia fuera de cero: la misma regla que
    RiskService.dashboard (Inicio/Cartera) y que Intl.NumberFormat al
    pintar. Sin ella (HALF_EVEN por defecto) el neto de Patrimonio podía
    diferir un céntimo del total de Inicio con los mismos datos."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _money(value: Decimal | None) -> float | None:
    return None if value is None else float(_cents(value))


def normalize_interest_rate(raw: Decimal | None) -> Decimal | None:
    """Tipo anual en tanto por uno.

    IBKR Flex trae ``interestRate`` en puntos porcentuales (p. ej. 4,83) y
    las filas manuales guardan tanto por uno (0,015). Un valor > 1 solo
    puede ser porcentaje (un 150 % anual en tanto por uno no es un tipo de
    caja); se divide entre 100 y el payload declara la normalización.
    """
    if raw is None or raw <= 0:
        return None
    return raw / Decimal("100") if raw > 1 else raw


@dataclass
class RebalanceParams:
    fee_fixed_base: Decimal = ZERO
    fee_bps: Decimal = ZERO
    min_trade_base: Decimal = ZERO
    cash_reserve_pct: Decimal = ZERO  # % del patrimonio neto a dejar en caja


class PortfolioWealthService:
    def build(
        self,
        db: Session,
        *,
        params: RebalanceParams | None = None,
        today: date | None = None,
    ) -> dict[str, Any]:
        params = params or RebalanceParams()
        today = today or local_today()
        fx = PortfolioFXService()
        base = (fx.base_currency(db) or "EUR").upper()

        rows = db.execute(
            select(Position, Company)
            .join(Company, Position.company_id == Company.id)
            .where(*tenant_filters(db, Position))
        ).all()
        portfolios = {
            p.id: p
            for p in db.scalars(
                select(Portfolio).where(*tenant_filters(db, Portfolio))
            ).all()
        }
        cash_rows = list(
            db.scalars(select(CashBalance).where(*tenant_filters(db, CashBalance))).all()
        )
        cash_table = (
            fx.fx_table(
                db,
                currencies={r.currency for r in cash_rows if r.currency},
                base_currency=base,
                as_of_max=max((r.as_of for r in cash_rows if r.as_of), default=None)
                or today,
            )
            if cash_rows
            else {}
        )

        # Fuente única de coste/G/P con Cartera: la conciliación IBKR y la
        # marca de precio de última operación se aplican aquí igual que en
        # /positions; sin esto Patrimonio enseñaba pérdidas/ganancias con
        # un coste que el resto de pestañas enmascara como no disponible.
        positions = [position for position, _ in rows]
        cost_checks = reconcile_ibkr_costs(db, positions)
        fallback_marks = trade_price_fallback_marks(db, positions)
        consolidated, excluded = self._consolidate(
            rows, portfolios, base, cost_checks, fallback_marks
        )
        cash = self._cash(cash_rows, cash_table, base)
        manual = self._manual(db, fx, base, today)
        equity = sum((c["value_base"] for c in consolidated if c["value_base"] is not None), ZERO)
        net_worth = equity + cash["net_base"]
        complete = not excluded and not cash["missing_fx"]

        wealth = self._wealth(consolidated, cash, equity, net_worth, complete, base, manual, today)
        rebalance = self._rebalance(
            db, consolidated, cash, net_worth, base, params, today
        )
        income = self._income(db, cash["interest_basis"])
        decisions = self._decisions(db, today)

        return {
            "as_of": today.isoformat(),
            "base_currency": base,
            "label": "INFERIDO" if not complete else "OFICIAL",
            "disclaimer": DISCLAIMER,
            "wealth": wealth,
            # Peso sobre el neto redondeado que muestra la tarjeta, no
            # sobre el neto crudo: valor / neto de la pantalla reproduce
            # el porcentaje de la tabla.
            "consolidated_positions": [
                self._position_out(c, Decimal(str(wealth["net_worth_base"])))
                for c in consolidated
            ],
            "excluded_positions": excluded,
            "rebalance": rebalance,
            "income_forecast": income,
            "decisions": decisions,
        }

    # -- consolidación -------------------------------------------------
    def _consolidate(self, rows, portfolios, base, cost_checks, fallback_marks):
        by_company: dict[int, dict[str, Any]] = {}
        excluded: list[dict[str, Any]] = []
        for position, company in rows:
            value = position_base_value(position, base_currency=base)
            if value is None:
                excluded.append(
                    {
                        "ticker": company.ticker,
                        "source": position.source or "manual",
                        "reason": (
                            "valoracion_en_suspenso"
                            if position.valuation_hold_reason
                            else "sin_tipo_de_cambio_o_valor_base"
                        ),
                    }
                )
                continue
            entry = by_company.setdefault(
                company.id,
                {
                    "company_id": company.id,
                    "ticker": company.ticker,
                    "name": company.name,
                    "sector": company.sector,
                    "quantity": ZERO,
                    "value_base": ZERO,
                    "cost_base": ZERO,
                    "cost_known": True,
                    "currencies": set(),
                    "brokers": [],
                    "as_of_min": None,
                    "as_of_max": None,
                },
            )
            entry["quantity"] += Decimal(position.quantity or 0)
            entry["value_base"] += value
            # Coste publicable según la puerta única (media positiva,
            # coste en base positivo y en la divisa pedida, conciliación
            # IBKR ok). Sin cotización real —el precio es el de la última
            # compra— la G/P tampoco es publicable, como en Cartera; una
            # venta ejecutada sí es referencia observable. Si una pata del
            # consolidado no tiene coste, el total es desconocido, nunca
            # una suma parcial ni el valor entero como ganancia.
            cost = verified_position_cost_base(
                position, base, cost_checks.get(position.id)
            )
            mark = fallback_marks.get(company.id)
            if mark is not None and mark.action != "sell":
                cost = None
            if cost is None:
                entry["cost_known"] = False
            else:
                entry["cost_base"] += cost
            if position.currency:
                entry["currencies"].add(position.currency)
            portfolio = portfolios.get(position.portfolio_id)
            entry["brokers"].append(
                {
                    "source": position.source or "manual",
                    "portfolio_id": position.portfolio_id,
                    "portfolio_name": portfolio.name if portfolio else None,
                    "quantity": _f(Decimal(position.quantity or 0)),
                    "value_base": _money(value),
                    "currency": position.currency,
                    "as_of": position.as_of.isoformat() if position.as_of else None,
                }
            )
            if position.as_of:
                entry["as_of_min"] = min(entry["as_of_min"] or position.as_of, position.as_of)
                entry["as_of_max"] = max(entry["as_of_max"] or position.as_of, position.as_of)
        consolidated = sorted(
            by_company.values(), key=lambda c: c["value_base"], reverse=True
        )
        for entry in consolidated:
            if not entry["cost_known"]:
                entry["cost_base"] = None
        return consolidated, excluded

    def _cash(self, cash_rows, cash_table, base):
        detail = []
        interest_basis = []
        assets = ZERO
        debt = ZERO
        missing_fx: list[dict[str, Any]] = []
        by_source: dict[str, Decimal] = defaultdict(lambda: ZERO)
        by_currency: dict[str, Decimal] = defaultdict(lambda: ZERO)
        # BCF-11: una fila de caja duplicada exacta (misma divisa, fuente,
        # saldos, tipo y fecha; p. ej. doble importación) no es dos cajas:
        # contarla dos veces duplicaba activos e intereses estimados.
        seen_cash: set[tuple] = set()
        for row in cash_rows:
            fingerprint = (
                row.currency, row.source, row.balance, row.settled_cash,
                row.interest_rate, row.as_of,
            )
            if fingerprint in seen_cash:
                continue
            seen_cash.add(fingerprint)
            rate = PortfolioFXService.rate_from_table(
                cash_table,
                quote_currency=row.currency or "",
                base_currency=base,
                as_of=row.as_of,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            if rate is None:
                missing_fx.append(
                    {"currency": row.currency, "source": row.source or "manual"}
                )
                continue
            converted = Decimal(row.balance or 0) * rate
            settled = Decimal(row.settled_cash or 0) * rate
            interest_rate = normalize_interest_rate(row.interest_rate)
            if converted > 0:
                interest_basis.append((row.currency, row.source or "manual", converted, interest_rate))
            if converted >= 0:
                assets += converted
            else:
                debt += -converted
            by_source[row.source or "manual"] += converted
            by_currency[row.currency or base] += converted
            detail.append(
                {
                    "currency": row.currency,
                    "source": row.source or "manual",
                    "balance_native": _f(Decimal(row.balance or 0)),
                    "balance_base": _money(converted),
                    "settled_base": _money(settled),
                    "interest_rate_raw": _f(Decimal(row.interest_rate))
                    if row.interest_rate is not None
                    else None,
                    "interest_rate_annual": _f(interest_rate),
                    "as_of": row.as_of.isoformat() if row.as_of else None,
                }
            )
        return {
            "detail": detail,
            "interest_basis": interest_basis,
            "assets_base": assets,
            "debt_base": debt,
            "net_base": assets - debt,
            "missing_fx": missing_fx,
            "by_source": dict(by_source),
            "by_currency": dict(by_currency),
        }

    def _manual(self, db, fx, base, today):
        """Patrimonio manual declarado, convertido a base con FX fechado.

        Sin partidas: todo None (SIN_DATOS, no cero). Con partidas sin tipo
        de cambio: no se publica neto parcial como si fuera el total.
        """
        rows = list(
            db.scalars(
                select(ManualNetWorthItem).where(
                    *tenant_filters(db, ManualNetWorthItem)
                )
            ).all()
        )
        if not rows:
            return {
                "items_count": 0,
                "assets_base": None,
                "debts_base": None,
                "net_base": None,
                "missing_fx": [],
                "oldest_as_of": None,
            }
        table = fx.fx_table(
            db,
            currencies={r.currency for r in rows if r.currency},
            base_currency=base,
            as_of_max=max((r.as_of for r in rows if r.as_of), default=None) or today,
        )
        assets = ZERO
        debts = ZERO
        has_assets = False
        has_debts = False
        missing_fx: list[dict[str, Any]] = []
        for row in rows:
            rate = PortfolioFXService.rate_from_table(
                table,
                quote_currency=row.currency or "",
                base_currency=base,
                as_of=row.as_of,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            if rate is None:
                missing_fx.append(
                    {"kind": row.kind, "label": row.label, "currency": row.currency}
                )
                continue
            converted = Decimal(row.amount or 0) * rate
            if row.kind == "debt":
                debts += converted
                has_debts = True
            else:
                assets += converted
                has_assets = True
        return {
            "items_count": len(rows),
            "assets_base": assets if has_assets else None,
            "debts_base": debts if has_debts else None,
            # Neto solo si TODAS las partidas declaradas se pudieron convertir.
            "net_base": (assets - debts) if not missing_fx else None,
            "missing_fx": missing_fx,
            "oldest_as_of": min(r.as_of for r in rows),
        }

    def _wealth(self, consolidated, cash, equity, net_worth, complete, base, manual, today):
        # Concentración sobre el valor bruto de las posiciones largas, no
        # sobre el patrimonio neto: con deuda de margen los pesos sobre el
        # neto suman más del 100 % (top5 161 % en producción), el HHI pasa
        # de 1 y las posiciones efectivas caen por debajo de 1 con 7
        # posiciones. Normalizados suman 1, como en el servicio de riesgo,
        # y top1/top5/efectivas quedan en su rango ([0,100] y [1,N]).
        gross_long = sum(
            (c["value_base"] for c in consolidated if c["value_base"] > 0), ZERO
        )
        weights = [
            (c["value_base"] / gross_long)
            for c in consolidated
            if gross_long > 0 and c["value_base"] > 0
        ]
        hhi = sum((w * w for w in weights), ZERO)
        by_broker: dict[str, Decimal] = defaultdict(lambda: ZERO)
        by_currency: dict[str, Decimal] = defaultdict(lambda: ZERO)
        by_sector: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for c in consolidated:
            by_sector[c["sector"] or "SIN_DATOS"] += c["value_base"]
            for broker in c["brokers"]:
                by_broker[broker["source"]] += Decimal(str(broker["value_base"] or 0))
                by_currency[broker["currency"] or base] += Decimal(
                    str(broker["value_base"] or 0)
                )
        for source, value in cash["by_source"].items():
            by_broker[source] += value
        for currency, value in cash["by_currency"].items():
            by_currency[currency] += value

        # Identidad a céntimos, como en el resumen de Inicio/Cartera
        # (RiskService.dashboard, A11): cada componente se redondea y el
        # neto se calcula DESDE los componentes redondeados. Antes cada
        # cifra se cuantizaba por separado desde el valor crudo y
        # posiciones + caja − deuda de las tarjetas podía descuadrar un
        # céntimo frente al neto mostrado (y frente al total de Inicio).
        equity_c = _cents(equity)
        cash_assets_c = _cents(cash["assets_base"])
        margin_debt_c = _cents(cash["debt_base"])
        net_c = equity_c + cash_assets_c - margin_debt_c
        # Activos brutos = posiciones largas + caja positiva: el mismo
        # denominador que liquidez_pct. Antes era equity (neto de cortos)
        # + caja, así que con una posición corta el bruto publicado no
        # era el denominador de la liquidez que se enseña al lado.
        gross_assets_c = _cents(gross_long) + cash_assets_c
        # Manual declarado: el neto sale de los lados redondeados que se
        # muestran, y el personal de neto financiero + neto manual, para
        # que las tres tarjetas también sumen a céntimos.
        manual_assets_c = (
            _cents(manual["assets_base"]) if manual["assets_base"] is not None else None
        )
        manual_debts_c = (
            _cents(manual["debts_base"]) if manual["debts_base"] is not None else None
        )
        manual_net_c = (
            (manual_assets_c or ZERO) - (manual_debts_c or ZERO)
            if manual["net_base"] is not None
            else None
        )

        # Fechas que componen el total: hay mezcla si el conjunto de
        # fechas de caja y posiciones no es una única fecha común. Antes
        # la nota solo miraba caja anterior a hoy: afirmaba mezcla con
        # posiciones «de otra fecha» aunque fueran de la misma, y callaba
        # con la caja de hoy y las posiciones antiguas.
        cash_dates = {d["as_of"] for d in cash["detail"] if d["as_of"]}
        position_dates = {
            d.isoformat()
            for c in consolidated
            for d in (c["as_of_min"], c["as_of_max"])
            if d
        }
        dates_mixed = len(cash_dates | position_dates) > 1

        def breakdown(mapping: dict[str, Decimal]) -> list[dict[str, Any]]:
            # Peso recomputable desde lo mostrado: valor redondeado sobre
            # el neto redondeado de la tarjeta, no sobre el crudo.
            return [
                {
                    "label": label,
                    "value_base": _money(value),
                    "weight_pct": _f(_cents(value) / net_c * 100) if net_c > 0 else None,
                }
                for label, value in sorted(mapping.items(), key=lambda kv: kv[1], reverse=True)
            ]

        multi_broker = [
            c["ticker"]
            for c in consolidated
            if len({b["source"] for b in c["brokers"]}) > 1
            or len({b["portfolio_id"] for b in c["brokers"]}) > 1
        ]
        return {
            "scope": "patrimonio_financiero_en_gerarai",
            "complete": complete,
            "equity_base": float(equity_c),
            "cash_assets_base": float(cash_assets_c),
            "margin_debt_base": float(margin_debt_c),
            "net_worth_base": float(net_c),
            "gross_assets_base": float(gross_assets_c),
            # Liquidez = caja positiva / activos brutos (posiciones largas
            # + caja positiva), siempre en [0, 100]. Sobre el neto, con
            # deuda de margen, salía >100 % («liquidez 351 %» no era solo
            # el x100 de formato: el denominador también era el neto).
            # Desde los importes redondeados mostrados: caja / bruto de
            # las tarjetas reproduce el porcentaje.
            "liquidity_pct": _f(cash_assets_c / gross_assets_c * 100)
            if gross_assets_c > 0
            else None,
            "cash_as_of_oldest": min(
                (d["as_of"] for d in cash["detail"] if d["as_of"]), default=None
            ),
            "cash_as_of_newest": max(
                (d["as_of"] for d in cash["detail"] if d["as_of"]), default=None
            ),
            "positions_as_of_oldest": min(
                (c["as_of_min"].isoformat() for c in consolidated if c["as_of_min"]),
                default=None,
            ),
            # Rango completo, no solo la foto más antigua: comparar solo
            # los mínimos caja/posiciones escondía la mezcla cuando ambos
            # mínimos coincidían pero alguna fila era de otra fecha.
            "positions_as_of_newest": max(
                (c["as_of_max"].isoformat() for c in consolidated if c["as_of_max"]),
                default=None,
            ),
            # Denominador de cada porcentaje, declarado en el payload para
            # que ninguna vista tenga que adivinarlo.
            "weight_basis": {
                "liquidity_pct": "activos_brutos",
                "concentration": "posiciones_largas",
                "by_broker": "patrimonio_neto",
                "by_currency": "patrimonio_neto",
                "by_sector": "patrimonio_neto",
                "position_weight_pct": "patrimonio_neto",
            },
            "leverage_pct": _f(margin_debt_c / net_c * 100) if net_c > 0 else None,
            "positions_count": len(consolidated),
            "brokers_count": len(by_broker),
            "multi_broker_tickers": multi_broker,
            "concentration": {
                "hhi": _f(hhi) if weights else None,
                "effective_positions": _f(Decimal(1) / hhi) if hhi > 0 else None,
                "top_1_weight_pct": _f(max(weights) * 100) if weights else None,
                "top_5_weight_pct": _f(sum(sorted(weights, reverse=True)[:5], ZERO) * 100)
                if weights
                else None,
            },
            "by_broker": breakdown(by_broker),
            "by_currency": breakdown(by_currency),
            "by_sector": breakdown(by_sector),
            "cash_detail": cash["detail"],
            "cash_missing_fx": cash["missing_fx"],
            # Declarado a mano y sin verificar; SIN_DATOS si no hay partidas
            # de ese lado (nunca un cero que parezca medido).
            "other_assets": _money(manual["assets_base"])
            if manual["assets_base"] is not None
            else "SIN_DATOS",
            "other_liabilities": _money(manual["debts_base"])
            if manual["debts_base"] is not None
            else "SIN_DATOS",
            "manual_items_count": manual["items_count"],
            "manual_assets_base": (
                float(manual_assets_c) if manual_assets_c is not None else None
            ),
            "manual_debts_base": (
                float(manual_debts_c) if manual_debts_c is not None else None
            ),
            "manual_net_base": float(manual_net_c) if manual_net_c is not None else None,
            "manual_missing_fx": manual["missing_fx"],
            "manual_oldest_as_of": manual["oldest_as_of"].isoformat()
            if manual["oldest_as_of"]
            else None,
            # Financiero + manual declarado; solo si el manual se convirtió
            # entero. Sigue siendo lo declarado, no un patrimonio auditado.
            "personal_net_worth_base": float(net_c + manual_net_c)
            if manual_net_c is not None
            else None,
            "note": (
                "Total financiero: posiciones y caja guardadas en GerarAI. "
                + (
                    "Sin deuda, inmuebles ni cripto declarados: ese lado es "
                    "SIN_DATOS, no cero."
                    if manual["items_count"] == 0
                    else "El patrimonio personal suma lo declarado a mano "
                    "(deuda/inmuebles/cripto, sin verificar, foto más antigua "
                    f"de {manual['oldest_as_of'].isoformat()}); lo no declarado "
                    "sigue fuera."
                )
                + ("" if complete else " Total PARCIAL: hay filas excluidas sin valorar.")
                + (
                    " Hay partidas manuales sin tipo de cambio: el neto "
                    "personal es N/D, no parcial."
                    if manual["missing_fx"]
                    else ""
                )
                + " Liquidez sobre activos brutos; mayor peso y top 5 entre "
                "posiciones; pesos por bróker, divisa, sector y posición "
                "sobre patrimonio neto (con deuda de margen pueden superar "
                "el 100 % o ser negativos)."
                + (
                    " Las fechas de caja y posiciones no coinciden: el "
                    "total mezcla fotos de días distintos, no es un corte "
                    "único de hoy."
                    if dates_mixed
                    else ""
                )
            ),
        }

    def _position_out(self, c, net_worth):
        # Valor, coste y G/P a céntimos desde los importes mostrados:
        # valor − coste de la fila es la G/P de la fila. Sin coste
        # verificado la G/P sigue siendo None, nunca cero.
        value_c = _cents(c["value_base"])
        cost_c = _cents(c["cost_base"]) if c["cost_base"] is not None else None
        unrealized_c = value_c - cost_c if cost_c is not None else None
        return {
            "ticker": c["ticker"],
            "name": c["name"],
            "sector": c["sector"],
            "quantity": _f(c["quantity"]),
            "value_base": float(value_c),
            "cost_base": float(cost_c) if cost_c is not None else None,
            "unrealized_base": (
                float(unrealized_c) if unrealized_c is not None else None
            ),
            # Puntos porcentuales sobre el coste, igual que gainPercent en
            # Cartera (G/P / coste * 100); sin coste verificado, None.
            "unrealized_pct": _f(unrealized_c / cost_c * 100)
            if unrealized_c is not None and cost_c > 0
            else None,
            "weight_pct": _f(value_c / net_worth * 100) if net_worth > 0 else None,
            "currencies": sorted(c["currencies"]),
            "brokers": c["brokers"],
            "as_of_min": c["as_of_min"].isoformat() if c["as_of_min"] else None,
            "as_of_max": c["as_of_max"].isoformat() if c["as_of_max"] else None,
        }

    # -- rebalanceo ----------------------------------------------------
    def _rebalance(self, db, consolidated, cash, net_worth, base, params, today):
        plan = db.scalars(
            select(InvestmentPlan)
            .where(
                *tenant_filters(db, InvestmentPlan),
                InvestmentPlan.status == "active",
            )
            .order_by(InvestmentPlan.id.desc())
        ).first()
        targets = [
            t
            for t in (plan.target_allocations or [])
            if isinstance(t, dict) and t.get("kind") in ("ticker", "sector")
        ] if plan else []
        unsupported = [
            t.get("label")
            for t in (plan.target_allocations or [])
            if isinstance(t, dict) and t.get("kind") not in ("ticker", "sector")
        ] if plan else []
        base_out: dict[str, Any] = {
            "params": {
                "fee_fixed_base": _f(params.fee_fixed_base),
                "fee_bps": _f(params.fee_bps),
                "min_trade_base": _f(params.min_trade_base),
                "cash_reserve_pct": _f(params.cash_reserve_pct),
            },
            "unsupported_targets": unsupported,
            "objective": (
                {
                    "horizon_years": plan.horizon_years,
                    "monthly_contribution": _f(Decimal(plan.monthly_contribution or 0)),
                    "monthly_contribution_currency": plan.monthly_contribution_currency,
                }
                if plan
                else None
            ),
        }
        if not targets:
            return {
                **base_out,
                "status": "sin_objetivos",
                "trades": [],
                "note": (
                    "Sin objetivos ticker/sector en el plan de inversión: no "
                    "se inventa una asignación (nada de equiponderar). Fija "
                    "objetivos en el plan y el rebalanceo se calcula contra ellos."
                ),
            }
        if net_worth <= 0:
            return {**base_out, "status": "sin_patrimonio_positivo", "trades": []}

        by_ticker = {c["ticker"].upper(): c for c in consolidated}
        desired: dict[str, Decimal] = {}  # ticker -> delta base (+compra/-venta)
        drift_rows = []
        unresolved = []
        for target in targets:
            label = str(target.get("label") or "").strip()
            target_pct = Decimal(str(target.get("target_pct") or 0))
            band = Decimal(str(target.get("band_pct", 5)))
            if target["kind"] == "ticker":
                members = [by_ticker[label.upper()]] if label.upper() in by_ticker else []
                current = members[0]["value_base"] if members else ZERO
            else:
                members = [
                    c for c in consolidated
                    if (c["sector"] or "").casefold() == label.casefold()
                ]
                current = sum((c["value_base"] for c in members), ZERO)
            target_value = net_worth * target_pct / 100
            delta = target_value - current
            drift_pp = (current / net_worth * 100) - target_pct
            within = abs(drift_pp) <= band
            drift_rows.append(
                {
                    "kind": target["kind"],
                    "label": label,
                    "target_pct": _f(target_pct),
                    "current_pct": _f(current / net_worth * 100),
                    "drift_pp": _f(drift_pp),
                    "band_pct": _f(band),
                    "within_band": within,
                    "delta_base": _money(delta),
                }
            )
            if within or delta == 0:
                continue
            if not members:
                unresolved.append(
                    {"label": label, "reason": "sin_posicion_candidata_en_cartera"}
                )
                continue
            if delta < 0:
                # Vender primero lo de menor ganancia latente (fiscal):
                # fracción de ganancia ascendente; coste desconocido al final.
                def gain_fraction(c):
                    if c["cost_base"] is None or c["value_base"] <= 0:
                        return Decimal("999")
                    return (c["value_base"] - c["cost_base"]) / c["value_base"]

                remaining = -delta
                for c in sorted(members, key=gain_fraction):
                    if remaining <= 0:
                        break
                    sell = min(remaining, max(c["value_base"], ZERO))
                    if sell > 0:
                        desired[c["ticker"].upper()] = (
                            desired.get(c["ticker"].upper(), ZERO) - sell
                        )
                        remaining -= sell
            else:
                # Comprar pro-rata al peso actual dentro del objetivo.
                total = sum((max(c["value_base"], ZERO) for c in members), ZERO)
                for c in members:
                    share = (
                        max(c["value_base"], ZERO) / total
                        if total > 0
                        else Decimal(1) / len(members)
                    )
                    desired[c["ticker"].upper()] = (
                        desired.get(c["ticker"].upper(), ZERO) + delta * share
                    )

        # Liquidez disponible: caja por encima de la reserva + ventas netas.
        reserve = net_worth * params.cash_reserve_pct / 100
        trades, skipped = [], []
        sell_proceeds = ZERO
        total_fees = ZERO
        tax_known = True
        liquidity = self._liquidity(db, consolidated)

        def fee(amount: Decimal) -> Decimal:
            return params.fee_fixed_base + amount * params.fee_bps / Decimal(10000)

        # Ventas primero: financian las compras. La escala IRPF se aplica
        # una vez al conjunto de ganancias del escenario, no por operación.
        sales = []
        for ticker, delta in sorted(desired.items(), key=lambda kv: kv[1]):
            if delta >= 0:
                continue
            amount = -delta
            if amount < params.min_trade_base:
                skipped.append({"ticker": ticker, "reason": "bajo_minimo", "amount_base": _money(amount)})
                continue
            c = by_ticker[ticker]
            trade_fee = fee(amount)
            taxable_gain = None
            if base == "EUR" and c["cost_base"] is not None and c["value_base"] > 0:
                gain = amount * (c["value_base"] - c["cost_base"]) / c["value_base"]
                # El escenario conserva su criterio conservador: no aplica
                # compensaciones fiscales de pérdidas ni de otras rentas.
                taxable_gain = max(gain, ZERO)
            else:
                tax_known = False
            sales.append((ticker, amount, trade_fee, taxable_gain))

        annual_scenario_base = sum((gain for _, _, _, gain in sales if gain is not None), ZERO)
        scenario_tax = _cents(calculate_savings_tax(annual_scenario_base, today.year))
        allocated = ZERO
        gain_seen = ZERO
        for ticker, amount, trade_fee, gain in sales:
            tax = None
            if gain is not None:
                gain_seen += gain
                # Prorrateo sobre ganancias, con redondeo acumulado: cada
                # fila queda en céntimos y la suma concilia con el total.
                cumulative = (_cents(scenario_tax * gain_seen / annual_scenario_base)
                              if annual_scenario_base > 0 else ZERO)
                tax = cumulative - allocated
                allocated = cumulative
            sell_proceeds += amount - trade_fee - (tax if tax is not None else ZERO)
            total_fees += trade_fee
            trades.append(
                self._trade_out(ticker, "sell", amount, trade_fee, tax, by_ticker[ticker], liquidity)
            )
        total_tax = allocated
        # Las ventas netas primero cubren cualquier saldo negativo y la
        # reserva. No truncar el déficit a cero antes de sumar los ingresos.
        budget = max(cash["net_base"] + sell_proceeds - reserve, ZERO)
        buys = {t: d for t, d in desired.items() if d > 0}
        buy_total = sum(buys.values(), ZERO)
        # Escala compras si la liquidez no llega (con comisiones dentro).
        proportional = budget < buy_total
        buys_scaled = proportional
        buy_spend = ZERO
        for ticker, delta in sorted(buys.items()):
            requested = delta * budget / buy_total if proportional else delta
            amount = requested.quantize(CENT, rounding=ROUND_DOWN)
            if amount < params.min_trade_base or amount <= 0:
                skipped.append(
                    {
                        "ticker": ticker,
                        "reason": "bajo_minimo_o_sin_liquidez",
                        "amount_base": _money(amount),
                    }
                )
                continue
            trade_fee = fee(amount)
            remaining = budget - buy_spend
            # También si ya se consumió el último céntimo. La comisión
            # variable se calcula sobre la orden reducida, no la original.
            if amount + trade_fee > remaining:
                buys_scaled = True
                factor = Decimal(1) + params.fee_bps / Decimal(10000)
                amount = (max(remaining - params.fee_fixed_base, ZERO) / factor).quantize(
                    CENT, rounding=ROUND_DOWN,
                )
                if amount < params.min_trade_base or amount <= 0:
                    skipped.append({"ticker": ticker, "reason": "sin_liquidez", "amount_base": _money(amount)})
                    continue
                trade_fee = fee(amount)
            buy_spend += amount + trade_fee
            total_fees += trade_fee
            trades.append(
                self._trade_out(ticker, "buy", amount, trade_fee, None, by_ticker[ticker], liquidity)
            )

        post_cash = cash["net_base"] + sell_proceeds - buy_spend
        return {
            **base_out,
            "status": "ok" if trades else "dentro_de_banda_o_sin_operaciones",
            "drift": drift_rows,
            "trades": trades,
            "skipped": skipped,
            "unresolved_targets": unresolved,
            "totals": {
                "fees_base": _money(total_fees),
                "estimated_tax_base": _money(total_tax) if tax_known else None,
                "tax_status": "escenario_irpf_ahorro" if tax_known else "SIN_DATOS",
                "cash_before_base": _money(cash["net_base"]),
                "cash_reserve_base": _money(reserve),
                "cash_after_base": _money(post_cash),
                "turnover_pct": _f(
                    sum((abs(Decimal(str(t["amount_base"]))) for t in trades), ZERO)
                    / net_worth
                    * 100
                ),
                "buys_scaled_to_liquidity": buys_scaled,
            },
            "note": (
                "Ventas ordenadas por menor ganancia latente primero. "
                "IRPF estimado sobre las ganancias de estas ventas en EUR, sin otras rentas; "
                "sin compensación de pérdidas. Si falta algún coste, el total es N/D. "
                "Días de ejecución al 10 % del volumen medio guardado; "
                "sin volumen, SIN_DATOS."
            ),
        }

    def _trade_out(self, ticker, action, amount, trade_fee, tax, c, liquidity):
        price_base = (
            c["value_base"] / c["quantity"]
            if c["quantity"] and c["quantity"] > 0 and c["value_base"] > 0
            else None
        )
        quantity = amount / price_base if price_base else None
        adv = liquidity.get(c["company_id"])
        days = None
        if adv and quantity is not None and adv > 0:
            days = quantity / (adv * PARTICIPATION)
        return {
            "ticker": ticker,
            "action": action,
            "amount_base": _money(amount),
            "estimated_quantity": _f(quantity),
            "fee_base": _money(trade_fee),
            "estimated_tax_base": _money(tax),
            "avg_daily_volume": _f(adv),
            "estimated_days_to_trade": _f(days),
            "liquidity_status": "ok" if days is not None else "SIN_DATOS",
            "brokers": sorted({b["source"] for b in c["brokers"]}),
        }

    def _liquidity(self, db, consolidated) -> dict[int, Decimal]:
        ids = [c["company_id"] for c in consolidated]
        if not ids:
            return {}
        ranked = (
            select(
                MarketPrice.company_id.label("company_id"),
                MarketPrice.volume.label("volume"),
                func.row_number()
                .over(
                    partition_by=MarketPrice.company_id,
                    order_by=MarketPrice.date.desc(),
                )
                .label("rn"),
            )
            .where(
                MarketPrice.company_id.in_(ids),
                MarketPrice.volume.is_not(None),
                MarketPrice.volume > 0,
            )
            .subquery()
        )
        rows = db.execute(
            select(ranked.c.company_id, ranked.c.volume).where(ranked.c.rn <= 30)
        ).all()
        volumes: dict[int, list[Decimal]] = defaultdict(list)
        for company_id, volume in rows:
            volumes[company_id].append(Decimal(volume))
        return {
            cid: sum(v, ZERO) / len(v) for cid, v in volumes.items() if v
        }

    # -- ingresos ------------------------------------------------------
    def _income(self, db, interest_basis):
        projection = DividendProjectionService().project(db, months=12)
        monthly_dividends = [
            Decimal(str(m.get("gross_total_base") or 0)) for m in projection["months"]
        ]
        # Intereses: solo caja positiva con tipo conocido, ya convertida.
        annual_interest = ZERO
        interest_detail = []
        sin_tipo = []
        for currency, source, balance_base, rate in interest_basis:
            if rate is None:
                sin_tipo.append(
                    {"currency": currency, "source": source,
                     "balance_base": _money(balance_base)}
                )
                continue
            annual = balance_base * rate
            annual_interest += annual
            interest_detail.append(
                {
                    "currency": currency,
                    "source": source,
                    "balance_base": _money(balance_base),
                    "rate_annual": _f(rate),
                    "annual_interest_base": _money(annual),
                }
            )
        monthly_interest = annual_interest / 12

        def scenario(div_cut: Decimal, rate_cut_bp: Decimal) -> dict[str, Any]:
            # Recorte de tipos: se reaplica sobre cada fila con suelo 0.
            annual_int = ZERO
            for _, _, balance_base, rate in interest_basis:
                if rate is not None:
                    annual_int += balance_base * max(rate - rate_cut_bp / Decimal(10000), ZERO)
            months = [
                _money(div * (1 - div_cut) + annual_int / 12)
                for div in monthly_dividends
            ]
            return {
                "dividend_cut_pct": _f(div_cut * 100),
                "rate_cut_bp": _f(rate_cut_bp),
                "monthly_total_base": months,
                "annual_dividends_base": _money(
                    sum(monthly_dividends, ZERO) * (1 - div_cut)
                ),
                "annual_interest_base": _money(annual_int),
                "annual_total_base": _money(
                    sum(monthly_dividends, ZERO) * (1 - div_cut) + annual_int
                ),
            }

        return {
            "label": "INFERIDO",
            "months": [m["month"] for m in projection["months"]],
            "monthly_dividends_base": [_money(d) for d in monthly_dividends],
            "monthly_interest_base": _money(monthly_interest),
            "annual_interest_base": _money(annual_interest),
            "interest_detail": interest_detail,
            "cash_without_known_rate": sin_tipo,
            "scenarios": {
                "base": scenario(ZERO, ZERO),
                "dividendos_menos_25": scenario(Decimal("0.25"), ZERO),
                "dividendos_menos_50": scenario(Decimal("0.50"), ZERO),
                "dividendos_menos_50_tipos_menos_200pb": scenario(
                    Decimal("0.50"), Decimal(200)
                ),
                "sin_dividendos": scenario(Decimal(1), ZERO),
            },
            "dividend_coverage": projection["coverage"],
            "dividend_complete": projection["gross_summary"]["complete"],
            "note": (
                "Dividendos: réplica INFERIDA de lo declarado en 12 meses "
                "(servicio de proyección); el recorte es un escenario, no "
                "una previsión de la empresa. Intereses: saldo actual por "
                "tipo guardado, sin capitalizar y suponiendo saldo y tipo "
                "constantes; caja sin tipo conocido no aporta (listada)."
            ),
        }

    # -- decisiones vs alternativas ------------------------------------
    def _decisions(self, db, today):
        txns = list(
            db.scalars(
                select(Transaction)
                .where(
                    *tenant_filters(db, Transaction),
                    Transaction.company_id.is_not(None),
                )
                .order_by(Transaction.trade_date.desc(), Transaction.id.desc())
                .limit(200)
            ).all()
        )
        txns = [
            t for t in txns
            if (t.action or "").lower() in BUY_ACTIONS | SELL_ACTIONS
            and t.quantity and Decimal(t.quantity) > 0
        ][:100]
        if not txns:
            return {"status": "sin_operaciones", "items": [], "by_currency": []}
        company_ids = {t.company_id for t in txns}
        companies = {
            c.id: c
            for c in db.scalars(select(Company).where(Company.id.in_(company_ids))).all()
        }
        ranked_prices = (
            select(
                MarketPrice.id.label("price_id"),
                func.row_number()
                .over(
                    partition_by=MarketPrice.company_id,
                    order_by=MarketPrice.date.desc(),
                )
                .label("rn"),
            )
            .where(MarketPrice.company_id.in_(company_ids), MarketPrice.close > 0)
            .subquery()
        )
        latest_price: dict[int, MarketPrice] = {
            row.company_id: row
            for row in db.scalars(
                select(MarketPrice)
                .join(ranked_prices, MarketPrice.id == ranked_prices.c.price_id)
                .where(ranked_prices.c.rn == 1)
            ).all()
        }
        min_trade_date = min(t.trade_date for t in txns)
        dividends: dict[int, list[DividendRecord]] = defaultdict(list)
        for row in db.scalars(
            select(DividendRecord).where(
                DividendRecord.company_id.in_(company_ids),
                DividendRecord.ex_date >= min_trade_date,
            )
        ).all():
            dividends[row.company_id].append(row)
        splits: dict[int, list[CorporateAction]] = defaultdict(list)
        for row in db.scalars(
            select(CorporateAction).where(
                *tenant_filters(db, CorporateAction),
                CorporateAction.company_id.in_(company_ids),
                CorporateAction.action_type.in_(("split", "reverse_split")),
            )
        ).all():
            splits[row.company_id].append(row)

        items = []
        totals: dict[str, dict[str, Any]] = {}
        for txn in txns:
            company = companies.get(txn.company_id)
            action = (txn.action or "").lower()
            qty = Decimal(txn.quantity)
            price = Decimal(txn.price or 0)
            fees = Decimal(txn.fees or 0)
            currency = txn.currency or (company.currency if company else None)
            item: dict[str, Any] = {
                "transaction_id": txn.id,
                "ticker": company.ticker if company else None,
                "action": "buy" if action in BUY_ACTIONS else "sell",
                "trade_date": txn.trade_date.isoformat(),
                "quantity": _f(qty),
                "price": _f(price),
                "fees": _f(fees),
                "currency": currency,
                "alternative": "mantener_caja" if action in BUY_ACTIONS else "no_vender",
                "status": "ok",
                "difference_vs_alternative": None,
            }
            latest = latest_price.get(txn.company_id)
            reason = None
            if latest is None:
                reason = "sin_precio_actual_guardado"
            elif latest.quote_currency and currency and (
                latest.quote_currency.upper() != currency.upper()
            ):
                reason = "divisa_precio_distinta"
            elif any(s.effective_date > txn.trade_date for s in splits[txn.company_id]):
                reason = "split_posterior_no_comparable"
            if reason:
                item["status"] = "SIN_DATOS"
                item["reason"] = reason
                items.append(item)
                continue
            current_value = qty * Decimal(latest.close)
            divs = sum(
                (
                    Decimal(d.amount) * qty
                    for d in dividends[txn.company_id]
                    if d.ex_date > txn.trade_date
                    and (not d.currency or not currency or d.currency.upper() == currency.upper())
                ),
                ZERO,
            )
            if action in BUY_ACTIONS:
                actual = current_value + divs
                alternative_value = qty * price + fees
            else:
                actual = qty * price - fees
                alternative_value = current_value + divs
            difference = actual - alternative_value
            item.update(
                {
                    "latest_close": _f(Decimal(latest.close)),
                    "latest_close_date": latest.date.isoformat(),
                    "price_stale": latest.date < today - timedelta(days=PRICE_STALE_DAYS),
                    "dividends_since_trade": _money(divs),
                    "actual_value": _money(actual),
                    "alternative_value": _money(alternative_value),
                    "difference_vs_alternative": _money(difference),
                    "beat_alternative": difference > 0,
                }
            )
            items.append(item)
            bucket = totals.setdefault(
                currency or "SIN_DATOS",
                {"currency": currency, "comparable": 0, "beat": 0,
                 "difference": ZERO, "fees": ZERO},
            )
            bucket["comparable"] += 1
            bucket["beat"] += 1 if difference > 0 else 0
            bucket["difference"] += difference
            bucket["fees"] += fees
        return {
            "status": "ok",
            "items": items,
            "by_currency": [
                {
                    "currency": b["currency"],
                    "comparable": b["comparable"],
                    "beat_alternative": b["beat"],
                    "difference_vs_alternative": _money(b["difference"]),
                    "fees_paid": _money(b["fees"]),
                }
                for b in totals.values()
            ],
            "sin_datos": sum(1 for i in items if i["status"] == "SIN_DATOS"),
            "note": (
                "Compra vs mantener la caja (sin interés de la caja: no se "
                "conoce el tipo histórico) y venta vs no vender, con "
                "dividendos desde la operación y último cierre guardado. "
                "No incluye impuestos ni el coste de oportunidad de un "
                "índice: sin serie de benchmark guardada no se inventa."
            ),
        }
