"""Rebalanceo del plan con coste fiscal FIFO (sugerencias de venta).

Antes la sugerencia era un importe sin fiscalidad: vender para volver a la
banda podía materializar una ganancia (o una pérdida bloqueada por la regla
de los dos meses) sin que el plan lo dijera. Ahora cada venta lleva
``fiscal_fifo`` reutilizando el simulador fiscal (art. 37.2 y 33.5.f LIRPF,
criterio DGT V0152-26) y la escala del ahorro como banda. Sin lotes que
concilien, el total es ``sin_datos``: nunca un parcial como completo.
"""

from datetime import timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.models.entities import (
    Base,
    CashBalance,
    Company,
    Portfolio,
    Position,
    Transaction,
)
from app.services.investment_plan_service import InvestmentPlanService
from tests.test_investment_plan_service import _plan

TODAY = local_today()


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session
    engine.dispose()


def _company(db, ticker, sector="Technology"):
    company = Company(
        ticker=ticker, name=ticker, exchange="XETA", currency="EUR",
        sector=sector, industry=sector, company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _position(db, company, qty, value, base_currency="EUR"):
    db.add(Position(
        tenant_id=1, company_id=company.id, quantity=D(qty),
        market_price=D("1"), currency="EUR", base_currency=base_currency,
        market_value_base=D(value),
        as_of=TODAY,
    ))


def _buy(db, company, days_ago, qty, price):
    db.add(Transaction(
        tenant_id=1, company_id=company.id,
        trade_date=TODAY - timedelta(days=days_ago), action="buy",
        quantity=D(qty), price=D(price), fees=D("0"), currency="EUR",
    ))


def _sell_suggestion(db):
    drift = InvestmentPlanService().drift_analysis(db)
    sells = [s for s in drift["suggestions"] if s["direction"] == "sell"]
    assert len(sells) == 1
    return sells[0]


def test_ticker_sell_carries_fifo_gain_not_average_cost(db):
    # 10 @ 100 + 10 @ 200, valor 180/acción: vender 10 para volver al 25 %
    # es ganancia FIFO 800 (coste medio daría 300).
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[
        {"kind": "ticker", "label": "AAA", "target_pct": 25, "band_pct": 5},
        {"kind": "ticker", "label": "BBB", "target_pct": 75, "band_pct": 5},
    ])
    aaa = _company(db, "AAA")
    bbb = _company(db, "BBB")
    _buy(db, aaa, 400, "10", "100")
    _buy(db, aaa, 300, "10", "200")
    _position(db, aaa, "20", "3600")
    _position(db, bbb, "10", "3600")
    db.commit()

    suggestion = _sell_suggestion(db)
    assert suggestion["amount_base"] == 1800.0
    fiscal = suggestion["fiscal_fifo"]
    assert fiscal["status"] == "ok"
    assert fiscal["proceeds_eur"] == 1800.0
    assert fiscal["cost_eur"] == 1000.0
    assert fiscal["gain_eur"] == 800.0
    assert fiscal["computable_gain_eur"] == 800.0
    assert fiscal["blocked_loss_eur"] == 0.0
    # Banda de la escala del ahorro vigente (19 %-30 %), nunca cifra exacta.
    assert fiscal["tax_band_eur"] == {"min_eur": 152.0, "max_eur": 240.0}
    (ticker,) = fiscal["tickers"]
    assert ticker["quantity"] == 10.0
    assert ticker["lots"] == [{
        "date": (TODAY - timedelta(days=400)).isoformat(),
        "quantity": 10.0,
        "cost_eur": 1000.0,
        "currency": "EUR",
    }]
    assert "no asesoramiento fiscal" in fiscal["disclaimer"]


def test_partial_sell_loss_blocked_by_recent_buy(db):
    # Venta parcial con recompra previa dentro de 2 meses que sigue en
    # cartera: la pérdida entera queda bloqueada hoy (art. 33.5.f).
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[
        {"kind": "ticker", "label": "AAA", "target_pct": 25, "band_pct": 5},
        {"kind": "ticker", "label": "BBB", "target_pct": 75, "band_pct": 5},
    ])
    aaa = _company(db, "AAA")
    bbb = _company(db, "BBB")
    _buy(db, aaa, 400, "10", "200")
    _buy(db, aaa, 10, "10", "200")
    _position(db, aaa, "20", "1800")  # 90/acción
    _position(db, bbb, "10", "1800")
    db.commit()

    fiscal = _sell_suggestion(db)["fiscal_fifo"]
    assert fiscal["status"] == "ok"
    assert fiscal["gain_eur"] == -1100.0
    assert fiscal["blocked_loss_eur"] == 1100.0
    assert fiscal["computable_gain_eur"] == 0.0
    assert fiscal["tax_band_eur"] == {"min_eur": 0.0, "max_eur": 0.0}
    assert fiscal["tickers"][0]["blocked_quantity"] == 10.0
    assert "bloqueada" in fiscal["note"]


