import math
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from typing import Any


def _to_float(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    try:
        number = float(value) if value is not None else 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0
    # NaN/Infinity en una fila envenenaba total, pesos y exposiciones de
    # toda la foto (comparaciones falsas, sin alertas). Ausencia = 0 aquí,
    # como el None de siempre; nunca un extremo que se propaga.
    return number if math.isfinite(number) else 0.0


def _pct_es(ratio: float) -> str:
    """106,2 % — coma decimal, como el resto de la UI en castellano."""
    return f"{ratio * 100:.1f}".replace(".", ",") + " %"


# Choques uniformes sobre el valor de las posiciones. No son una
# predicción ni un VaR: aritmética de apalancamiento («si todo cae un
# 20 %, tu patrimonio neto cae un 34,6 % porque debes dinero»).
SCENARIO_SHOCKS = (-0.20, -0.40)


def calculate_portfolio_risk(
    positions: list[dict],
    cash: list[dict],
    *,
    publish_amount: Callable[[float | Decimal], Decimal] | None = None,
    include_concentration_alerts: bool = True,
) -> dict:
    equity_value = sum(_to_float(position["market_value"]) for position in positions)
    gross_exposure = sum(abs(_to_float(position["market_value"])) for position in positions)
    # Varias cuentas en la misma divisa SUMAN: el dict por divisa pisaba el
    # saldo anterior y el total/pesos salían de una sola cuenta.
    cash_by_currency: dict[str, float] = defaultdict(float)
    cash_assets = margin_debt = 0.0
    for item in cash:
        amount = _to_float(item["balance"])
        cash_by_currency[item["currency"]] += amount
        cash_assets += max(amount, 0.0)
        margin_debt += max(-amount, 0.0)
    cash_by_currency = dict(cash_by_currency)
    # El dashboard compara importes publicados a céntimos. La resta se
    # hace antes de volver a float: 0,10 + 0,20 - 0,30 es exactamente cero.
    if publish_amount is not None:
        equity_published = publish_amount(equity_value)
        cash_published = publish_amount(cash_assets)
        debt_published = publish_amount(margin_debt)
        total_published = equity_published + cash_published - debt_published
        equity_value = float(equity_published)
        gross_exposure = float(publish_amount(gross_exposure))
        margin_debt = float(debt_published)
        total_value = float(total_published)
        net_positive = total_published > 0
    else:
        total_value = equity_value + cash_assets - margin_debt
        net_positive = total_value > 0
    # La caja disponible puede compensar el saldo neto, no borrar la deuda.
    # Los pesos de reparto usan la exposición bruta cuando hay margen.
    gross_basis = margin_debt > 0 and equity_value > 0
    weight_base = gross_exposure if gross_basis else total_value
    # Riesgo sobre el patrimonio NETO (auditoría 2026-12-15): el peso
    # bruto esconde el apalancamiento — ASTS salía como 61,2 % de la
    # cartera cuando era ~106 % del patrimonio neto y la exposición
    # bruta ~173 % del neto. Los pesos brutos se conservan (reparto
    # entre posiciones), pero concentración, sectores y escenarios se
    # miden también contra el neto, que es lo que se puede perder.
    # Con neto <= 0 los ratios sobre neto no significan nada: null,
    # nunca un porcentaje gigante o con el signo cambiado.

    def net_ratio(value: float) -> float | None:
        return value / total_value if net_positive else None

    sector_exposure = defaultdict(float)
    sector_exposure_net = defaultdict(float)
    factor_exposure = defaultdict(float)
    position_rows = []
    alerts = []

    for position in positions:
        value = _to_float(position["market_value"])
        weight = value / weight_base if weight_base else 0
        weight_net = net_ratio(value)
        sector_exposure[position["sector"]] += weight
        if weight_net is not None:
            sector_exposure_net[position["sector"]] += weight_net
        for tag in position.get("factor_tags", []):
            factor_exposure[tag] += weight
        position_rows.append({**position, "weight": weight, "weight_net": weight_net})

        # Concentración sobre el patrimonio neto cuando existe: es la
        # fracción de lo tuyo que depende de una sola empresa. Sin neto
        # positivo se cae al peso bruto de siempre.
        risk_weight = weight_net if weight_net is not None else weight
        # Concentración en valor absoluto: un corto del -50 % es el mayor
        # riesgo de la cartera y antes no disparaba ninguna alerta ni
        # encabezaba el top (orden descendente por peso firmado).
        if include_concentration_alerts and abs(risk_weight) > 0.20:
            short = " (posición corta)" if risk_weight < 0 else ""
            net_note = (
                f": es el {_pct_es(abs(weight_net))} de tu patrimonio neto"
                if weight_net is not None
                else ""
            )
            alerts.append(
                {
                    "severity": "high",
                    "ticker": position["ticker"],
                    "message": f"{position['ticker']} supera el 20 % de peso en la cartera{net_note}{short}",
                    "metric_value": risk_weight,
                    "threshold": 0.20,
                }
            )
        if include_concentration_alerts and "pre_fcf" in position.get("factor_tags", []) and abs(risk_weight) > 0.10:
            net_note = (
                f": es el {_pct_es(abs(weight_net))} de tu patrimonio neto"
                if weight_net is not None
                else ""
            )
            alerts.append(
                {
                    "severity": "medium",
                    "ticker": position["ticker"],
                    "message": f"{position['ticker']} es pre-FCF y supera el 10 % de peso en la cartera{net_note}",
                    "metric_value": risk_weight,
                    "threshold": 0.10,
                }
            )

    net_items = {item["currency"]: item for item in cash if item.get("net_of")}
    for currency, balance in cash_by_currency.items():
        if balance < 0:
            net = net_items.get(currency)
            if net:
                negative = ", ".join(
                    f"{cur} ({amount:,.2f})" for cur, amount in sorted(net["net_of"].items()) if amount < 0
                )
                message = f"El saldo neto de caja, convertido a {currency}, es negativo"
                if negative:
                    message += f" (saldo negativo en {negative})"
            else:
                message = f"El saldo de caja en {currency} es negativo"
            alerts.append(
                {
                    "severity": "high",
                    "ticker": None,
                    "message": message,
                    "metric_value": balance,
                    "threshold": 0,
                }
            )

    if margin_debt > 0 and all(balance >= 0 for balance in cash_by_currency.values()):
        alerts.append({
            "severity": "high",
            "ticker": None,
            "message": "Hay deuda de margen aunque el saldo neto de caja no sea negativo",
            "metric_value": margin_debt,
            "threshold": 0,
        })

    sorted_positions = sorted(position_rows, key=lambda row: abs(row["weight"]), reverse=True)
    top_1 = abs(sorted_positions[0]["weight"]) if sorted_positions else 0
    top_5 = sum(abs(row["weight"]) for row in sorted_positions[:5])
    net_weights = sorted(
        (abs(row["weight_net"]) for row in position_rows if row["weight_net"] is not None),
        reverse=True,
    )
    top_1_net = net_weights[0] if net_weights else None
    top_5_net = sum(net_weights[:5]) if net_weights else None

    # Escenarios uniformes: la deuda no cae con el mercado, así que el
    # patrimonio neto cae más que las posiciones (apalancamiento). El
    # choque se aplica al valor firmado: un corto gana cuando cae.
    scenarios = []
    for shock in SCENARIO_SHOCKS:
        if publish_amount is not None:
            # La vista publica también el delta a céntimos. Cuantizarlo
            # primero evita dividir por un residuo invisible en net_after.
            delta_published = publish_amount(equity_published * Decimal(str(shock)))
            net_after_published = total_published + delta_published
            delta, net_after = float(delta_published), float(net_after_published)
            net_after_positive = net_after_published > 0
        else:
            delta = equity_value * shock
            net_after = equity_value + delta + cash_assets - margin_debt
            net_after_positive = net_after > 0
        scenarios.append(
            {
                "shock_pct": shock,
                "delta_value": delta,
                "net_after": net_after,
                "net_change_pct": net_ratio(delta),
                "debt_pct_net_after": margin_debt / net_after if net_after_positive else None,
                "gross_exposure_pct_net_after": (
                    gross_exposure * (1 + shock) / net_after if net_after_positive else None
                ),
            }
        )
    # Caída uniforme que anula el patrimonio neto (solo con posiciones
    # netas largas y neto positivo). Es distancia a cero, NO distancia
    # a margin call: el bróker exige mantenimiento antes de llegar ahí
    # y ese requisito no llega a GerarAI (ver bloque margin).
    wipeout_shock_pct = (
        -total_value / equity_value if net_positive and equity_value > 0 else None
    )

    return {
        "total_value": total_value,
        "weight_basis": "gross_equity" if gross_basis else "total_with_cash",
        "equity_value": equity_value,
        "cash": cash_by_currency,
        "top_1_weight": top_1,
        "top_5_weight": top_5,
        # Riesgo sobre neto: null cuando el neto no es positivo.
        "gross_exposure_value": gross_exposure,
        "gross_exposure_pct_net": net_ratio(gross_exposure),
        "debt_pct_net": net_ratio(margin_debt),
        "top_1_weight_net": top_1_net,
        "top_5_weight_net": top_5_net,
        "sector_exposure_net": (
            dict(sorted(sector_exposure_net.items())) if net_positive else None
        ),
        "scenarios": scenarios,
        "wipeout_shock_pct": wipeout_shock_pct,
        # Margen: GerarAI no recibe del bróker el requisito de
        # mantenimiento, la liquidez excedente ni el tipo de interés
        # (sin esos datos en el repo ni en la sincronización), así que
        # distancia a margin call, buffer y coste anual son N/D
        # declarados una sola vez aquí, nunca estimados con un
        # porcentaje inventado. La deuda y su peso sobre el neto sí
        # son datos reales y van arriba (debt_pct_net).
        "margin": {
            "debt": margin_debt,
            "debt_pct_net": net_ratio(margin_debt),
            "maintenance_requirement": None,
            "distance_to_margin_call_pct": None,
            "interest_rate_annual": None,
            "annual_cost_estimate": None,
            "unavailable_reason": "no_broker_maintenance_or_rate_data",
        },
        "positions": sorted_positions,
        "sector_exposure": dict(sorted(sector_exposure.items())),
        "factor_exposure": dict(sorted(factor_exposure.items())),
        "alerts": alerts,
        "trace": {"method": "portfolio_risk_snapshot"},
    }
