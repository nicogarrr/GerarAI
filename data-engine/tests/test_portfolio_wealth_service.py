"""Patrimonio consolidado multibróker, rebalanceo, ingresos y decisiones."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    CashBalance,
    Company,
    CorporateAction,
    DividendRecord,
    InvestmentPlan,
    MarketPrice,
    Portfolio,
    Position,
    Transaction,
)
from app.services.portfolio_wealth_service import (
    PortfolioWealthService,
    RebalanceParams,
    normalize_interest_rate,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _company(db, ticker, sector="Tech"):
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="EUR",
        sector=sector, industry=sector, company_type="holding",
        valuation_model="unassigned", domicile_country="ES",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _portfolio(db, name):
    portfolio = Portfolio(name=name, base_currency="EUR", is_default=name == "Main")
    db.add(portfolio)
    db.commit()
    return portfolio


def _position(db, portfolio, company, *, qty, value, cost, source):
    position = Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal(qty), average_cost=Decimal("10"),
        market_price=Decimal("10"), market_value=Decimal(value),
        market_value_native=Decimal(value), market_value_base=Decimal(value),
        cost_basis_base=Decimal(cost) if cost is not None else None,
        currency="EUR", base_currency="EUR", source=source,
        as_of=date.today(),
    )
    db.add(position)
    db.commit()
    return position


def _seed_two_brokers(db):
    main = _portfolio(db, "Main")
    other = _portfolio(db, "Secundaria")
    aaa = _company(db, "AAA")
    bbb = _company(db, "BBB", sector="Salud")
    # AAA repartida entre dos brókers: 600 + 400 = 1000, coste 800.
    _position(db, main, aaa, qty="60", value="600", cost="480", source="ibkr")
    _position(db, other, aaa, qty="40", value="400", cost="320", source="degiro")
    _position(db, main, bbb, qty="50", value="500", cost="600", source="ibkr")
    db.add(CashBalance(currency="EUR", balance=Decimal("500"),
                       settled_cash=Decimal("500"),
                       interest_rate=Decimal("0.04"), source="ibkr",
                       as_of=date.today()))
    db.commit()
    return aaa, bbb


def test_consolidates_same_ticker_across_brokers_and_net_worth(db):
    _seed_two_brokers(db)
    out = PortfolioWealthService().build(db)
    wealth = out["wealth"]
    assert wealth["equity_base"] == 1500.0
    assert wealth["cash_assets_base"] == 500.0
    assert wealth["net_worth_base"] == 2000.0
    assert wealth["complete"] is True
    assert wealth["multi_broker_tickers"] == ["AAA"]
    assert wealth["other_assets"] == "SIN_DATOS"
    aaa = out["consolidated_positions"][0]
    assert aaa["ticker"] == "AAA"
    assert aaa["quantity"] == 100.0
    assert aaa["value_base"] == 1000.0
    assert aaa["unrealized_base"] == 200.0
    assert {b["source"] for b in aaa["brokers"]} == {"ibkr", "degiro"}
    by_broker = {b["label"]: b["value_base"] for b in wealth["by_broker"]}
    assert by_broker == {"ibkr": 1600.0, "degiro": 400.0}
    # Concentración sobre posiciones brutas (1500), no sobre el neto
    # (2000): AAA pesa 1000/1500.
    assert wealth["concentration"]["top_1_weight_pct"] == pytest.approx(1000 / 1500 * 100)
    assert wealth["concentration"]["top_5_weight_pct"] == pytest.approx(100.0)
    # Liquidez sobre activos brutos (1500 + 500), no sobre el neto.
    assert wealth["liquidity_pct"] == pytest.approx(500 / 2000 * 100)


def test_concentration_with_margin_debt_stays_in_range(db):
    # Regresión producción: con deuda de margen los pesos sobre el neto
    # daban top5 161 % y posiciones efectivas ~1 con 7 posiciones.
    main = _portfolio(db, "Main")
    values = [960, 200, 150, 120, 100, 80, 60]
    for index, value in enumerate(values):
        company = _company(db, f"P{index}")
        _position(db, main, company, qty="10", value=str(value), cost="10", source="ibkr")
    db.add_all([
        CashBalance(currency="EUR", balance=Decimal("60"),
                    settled_cash=Decimal("60"), source="ibkr",
                    as_of=date.today() - timedelta(days=14)),
        CashBalance(currency="EUR", balance=Decimal("-1100"),
                    settled_cash=Decimal("-1100"), source="ibkr", as_of=date.today()),
    ])
    db.commit()
    wealth = PortfolioWealthService().build(db)["wealth"]
    assert wealth["net_worth_base"] == pytest.approx(1670 + 60 - 1100)
    concentration = wealth["concentration"]
    assert concentration["top_1_weight_pct"] == pytest.approx(960 / 1670 * 100)
    assert concentration["top_5_weight_pct"] == pytest.approx(1530 / 1670 * 100)
    assert concentration["top_5_weight_pct"] <= 100
    assert 1 <= concentration["effective_positions"] <= 7
    # Liquidez sobre activos brutos (1670 + 60): sobre el neto (630)
    # inflaba el porcentaje y con más deuda pasaba del 100 %.
    assert wealth["liquidity_pct"] == pytest.approx(60 / 1730 * 100)
    assert 0 <= wealth["liquidity_pct"] <= 100
    assert wealth["weight_basis"]["liquidity_pct"] == "activos_brutos"
    assert wealth["weight_basis"]["by_sector"] == "patrimonio_neto"
    # Caja de hace 14 días mezclada con posiciones de hoy: se declara.
    assert wealth["cash_as_of_oldest"] == (
        date.today() - timedelta(days=14)
    ).isoformat()
    assert wealth["positions_as_of_oldest"] == date.today().isoformat()
    assert "no es un corte único de hoy" in wealth["note"]


def test_net_worth_closes_to_the_cent_it_displays(db):
    # Misma identidad que el resumen de Inicio/Cartera (A11): el neto
    # sale de los componentes redondeados. Cuantizando cada cifra desde
    # el crudo: 100,00 + 200,00 frente a un neto de 300,01.
    main = _portfolio(db, "Main")
    company = _company(db, "CENT")
    _position(db, main, company, qty="10", value="100.004", cost="50", source="ibkr")
    db.add(CashBalance(currency="EUR", balance=Decimal("200.004"),
                       settled_cash=Decimal("200.004"), source="ibkr",
                       as_of=date.today()))
    db.commit()
    wealth = PortfolioWealthService().build(db)["wealth"]
    assert wealth["equity_base"] == 100.0
    assert wealth["cash_assets_base"] == 200.0
    assert wealth["margin_debt_base"] == 0.0
    assert wealth["net_worth_base"] == (
        wealth["equity_base"] + wealth["cash_assets_base"]
        - wealth["margin_debt_base"]
    )
    assert wealth["gross_assets_base"] == 300.0
    # Liquidez recomputable desde las tarjetas: caja / bruto mostrado.
    assert wealth["liquidity_pct"] == pytest.approx(200.0 / 300.0 * 100)


def test_half_cent_rounds_like_inicio_not_bankers(db):
    # 100,005: Inicio/Cartera redondea mitad hacia fuera (100,01); el
    # HALF_EVEN por defecto de Decimal daba 100,00 en Patrimonio.
    main = _portfolio(db, "Main")
    company = _company(db, "HALF")
    _position(db, main, company, qty="10", value="100.005", cost="50", source="ibkr")
    db.commit()
    wealth = PortfolioWealthService().build(db)["wealth"]
    assert wealth["equity_base"] == 100.01
    assert wealth["net_worth_base"] == 100.01


def test_gross_assets_is_liquidity_denominator_with_short(db):
    # Bruto = largas + caja (denominador de liquidez), no equity neto
    # de cortos + caja: con un corto de 400 el bruto era 700 y la
    # liquidez no se podía recomputar desde lo mostrado.
    main = _portfolio(db, "Main")
    long_co = _company(db, "LONG")
    short_co = _company(db, "SHRT")
    _position(db, main, long_co, qty="10", value="1000", cost="900", source="ibkr")
    _position(db, main, short_co, qty="-4", value="-400", cost="10", source="ibkr")
    db.add(CashBalance(currency="EUR", balance=Decimal("100"),
                       settled_cash=Decimal("100"), source="ibkr",
                       as_of=date.today()))
    db.commit()
    wealth = PortfolioWealthService().build(db)["wealth"]
    assert wealth["equity_base"] == 600.0
    assert wealth["net_worth_base"] == 700.0
    assert wealth["gross_assets_base"] == 1100.0
    assert wealth["liquidity_pct"] == pytest.approx(100.0 / 1100.0 * 100)
    assert wealth["concentration"]["top_1_weight_pct"] == pytest.approx(100.0)


def test_mixed_dates_declared_by_range_not_only_oldest(db):
    # Mínimos coincidentes (caja y posiciones de hace 13 días) pero una
    # fila de caja de hoy: comparar solo los mínimos escondía la mezcla.
    main = _portfolio(db, "Main")
    company = _company(db, "DATE")
    position = _position(db, main, company, qty="10", value="1000",
                         cost="900", source="ibkr")
    position.as_of = date.today() - timedelta(days=13)
    db.add_all([
        CashBalance(currency="EUR", balance=Decimal("100"),
                    settled_cash=Decimal("100"), source="ibkr",
                    as_of=date.today() - timedelta(days=13)),
        CashBalance(currency="EUR", balance=Decimal("50"),
                    settled_cash=Decimal("50"), source="manual",
                    as_of=date.today()),
    ])
    db.commit()
    wealth = PortfolioWealthService().build(db)["wealth"]
    assert wealth["cash_as_of_oldest"] == wealth["positions_as_of_oldest"]
    assert wealth["cash_as_of_newest"] == date.today().isoformat()
    assert wealth["positions_as_of_newest"] == wealth["positions_as_of_oldest"]
    assert "no es un corte único de hoy" in wealth["note"]


def test_excluded_position_makes_total_partial_not_zero(db):
    main = _portfolio(db, "Main")
    usd = _company(db, "USDX")
    position = _position(db, main, usd, qty="10", value="100", cost="90", source="ibkr")
    position.currency = "USD"
    position.market_value_base = None
    position.cost_basis_base = None
    db.commit()
    out = PortfolioWealthService().build(db)
    assert out["wealth"]["complete"] is False
    assert out["excluded_positions"][0]["ticker"] == "USDX"
    assert out["label"] == "INFERIDO"


def test_rebalance_without_targets_invents_nothing(db):
    _seed_two_brokers(db)
    out = PortfolioWealthService().build(db)
    assert out["rebalance"]["status"] == "sin_objetivos"
    assert out["rebalance"]["trades"] == []


def test_rebalance_sells_overweight_buys_underweight_with_fees_tax_liquidity(db):
    aaa, bbb = _seed_two_brokers(db)
    # Patrimonio 2000. Objetivo AAA 25 % (500: vender 500), BBB 50 % (1000:
    # comprar 500). Reserva caja 10 % = 200; caja 500 + venta neta financia.
    db.add(InvestmentPlan(
        monthly_contribution=Decimal("100"),
        monthly_contribution_currency="EUR",
        start_date=date.today(), horizon_years=10, status="active",
        target_allocations=[
            {"kind": "ticker", "label": "AAA", "target_pct": 25, "band_pct": 5},
            {"kind": "ticker", "label": "BBB", "target_pct": 50, "band_pct": 5},
        ],
    ))
    for company, volume in ((aaa, 1000), (bbb, 10)):
        db.add(MarketPrice(company_id=company.id, date=date.today(),
                           close=Decimal("10"), volume=volume,
                           quote_currency="EUR", source="test"))
    db.commit()
    out = PortfolioWealthService().build(
        db,
        params=RebalanceParams(
            fee_fixed_base=Decimal("1"), fee_bps=Decimal("10"),
            min_trade_base=Decimal("50"), cash_reserve_pct=Decimal("10"),
        ),
    )
    rebalance = out["rebalance"]
    assert rebalance["status"] == "ok"
    trades = {t["ticker"]: t for t in rebalance["trades"]}
    assert trades["AAA"]["action"] == "sell"
    assert trades["AAA"]["amount_base"] == 500.0
    # Ganancia latente AAA: 200/1000 = 20 % de 500 = 100; IRPF ahorro 19 %.
    assert trades["AAA"]["estimated_tax_base"] == pytest.approx(19.0)
    assert trades["AAA"]["fee_base"] == pytest.approx(1.5)
    assert trades["BBB"]["action"] == "buy"
    assert trades["BBB"]["amount_base"] == 500.0
    # BBB: 50 acciones a 10 €; volumen 10/día al 10 % = 50 días.
    assert trades["BBB"]["estimated_days_to_trade"] == pytest.approx(50.0)
    assert rebalance["totals"]["cash_after_base"] == pytest.approx(500 - 1.5 - 19 - 501.5 + 500)
    assert rebalance["objective"]["horizon_years"] == 10


def _rebalance_plan(db, targets, **options):
    db.add(InvestmentPlan(
        monthly_contribution=Decimal("0"), start_date=date.today(),
        horizon_years=5, status="active",
        target_allocations=[
            {"kind": "ticker", "label": ticker, "target_pct": weight, "band_pct": 0}
            for ticker, weight in targets.items()
        ],
    ))
    db.commit()
    return PortfolioWealthService().build(
        db, params=RebalanceParams(**options), today=date(2025, 12, 31),
    )["rebalance"]


def test_rebalance_progressive_tax_aggregates_gains_before_funding_buys(db):
    main = _portfolio(db, "Main")
    for ticker in ("AAA", "BBB"):
        _position(db, main, _company(db, ticker), qty="1000", value="10000", cost="5000", source="manual")
    _position(db, main, _company(db, "CCC"), qty="100", value="1000", cost="1000", source="manual")

    result = _rebalance_plan(db, {"AAA": 0, "BBB": 0, "CCC": 100})
    trades = {trade["ticker"]: trade for trade in result["trades"]}
    # Dos ganancias de 5.000: 6.000 × 19 % + 4.000 × 21 %, no dos veces el primer tramo.
    assert result["totals"]["estimated_tax_base"] == 1980.0
    assert [trades[t]["estimated_tax_base"] for t in ("AAA", "BBB")] == [990.0, 990.0]
    assert trades["CCC"]["amount_base"] == 18020.0
    assert result["totals"]["cash_after_base"] == 0.0


def test_rebalance_allocates_rounding_cent_only_once_and_never_to_loss(db):
    main = _portfolio(db, "Main")
    for ticker in ("AAA", "BBB", "CCC", "LOSS"):
        _position(db, main, _company(db, ticker), qty="1", value="10",
                  cost="12" if ticker == "LOSS" else "9.98", source="manual")
    result = _rebalance_plan(db, {"AAA": 0, "BBB": 0, "CCC": 0, "LOSS": 0})
    taxes = {t["ticker"]: t["estimated_tax_base"] for t in result["trades"]}
    assert result["totals"]["estimated_tax_base"] == 0.01
    assert sum(taxes.values()) == 0.01 and taxes["LOSS"] == 0.0
    assert result["totals"]["cash_after_base"] == 39.99


def test_rebalance_unverified_cost_stays_unknown_not_zero(db):
    main = _portfolio(db, "Main")
    for ticker, cost in [("AAA", None), ("BBB", "50")]:
        _position(db, main, _company(db, ticker), qty="10", value="100", cost=cost, source="manual")
    result = _rebalance_plan(db, {"AAA": 0, "BBB": 0})
    taxes = {t["ticker"]: t["estimated_tax_base"] for t in result["trades"]}
    assert taxes == {"AAA": None, "BBB": 9.5}
    assert result["totals"]["estimated_tax_base"] is None
    assert result["totals"]["tax_status"] == "SIN_DATOS"


def test_rebalance_does_not_spend_twice_when_first_fee_exhausts_cash(db):
    main = _portfolio(db, "Main")
    for ticker in ("AAA", "BBB"):
        _position(db, main, _company(db, ticker), qty="1", value="10", cost="10", source="manual")
    db.add(CashBalance(currency="EUR", balance=Decimal("10"), settled_cash=Decimal("10"),
                       source="manual", as_of=date.today()))
    db.commit()
    result = _rebalance_plan(db, {"AAA": 60, "BBB": 40}, fee_fixed_base=Decimal("4"))
    assert [(t["ticker"], t["amount_base"]) for t in result["trades"]] == [("AAA", 6.0)]
    assert result["totals"]["cash_after_base"] == 0.0
    assert result["skipped"][0]["ticker"] == "BBB"


@pytest.mark.parametrize(
    ("cash", "reserve_pct", "expected_buy", "expected_cash"),
    [("0", "25", 25.0, 75.0), ("-30", "0", 70.0, 0.0), ("-100", "0", 0.0, 0.0)],
)
def test_rebalance_reserves_proceeds_before_new_buys(db, cash, reserve_pct, expected_buy, expected_cash):
    main = _portfolio(db, "Main")
    # Una tercera posición sin objetivo hace que el deseo de compra supere
    # la caja financiable incluso con deuda y objetivo limitado al 100 %.
    for ticker in ("AAA", "BBB", "CCC"):
        _position(db, main, _company(db, ticker), qty="10", value="100", cost="100", source="manual")
    db.add(CashBalance(currency="EUR", balance=Decimal(cash), settled_cash=Decimal(cash),
                       source="manual", as_of=date.today()))
    db.commit()
    result = _rebalance_plan(db, {"AAA": 0, "BBB": 100}, cash_reserve_pct=Decimal(reserve_pct))
    buys = [t for t in result["trades"] if t["action"] == "buy"]
    assert sum(t["amount_base"] for t in buys) == expected_buy
    assert result["totals"]["cash_after_base"] == expected_cash


def test_rebalance_resizes_buy_to_include_fixed_and_variable_fees(db):
    main = _portfolio(db, "Main")
    _position(db, main, _company(db, "AAA"), qty="1", value="10", cost="10", source="manual")
    db.add(CashBalance(currency="EUR", balance=Decimal("100"), settled_cash=Decimal("100"),
                       source="manual", as_of=date.today()))
    db.commit()
    result = _rebalance_plan(db, {"AAA": 100}, fee_fixed_base=Decimal("1"), fee_bps=Decimal("100"))
    # Máximo de céntimos completos: 98,01 + 1 + 1 % <= 100.
    assert result["trades"][0]["amount_base"] == 98.01
    assert result["totals"]["buys_scaled_to_liquidity"] is True
    assert result["totals"]["cash_after_base"] == 0.01


def test_rebalance_sector_sell_prefers_lowest_gain(db):
    main = _portfolio(db, "Main")
    winner = _company(db, "WIN")
    loser = _company(db, "LOS")
    _position(db, main, winner, qty="10", value="1000", cost="100", source="ibkr")
    _position(db, main, loser, qty="10", value="1000", cost="1500", source="ibkr")
    db.add(InvestmentPlan(
        monthly_contribution=Decimal("0"), start_date=date.today(),
        horizon_years=5, status="active",
        target_allocations=[
            {"kind": "sector", "label": "Tech", "target_pct": 50, "band_pct": 0},
        ],
    ))
    db.commit()
    out = PortfolioWealthService().build(db)
    trades = out["rebalance"]["trades"]
    # Patrimonio 2000, sector objetivo 1000: vender 1000, todo de LOS.
    assert [(t["ticker"], t["amount_base"]) for t in trades] == [("LOS", 1000.0)]
    assert trades[0]["estimated_tax_base"] == 0.0


def test_income_forecast_dividends_interest_and_cuts(db):
    aaa, _bbb = _seed_two_brokers(db)
    db.add(DividendRecord(
        company_id=aaa.id, ex_date=date.today() - timedelta(days=30),
        amount=Decimal("1"), currency="EUR", source="test",
    ))
    db.add(CashBalance(currency="EUR", balance=Decimal("1000"),
                       settled_cash=Decimal("1000"),
                       interest_rate=Decimal("0"), source="manual",
                       as_of=date.today()))
    db.commit()
    out = PortfolioWealthService().build(db)
    income = out["income_forecast"]
    # 100 acciones AAA x 1 € = 100 € dividendos; interés 500 x 4 % = 20 €.
    assert income["scenarios"]["base"]["annual_dividends_base"] == pytest.approx(100.0)
    assert income["scenarios"]["base"]["annual_interest_base"] == pytest.approx(20.0)
    assert income["scenarios"]["dividendos_menos_50"]["annual_total_base"] == pytest.approx(70.0)
    assert income["scenarios"]["sin_dividendos"]["annual_total_base"] == pytest.approx(20.0)
    # Tipos -200 pb: 4 % -> 2 % sobre 500 = 10 €.
    cut = income["scenarios"]["dividendos_menos_50_tipos_menos_200pb"]
    assert cut["annual_interest_base"] == pytest.approx(10.0)
    # La caja manual sin tipo no inventa interés: sale listada.
    assert income["cash_without_known_rate"][0]["source"] == "manual"


def test_interest_rate_normalization_percent_vs_fraction():
    assert normalize_interest_rate(Decimal("4.83")) == Decimal("0.0483")
    assert normalize_interest_rate(Decimal("0.015")) == Decimal("0.015")
    assert normalize_interest_rate(Decimal("0")) is None
    assert normalize_interest_rate(None) is None


def test_decisions_vs_alternatives_buy_sell_and_sin_datos(db):
    aaa, bbb = _seed_two_brokers(db)
    trade_day = date.today() - timedelta(days=90)
    db.add_all([
        # Compra AAA 10 @ 8 (comisión 1): hoy 10 @ 10 + dividendo 1/acción
        # posterior = 110 vs caja 81 -> +29.
        Transaction(company_id=aaa.id, trade_date=trade_day, action="buy",
                    quantity=Decimal("10"), price=Decimal("8"),
                    fees=Decimal("1"), currency="EUR"),
        # Venta BBB 10 @ 12 (comisión 1): caja 119 vs no vender 10 @ 9 = 90
        # -> +29.
        Transaction(company_id=bbb.id, trade_date=trade_day, action="sell",
                    quantity=Decimal("10"), price=Decimal("12"),
                    fees=Decimal("1"), currency="EUR"),
    ])
    db.add_all([
        MarketPrice(company_id=aaa.id, date=date.today(), close=Decimal("10"),
                    quote_currency="EUR", source="test"),
        MarketPrice(company_id=bbb.id, date=date.today(), close=Decimal("9"),
                    quote_currency="EUR", source="test"),
        DividendRecord(company_id=aaa.id, ex_date=trade_day + timedelta(days=10),
                       amount=Decimal("1"), currency="EUR", source="test"),
    ])
    db.commit()
    out = PortfolioWealthService().build(db)
    decisions = out["decisions"]
    by_ticker = {i["ticker"]: i for i in decisions["items"]}
    assert by_ticker["AAA"]["difference_vs_alternative"] == pytest.approx(29.0)
    assert by_ticker["AAA"]["alternative"] == "mantener_caja"
    assert by_ticker["BBB"]["difference_vs_alternative"] == pytest.approx(29.0)
    assert by_ticker["BBB"]["alternative"] == "no_vender"
    assert decisions["by_currency"][0]["beat_alternative"] == 2

    # Un split posterior rompe la comparabilidad: SIN_DATOS, no cifra.
    db.add(CorporateAction(company_id=aaa.id, action_type="split",
                           effective_date=trade_day + timedelta(days=5),
                           ratio=Decimal("2"), source="test"))
    db.commit()
    out = PortfolioWealthService().build(db)
    aaa_item = next(i for i in out["decisions"]["items"] if i["ticker"] == "AAA")
    assert aaa_item["status"] == "SIN_DATOS"
    assert aaa_item["difference_vs_alternative"] is None


# -- fuente única de coste/G/P con Cartera ---------------------------------
# Regresión: Patrimonio leía cost_basis_base crudo y enseñaba G/P mientras
# Cartera/posiciones enmascaraban ese coste (conciliación IBKR, coste cero
# o ausente, sin cotización). La puerta es la misma en todas las pestañas.

def _only_position(db):
    out = PortfolioWealthService().build(db)
    assert len(out["consolidated_positions"]) == 1
    return out["consolidated_positions"][0]


def test_unrealized_pct_is_gain_over_cost_in_percentage_points(db):
    main = _portfolio(db, "Main")
    win = _company(db, "WIN")
    _position(db, main, win, qty="10", value="1000", cost="800", source="manual")
    row = _only_position(db)
    assert row["cost_base"] == 800.0
    assert row["unrealized_base"] == 200.0
    # 200/800 = +25 %, en puntos porcentuales como gainPercent en Cartera
    # (no 0,25 ni 2500).
    assert row["unrealized_pct"] == pytest.approx(25.0)


def test_zero_cost_is_unknown_not_full_value_gain(db):
    main = _portfolio(db, "Main")
    gift = _company(db, "GIFT")
    position = _position(db, main, gift, qty="10", value="1000", cost="0",
                         source="manual")
    position.average_cost = Decimal("0")
    db.commit()
    row = _only_position(db)
    assert row["value_base"] == 1000.0
    assert row["cost_base"] is None
    assert row["unrealized_base"] is None
    assert row["unrealized_pct"] is None


def test_ibkr_cost_under_review_is_masked_like_positions(db):
    # IBKR Flex sin compras nativas comparables: /positions enmascara el
    # coste (not_comparable); Patrimonio no puede publicar su G/P.
    main = _portfolio(db, "Main")
    flex = _company(db, "FLEX")
    position = _position(db, main, flex, qty="10", value="1000", cost="800",
                         source="ibkr_flex")
    position.cost_basis_native = Decimal("800")
    db.commit()
    row = _only_position(db)
    assert row["value_base"] == 1000.0
    assert row["cost_base"] is None
    assert row["unrealized_base"] is None
    assert row["unrealized_pct"] is None


def test_cost_in_another_base_currency_is_not_relabelled(db):
    main = _portfolio(db, "Main")
    usd = _company(db, "USDB")
    position = _position(db, main, usd, qty="10", value="1000", cost="800",
                         source="manual")
    # El coste guardado está en USD y el patrimonio se pide en EUR: sumarlo
    # como euros inventaba la G/P. El valor sí se deriva del nativo en EUR.
    position.base_currency = "USD"
    db.commit()
    row = _only_position(db)
    assert row["value_base"] == 1000.0
    assert row["cost_base"] is None
    assert row["unrealized_base"] is None


def test_last_buy_price_without_quote_publishes_no_pnl(db):
    # Sin cotización, el precio guardado es el de la última compra: Cartera
    # oculta la G/P (quote_missing) y Patrimonio hace lo mismo.
    main = _portfolio(db, "Main")
    ledger = _company(db, "LEDG")
    _position(db, main, ledger, qty="10", value="100", cost="100",
              source="postgres_ledger")
    db.add(Transaction(company_id=ledger.id, trade_date=date.today(),
                       action="buy", quantity=Decimal("10"),
                       price=Decimal("10"), fees=Decimal("0"),
                       currency="EUR"))
    db.commit()
    row = _only_position(db)
    assert row["value_base"] == 100.0
    assert row["cost_base"] is None
    assert row["unrealized_base"] is None
    assert row["unrealized_pct"] is None


def test_consolidated_cost_is_unknown_if_one_leg_is_masked(db):
    # Misma empresa en dos brókers, una pata sin coste verificable: el
    # consolidado no suma solo la pata conocida como si fuera el total.
    main = _portfolio(db, "Main")
    other = _portfolio(db, "Secundaria")
    mix = _company(db, "MIX")
    _position(db, main, mix, qty="10", value="600", cost="480", source="manual")
    _position(db, other, mix, qty="10", value="400", cost=None, source="manual")
    row = _only_position(db)
    assert row["value_base"] == 1000.0
    assert row["cost_base"] is None
    assert row["unrealized_base"] is None
    assert row["unrealized_pct"] is None


def test_rebalance_applies_progressive_tax_once_across_proposed_sales(db):
    main = _portfolio(db, "Main")
    for ticker in ("FIRST", "SECOND"):
        company = _company(db, ticker)
        _position(db, main, company, qty="100", value="10000", cost="6000", source="manual")
    db.add(InvestmentPlan(
        monthly_contribution=Decimal("0"), start_date=date.today(),
        horizon_years=5, status="active",
        target_allocations=[{"kind": "sector", "label": "Tech", "target_pct": 0, "band_pct": 0}],
    ))
    db.commit()
    out = PortfolioWealthService().build(db)["rebalance"]
    # Two gains of 4,000: 6,000 at 19% + 2,000 at 21% = 1,560.
    assert out["totals"]["estimated_tax_base"] == pytest.approx(1560.0)
    sells = [trade for trade in out["trades"] if trade["action"] == "sell"]
    assert [trade["estimated_tax_base"] for trade in sells] == [780.0, 780.0]
    assert out["totals"]["cash_after_base"] == pytest.approx(18440.0)
def test_income_uses_each_cash_row_balance_with_its_own_rate(db):
    db.add_all([
        CashBalance(currency="EUR", source="ibkr", balance=Decimal("100"),
                    interest_rate=Decimal("0.03"), as_of=date.today()),
        CashBalance(currency="EUR", source="ibkr", balance=Decimal("300"),
                    interest_rate=Decimal("0.05"), as_of=date.today()),
        CashBalance(currency="EUR", source="ibkr", balance=Decimal("-500"),
                    interest_rate=Decimal("0.10"), as_of=date.today()),
        CashBalance(currency="EUR", source="ibkr", balance=Decimal("200"),
                    interest_rate=Decimal("0"), as_of=date.today()),
    ])
    db.commit()
    income = PortfolioWealthService().build(db)["income_forecast"]
    assert income["annual_interest_base"] == pytest.approx(18.0)
    assert income["scenarios"]["base"]["annual_interest_base"] == pytest.approx(18.0)
    cut = income["scenarios"]["dividendos_menos_50_tipos_menos_200pb"]
    assert cut["annual_interest_base"] == pytest.approx(10.0)
    assert sorted(item["balance_base"] for item in income["interest_detail"]) == [100.0, 300.0]
    assert [item["balance_base"] for item in income["cash_without_known_rate"]] == [200.0]


def test_bcf11_fila_caja_duplicada_exacta_no_duplica_activos_ni_intereses(db):
    _seed_two_brokers(db)
    # Copia exacta de la caja ibkr (doble importación): no es otra caja.
    db.add(CashBalance(currency="EUR", balance=Decimal("500"),
                       settled_cash=Decimal("500"),
                       interest_rate=Decimal("0.04"), source="ibkr",
                       as_of=date.today()))
    db.commit()
    out = PortfolioWealthService().build(db)
    assert out["wealth"]["cash_assets_base"] == 500.0
    assert out["wealth"]["net_worth_base"] == 2000.0
    assert out["income_forecast"]["annual_interest_base"] == 20.0