def test_sector_sell_splits_pro_rata_and_matches_spanish_label(db):
    # Objetivo «Tecnología» (como lo ve el usuario) sobre sector Technology:
    # la venta se reparte entre AAA y BBB en proporción a su valor.
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[
        {"kind": "sector", "label": "Tecnología", "target_pct": 25, "band_pct": 5},
        {"kind": "sector", "label": "Energy", "target_pct": 75, "band_pct": 5},
    ])
    aaa = _company(db, "AAA")
    bbb = _company(db, "BBB")
    ccc = _company(db, "CCC", sector="Energy")
    _buy(db, aaa, 400, "10", "100")
    _buy(db, bbb, 400, "10", "150")
    _position(db, aaa, "10", "2000")
    _position(db, bbb, "10", "2000")
    _position(db, ccc, "10", "4000")
    db.commit()

    suggestion = _sell_suggestion(db)
    assert suggestion["amount_base"] == 2000.0
    fiscal = suggestion["fiscal_fifo"]
    assert fiscal["status"] == "ok"
    assert fiscal["cost_eur"] == 1250.0  # 5 @ 100 + 5 @ 150
    assert fiscal["gain_eur"] == 750.0
    assert [t["proceeds_eur"] for t in fiscal["tickers"]] == [1000.0, 1000.0]


def test_sell_without_reconciling_lots_is_sin_datos_not_partial(db):
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[
        {"kind": "ticker", "label": "AAA", "target_pct": 25, "band_pct": 5},
        {"kind": "ticker", "label": "BBB", "target_pct": 75, "band_pct": 5},
    ])
    aaa = _company(db, "AAA")
    bbb = _company(db, "BBB")
    _position(db, aaa, "20", "3600")  # sin compras guardadas
    _position(db, bbb, "10", "3600")
    db.commit()

    fiscal = _sell_suggestion(db)["fiscal_fifo"]
    assert fiscal["status"] == "sin_datos"
    assert "lotes FIFO" in fiscal["reason"]
    assert fiscal["proceeds_eur"] == 1800.0
    assert fiscal["cost_eur"] is None
    assert fiscal["gain_eur"] is None
    assert fiscal["tax_band_eur"] is None


def test_non_eur_base_has_no_fiscal_scenario(db):
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[
        {"kind": "ticker", "label": "AAA", "target_pct": 25, "band_pct": 5},
        {"kind": "ticker", "label": "BBB", "target_pct": 75, "band_pct": 5},
    ])
    portfolio = db.scalar(select(Portfolio))
    portfolio.base_currency = "USD"
    aaa = _company(db, "AAA")
    bbb = _company(db, "BBB")
    _buy(db, aaa, 400, "20", "100")
    _position(db, aaa, "20", "3600", base_currency="USD")
    _position(db, bbb, "10", "3600", base_currency="USD")
    db.commit()

    fiscal = _sell_suggestion(db)["fiscal_fifo"]
    assert fiscal["status"] == "sin_datos"
    assert "divisa base no es EUR" in fiscal["reason"]
    assert fiscal["proceeds_eur"] is None
    assert fiscal["gain_eur"] is None


def test_cash_target_sell_is_no_aplica(db):
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[
        {"kind": "asset_class", "label": "Cash", "target_pct": 10, "band_pct": 5},
    ])
    db.add(CashBalance(tenant_id=1, currency="EUR", balance=D("1000"), as_of=TODAY))
    db.commit()

    fiscal = _sell_suggestion(db)["fiscal_fifo"]
    assert fiscal["status"] == "no_aplica"
    assert fiscal["gain_eur"] is None


@pytest.mark.parametrize(("exchange", "status", "blocked"), [
    ("OTC", "ok", 1100.0),
    ("BME", "sin_datos", None),
])
def test_plan_does_not_offer_two_month_offset_for_uncovered_or_unknown_market(db, exchange, status, blocked):
    _plan(InvestmentPlanService(), db, target_allocations=[
        {"kind": "ticker", "label": "AAA", "target_pct": 25, "band_pct": 5},
        {"kind": "ticker", "label": "BBB", "target_pct": 75, "band_pct": 5},
    ])
    aaa = _company(db, "AAA")
    aaa.exchange = exchange
    bbb = _company(db, "BBB")
    _buy(db, aaa, 400, "10", "200")
    _buy(db, aaa, 180, "10", "200")
    _position(db, aaa, "20", "1800")
    _position(db, bbb, "10", "1800")
    db.commit()
    fiscal = _sell_suggestion(db)["fiscal_fifo"]
    assert fiscal["status"] == status and fiscal["blocked_loss_eur"] == blocked
    if status == "ok":
        assert fiscal["computable_gain_eur"] == 0
        assert fiscal["tickers"][0]["wash_sale_rule"] == "es-irpf-1y"
        assert fiscal["repurchase_deadline"] == fiscal["tickers"][0]["repurchase_deadline"]
    else:
        assert fiscal["repurchase_deadline"] is None and fiscal["computable_gain_eur"] is None
