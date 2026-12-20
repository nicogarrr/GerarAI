from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.local_date import local_today
from app.models import CashBalance, Company, Position
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService
from app.services.portfolio_scope import scope_declaration
from app.services.position_value import position_base_value
from app.services.provenance import Coverage, SourceKind, provenance
from app.valuation import calculate_portfolio_risk
from app.valuation.currency import normalize_currency

CENT = Decimal("0.01")


def _round_cents(value: float | Decimal) -> Decimal:
    """Redondeo a céntimos, mitad hacia fuera de cero: la misma regla que
    Intl.NumberFormat (halfExpand) usa al pintar el importe en la UI."""
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


class RiskService:
    def dashboard(self, db: Session) -> dict:
        fx = PortfolioFXService()
        base_currency = (fx.base_currency(db) or "").upper()
        missing_fx: list[dict] = []
        held_valuation: list[dict] = []
        rows = db.execute(
            select(Position, Company)
            .join(Company, Position.company_id == Company.id)
            .options(joinedload(Position.company))
        ).all()
        positions = []
        fx_used: dict[tuple, dict] = {}
        # Una sola tabla/fuente para posiciones y caja: el tipo que se
        # declara es el de fx_rates (BCE) con SU fecha, no la del precio ni
        # la del saldo. Antes cada ambito fechaba el tipo con su propio
        # as_of y la caja convertia sin ventana: EUR/USD distinto en cada
        # pantalla para la misma conversion.
        cash_rows_all = list(db.scalars(select(CashBalance)).all())
        fx_dates = [p.as_of for p, _ in rows if p.as_of] + [r.as_of for r in cash_rows_all if r.as_of]
        fx_table = fx.fx_table(
            db,
            currencies={p.currency for p, _ in rows if p.currency}
            | {r.currency for r in cash_rows_all if r.currency},
            base_currency=base_currency,
            as_of_max=max(fx_dates, default=None) or local_today(),
        ) if base_currency else {}
        for position, company in rows:
            # Comparación con la base insensible a mayúsculas («eur» es la
            # base, no una posición sin FX que desaparece del total de
            # Inicio/Cartera), pero el código se conserva tal cual: «GBp»
            # son peniques y un upper() lo convertiría en libras (x100).
            pos_currency = position.currency or ""
            # GBp con base GBP no usa FX: es la subunidad exacta (/100).
            # Con upper() parecia la misma divisa y el nativo en peniques
            # entraba como libras (x100) en el total de Inicio/Cartera,
            # mientras Inteligencia/Matriz/Cerebro ya dividian.
            pos_major, _pos_divisor = normalize_currency(pos_currency)
            base_major, _base_divisor = normalize_currency(base_currency)
            if (
                pos_currency
                and pos_major != base_major
                and position.fx_rate is not None
                and position.as_of is not None
            ):
                found = PortfolioFXService.rate_from_table_with_provenance(
                    fx_table,
                    quote_currency=pos_currency,
                    base_currency=base_currency,
                    as_of=position.as_of,
                    max_age_days=MAX_FX_AGE_DAYS,
                )
                stored = Decimal(str(position.fx_rate))
                if found is not None and abs(found["rate"] - stored) <= abs(stored) * Decimal("0.000001"):
                    fx_used[("positions", pos_currency, float(found["rate"]), found["rate_date"], found["source"])] = {
                        "scope": "positions",
                        "currency": pos_currency,
                        "rate": float(found["rate"]),
                        "as_of": found["rate_date"].isoformat(),
                        "source": found["source"],
                    }
                elif not position.valuation_hold_reason:
                    # El tipo guardado en la posicion no es el canonico
                    # fresco de fx_rates: el total queda declarado parcial
                    # en vez de publicar un EUR/USD de otra fecha/fuente.
                    missing_fx.append(
                        {
                            "kind": "position_fx_stale",
                            "ticker": company.ticker,
                            "quote_currency": pos_currency,
                            "base_currency": base_currency,
                            "as_of": position.as_of.isoformat(),
                        }
                    )
            if position.valuation_hold_reason:
                # Valoracion en suspenso: no entra con peso 0 ni con precio guardado;
                # queda declarada como excluida.
                held_valuation.append(
                    {
                        "ticker": company.ticker,
                        "reason": position.valuation_hold_reason,
                        "effective_date": position.valuation_hold_effective_date.isoformat()
                        if position.valuation_hold_effective_date
                        else None,
                    }
                )
                continue
            # Regla unica (position_value): cero nativo autoritativo,
            # «eur» es la base y GBp/100 = GBP. Sin base global fijada no
            # hay total honesto: solo vale lo ya guardado en base.
            value_base = (
                position_base_value(position, base_currency=base_currency)
                if base_currency
                else position.market_value_base
            )
            if value_base is None:
                missing_fx.append(
                    {
                        "kind": "position",
                        "ticker": company.ticker,
                        "quote_currency": pos_currency or None,
                        "base_currency": base_currency,
                        "as_of": position.as_of.isoformat() if position.as_of else None,
                    }
                )
                continue
            positions.append({
                "ticker": company.ticker,
                "name": company.name,
                "sector": company.sector,
                "currency": pos_currency,
                "source": position.source or "manual",
                "factor_tags": company.factor_tags,
                "market_value": value_base,
                "market_price": position.market_price,
                "unrealized_pnl": position.unrealized_pnl_base,
                "as_of": position.as_of.isoformat() if position.as_of else None,
            })
        cash_native: dict[str, float] = {}
        cash_assets_base = 0.0
        margin_debt_base = 0.0
        cash_rows = cash_rows_all
        cash_table = fx_table
        for row in cash_rows:
            row_currency = row.currency or ""  # GBp intacto, ver posiciones
            cash_native[row_currency] = cash_native.get(row_currency, 0.0) + float(row.balance)
            found = PortfolioFXService.rate_from_table_with_provenance(
                cash_table,
                quote_currency=row_currency,
                base_currency=base_currency,
                as_of=row.as_of,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            rate = found["rate"] if found else None
            if rate is None:
                missing_fx.append(
                    {
                        "kind": "cash",
                        "quote_currency": row_currency or None,
                        "base_currency": base_currency,
                        "as_of": row.as_of.isoformat() if row.as_of else None,
                    }
                )
                continue
            if row_currency.upper() != base_currency and row.as_of and found and found["rate_date"]:
                fx_used[("cash", row_currency, float(rate), found["rate_date"], found["source"])] = {
                    "scope": "cash",
                    "currency": row_currency,
                    "rate": float(rate),
                    "as_of": found["rate_date"].isoformat(),
                    "source": found["source"],
                }
            converted = float(row.balance * rate)
            cash_assets_base += max(converted, 0.0)
            margin_debt_base += max(-converted, 0.0)
        result = calculate_portfolio_risk(
            positions,
            [
                {"currency": base_currency, "balance": cash_assets_base},
                {"currency": base_currency, "balance": -margin_debt_base, "net_of": cash_native},
            ],
            publish_amount=_round_cents,
            # Si faltan valores, estos pesos son del subconjunto disponible.
            # No pueden activar umbrales sobre el patrimonio completo.
            include_concentration_alerts=not (missing_fx or held_valuation),
        )
        # A11 (vivo 11-dic, descuadre de 0,01 €): el neto, el bruto, la caja y
        # la deuda se publicaban sin redondear y cada cifra se pintaba a 2
        # decimales por separado, así la suma de lo mostrado no cuadraba con
        # el neto mostrado (9.281,46 + 200,85 − 3.870,81 = 5.611,50 frente a
        # un neto de 5.611,49). Cada componente se redondea a céntimos y el
        # neto se calcula a partir de los componentes redondeados: una sola
        # aritmética en toda la pantalla. El motor usa estos mismos importes
        # para calcular ratios sobre neto y escenarios, no el neto sin redondear.
        equity_cents = _round_cents(result["equity_value"])
        cash_assets_cents = _round_cents(cash_assets_base)
        margin_debt_cents = _round_cents(margin_debt_base)
        cash_net_cents = cash_assets_cents - margin_debt_cents
        result["equity_value"] = float(equity_cents)
        result["cash_assets_base"] = float(cash_assets_cents)
        result["margin_debt_base"] = float(margin_debt_cents)
        result["total_value"] = float(equity_cents + cash_net_cents)
        result["cash"] = {base_currency: float(cash_net_cents)}
        result.update(
            {
                "status": "incomplete_fx" if missing_fx else ("incomplete_valuation" if held_valuation else "ok"),
                "valuation_hold": held_valuation,
                "base_currency": base_currency,
                "cash_native": cash_native,
                # A21: NO republicar caja/deuda sin redondear. El update
                # pisaba los céntimos redondeados de arriba con el float
                # crudo, y el desglose mostrado (RV + caja − deuda) podía
                # descuadrar un céntimo frente al neto en Inicio y Cartera.
                "cash_assets_base": float(cash_assets_cents),
                "margin_debt_base": float(margin_debt_cents),
                "missing_fx": missing_fx,
            }
        )
        result["trace"] = {
            "method": "portfolio_risk_snapshot_fx_v2",
            "fx_policy": "fx_rates (ECB) rate on or before as_of, at most MAX_FX_AGE_DAYS old; declared date/source are the rate's own",
            "excluded_for_missing_fx": len(missing_fx),
            "excluded_for_valuation_hold": len(held_valuation),
        }
        position_dates = [p["as_of"] for p in positions if p.get("as_of")]
        result["data_as_of"] = min(position_dates) if position_dates else None
        # Tipo y fecha de cada conversion a divisa base, y si caja y posiciones
        # se valoran en dias distintos (el total mezcla ambas fechas).
        cash_dates = sorted({row.as_of.isoformat() for row in cash_rows if row.as_of})
        result["cash_as_of"] = cash_dates[0] if cash_dates else None
        result["fx_rates"] = sorted(
            fx_used.values(), key=lambda item: (item["scope"], item["currency"], item["as_of"])
        )
        result["valuation_dates_differ"] = len(set(position_dates) | set(cash_dates)) > 1
        # Instante del calculo: viaja en la misma cache que las cifras, asi dos
        # pantallas con el mismo computed_at muestran el mismo total y con
        # distinto computed_at son dos valoraciones fechadas (no una discrepancia).
        result["computed_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        scope = scope_declaration(positions="all_tenant", cash="account_included")
        if scope is not None:
            result["portfolio_scope"] = scope
        result["provenance"] = provenance(
            "Base de datos de GerarAI",
            SourceKind.INTERNAL,
            coverage=Coverage.PARTIAL if (missing_fx or held_valuation) else Coverage.OK,
            note="Calculado desde posiciones/precios/FX persistidos; cada fila upstream lleva su propia procedencia.",
        )
        return result
