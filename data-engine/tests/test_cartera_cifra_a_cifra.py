"""Cartera cifra a cifra (iteracion 3): coste/FX/XIRR/TWR sin inventar.

- El coste derivado del ledger no se deriva tras una sobreventa ni se
  presenta si la cantidad reconstruida no es la de la posicion.
- TWRR y MWRR/XIRR solo se comparan sobre el mismo tramo alineado.
- Un FX NaN/infinito no reparte la G/P: desconocido, no NaN.
"""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from app.services.fx_attribution import split_unrealized_pnl
from app.services.ibkr_cost_reconciliation import derived_cost_from_trades
from app.services.portfolio_performance import performance_from_segment, xirr


def _trade(action, quantity, price, day=1):
    return SimpleNamespace(
        action=action, quantity=Decimal(str(quantity)),
        price=Decimal(str(price)), fees=Decimal("0"), currency="USD",
        trade_date=date(2026, 1, day), id=day,
    )


def test_coste_derivado_tras_sobreventa_no_se_inventa():
    trades = [_trade("buy", 5, 10, 1), _trade("sell", 8, 12, 2),
              _trade("buy", 3, 20, 3)]
    assert derived_cost_from_trades(trades, "USD") is None


def test_coste_derivado_cuadra_cantidad_y_coste():
    trades = [_trade("buy", 10, 10, 1), _trade("sell", 4, 15, 2)]
    derived = derived_cost_from_trades(trades, "USD")
    assert derived is not None
    assert derived["trades_quantity"] == 6
    assert derived["cost_basis_native"] == 60
    assert derived["average_cost"] == 10


def _row(day, nav, flow=0):
    return SimpleNamespace(
        snapshot_date=date(2026, 1, 1) + timedelta(days=day),
        total_value_base=nav, net_external_flow_base=flow,
        base_currency="EUR", metadata_={},
    )


def test_twrr_xirr_tramo_alineado_cuadra():
    segment = [_row(0, 1000), _row(40, 1100)]
    result = performance_from_segment(segment, [0.10])
    assert result["status"] == "ok"
    assert abs(result["twrr_cumulative"] - 0.10) < 1e-12
    assert result["mwrr_xirr"] is not None
    assert abs(result["timing_effect"]) < 0.02


def test_xirr_act365_misma_cifra_que_inteligencia():
    # Convención canónica ACT/365 (solve_xirr/pyxirr en inteligencia):
    # -1.000 -> +1.100 en 365 días es 10,00 % exacto. Con 365,25 el
    # tearsheet pintaba 10,0072 % (10,01 % a dos decimales) y en bajada
    # -10,0065 % frente al -10,00 % de la otra superficie.
    assert abs(xirr([(date(2025, 1, 1), -1000.0),
                     (date(2026, 1, 1), 1100.0)]) - 0.10) < 1e-9
    assert abs(xirr([(date(2025, 1, 1), -1000.0),
                     (date(2026, 1, 1), 900.0)]) + 0.10) < 1e-9


def test_twrr_anualizado_y_mwrr_misma_convencion_sin_flujos():
    # Sin flujos externos MWRR y TWRR anualizado son la misma tasa:
    # NAV 1.000 -> 1.100 en 365 días, ambos 10,00 % y timing 0 exacto.
    segment = [_row(0, 1000), _row(365, 1100)]
    result = performance_from_segment(segment, [0.10])
    assert result["status"] == "ok"
    assert abs(result["twrr_annualized"] - 0.10) < 1e-12
    assert abs(result["mwrr_xirr"] - 0.10) < 1e-9
    assert abs(result["timing_effect"]) < 1e-9


def test_retornos_desalineados_no_comparan_periodos_distintos():
    segment = [_row(0, 1000), _row(40, 1100), _row(80, 1200),
               _row(120, 1300)]
    result = performance_from_segment(segment, [0.10])
    assert result["status"] == "insufficient_data"
    assert result["reason"] == "retornos_desalineados"
    assert result["twrr_cumulative"] is None
    assert result["mwrr_xirr"] is None


def test_retorno_y_flujo_no_finitos_no_salen_como_cifra():
    segment = [_row(0, 1000), _row(40, 1100)]
    assert performance_from_segment(segment, [float("nan")])["reason"] == \
        "retorno_no_finito"
    segment[1].net_external_flow_base = float("inf")
    assert performance_from_segment(segment, [0.10])["reason"] == \
        "flujo_no_finito"
    assert xirr([(date(2026, 1, 1), -1000),
                 (date(2026, 3, 1), float("nan"))]) is None


def test_fx_no_finito_es_desconocido_no_nan():
    assert split_unrealized_pnl(
        unrealized_native=100, unrealized_base=90,
        fx_rate_now=float("nan")) == (None, None)
    price, fx = split_unrealized_pnl(
        unrealized_native=100, unrealized_base=90, fx_rate_now=0.8)
    assert price + fx == 90
