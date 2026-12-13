"""Rentabilidad historica con contabilidad completa (P0).

Con libro de cuenta (aportaciones/retiradas + saldo de caja) la
reconstruccion es NAV contable: posiciones + caja por divisa al FX del
dia, margen negativo restando, dividendos/comisiones/retenciones/
intereses dentro del retorno y solo flujos externos descontados. Sin esa
evidencia cae a solo-posiciones declarado, nunca a un NAV inventado.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    CashBalance,
    Company,
    FXRate,
    FxConversion,
    MarketPrice,
    Portfolio,
    Position,
    Transaction,
)
from app.services.portfolio_reconstruction_service import (
    SCOPE_FULL_ACCOUNTING,
    SCOPE_POSITIONS_ONLY,
    PortfolioReconstructionService,
    ledger_cash_effect,
)

D0 = date(2026, 9, 1)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        session.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
        session.commit()
        yield session


def _company(db, ticker="AAA", currency="EUR"):
    company = Company(
        ticker=ticker, name=ticker, exchange="X", currency=currency, sector="T",
        industry="I", company_type="holding", valuation_model="unassigned",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _price(db, company, day, close, quote_currency=None):
    db.add(MarketPrice(
        company_id=company.id, date=day, close=Decimal(str(close)),
        adj_close=Decimal(str(close)), source="t", quote_currency=quote_currency,
    ))


def _tx(db, company, day, action, qty, price, fees="0", currency="EUR", raw_payload=None):
    db.add(Transaction(
        company_id=company.id if company is not None else None, trade_date=day,
        action=action, quantity=Decimal(qty), price=Decimal(price),
        fees=Decimal(fees), currency=currency, raw_payload=raw_payload or {},
    ))


def _position(db, company, qty, value, currency="EUR"):
    db.add(Position(
        company_id=company.id, quantity=Decimal(qty), currency=currency,
        market_value=Decimal(value), market_value_base=Decimal(value), as_of=D0,
    ))


def _cash(db, currency, balance, as_of):
    db.add(CashBalance(currency=currency, balance=Decimal(balance), as_of=as_of, source="ibkr_flex"))


def test_ledger_cash_effect_signs():
    class Row:
        def __init__(self, action, quantity="0", price="0", fees="0", raw_payload=None):
            self.action = action
            self.quantity = Decimal(quantity)
            self.price = Decimal(price)
            self.fees = Decimal(fees)
            self.raw_payload = raw_payload or {}

    assert ledger_cash_effect(Row("buy", "10", "10", "1")) == (Decimal("-101"), False)
    assert ledger_cash_effect(Row("sell", "10", "10", "1")) == (Decimal("99"), False)
    assert ledger_cash_effect(Row("dividend", "1", "25")) == (Decimal("25"), False)
    # Interes de margen de IBKR: llega negativo y resta.
    assert ledger_cash_effect(Row("interest", "1", "-3")) == (Decimal("-3"), False)
    assert ledger_cash_effect(Row("fee", "1", "-2")) == (Decimal("-2"), False)
    assert ledger_cash_effect(Row("fee", "1", "2")) == (Decimal("-2"), False)
    assert ledger_cash_effect(Row("deposit", "1", "1000")) == (Decimal("1000"), True)
    # Retirada importada en negativo y manual en positivo: resta siempre.
    assert ledger_cash_effect(Row("withdrawal", "1", "-200")) == (Decimal("-200"), True)
    assert ledger_cash_effect(Row("withdrawal", "1", "200")) == (Decimal("-200"), True)
    assert ledger_cash_effect(Row("cash_misc", "1", "50", raw_payload={"type": "Deposit"})) == (
        Decimal("50"), True,
    )
    # Ambiguo: no se declara.
    assert ledger_cash_effect(Row("cash_misc", "1", "50")) is None
    assert ledger_cash_effect(Row("dividend", "25", "0.25")) is None
    assert ledger_cash_effect(Row("misterio", "1", "50")) is None


def test_full_accounting_dividend_fees_withholding_and_deposit(db):
    a = _company(db)
    # Deposito 1000, compra 10x100 con 1 de comision: NAV dia 0 = 999.
    _tx(db, None, D0, "deposit", "1", "1000")
    _tx(db, a, D0, "buy", "10", "100", fees="1")
    # Dia 1: precio plano, dividendo 20, retencion 3, comision suelta 2.
    _tx(db, a, D0 + timedelta(days=1), "dividend", "1", "20")
    _tx(db, a, D0 + timedelta(days=1), "withholding", "1", "3")
    _tx(db, None, D0 + timedelta(days=1), "fee", "1", "2")
    # Dia 2: precio +10 % y retirada externa de 114 (no es perdida).
    _tx(db, None, D0 + timedelta(days=2), "withdrawal", "1", "-114")
    for offset, close in enumerate([100, 100, 110]):
        _price(db, a, D0 + timedelta(days=offset), close)
    _position(db, a, "10", "1100")
    # Caja final: 1000 - 1001 + 20 - 3 - 2 - 114 = -100 (margen).
    _cash(db, "EUR", "-100", D0 + timedelta(days=2))
    db.commit()

    result = PortfolioReconstructionService().build(db)

    assert result.status == "ok" and result.usable
    assert result.scope == SCOPE_FULL_ACCOUNTING
    assert [row["value_base"] for row in result.series] == [999.0, 1014.0, 1000.0]
    assert [row["cash_value_base"] for row in result.series] == [-1.0, 14.0, -100.0]
    # Dia 1: (20 - 3 - 2) / 999. Dia 2: precio +100 sobre 1014, la
    # retirada se descuenta y no cuenta como -11 %.
    assert result.returns[D0 + timedelta(days=1)] == pytest.approx(15 / 999)
    assert result.returns[D0 + timedelta(days=2)] == pytest.approx(100 / 1014)
    accounting = result.accounting
    assert accounting["mode"] == "full" and accounting["blockers"] == []
    assert accounting["dividends_base"] == 20.0
    assert accounting["withholding_base"] == 3.0
    assert accounting["fees_base"] == 3.0  # 1 de la compra + 2 suelta
    assert accounting["external_flows_base"] == 886.0
    assert accounting["max_margin_debt_base"] == 100.0


def test_margin_leverage_and_margin_interest(db):
    a = _company(db)
    # Deposito 500, compra 10x100 a margen: caja -500, NAV 500.
    _tx(db, None, D0, "deposit", "1", "500")
    _tx(db, a, D0, "buy", "10", "100")
    # Dia 1: precio +10 % (NAV 600, +20 % apalancado) e interes de margen -5.
    _tx(db, None, D0 + timedelta(days=1), "interest", "1", "-5")
    _price(db, a, D0, 100)
    _price(db, a, D0 + timedelta(days=1), 110)
    _position(db, a, "10", "1100")
    _cash(db, "EUR", "-505", D0 + timedelta(days=1))
    db.commit()

    result = PortfolioReconstructionService().build(db)

    assert result.status == "ok"
    assert [row["value_base"] for row in result.series] == [500.0, 595.0]
    assert result.returns[D0 + timedelta(days=1)] == pytest.approx(95 / 500)
    assert result.accounting["interest_base"] == -5.0
    assert result.accounting["max_margin_debt_base"] == 505.0


def test_multi_currency_cash_fx_conversion_and_dividend(db):
    a = _company(db, "USDCo", currency="USD")
    # Deposito 1000 EUR, conversion a 1100 USD, compra 10x100 USD.
    _tx(db, None, D0, "deposit", "1", "1000", currency="EUR")
    db.add(FxConversion(
        trade_date=D0, disposed_currency="EUR", disposed_amount=Decimal("1000"),
        acquired_currency="USD", acquired_amount=Decimal("1100"),
    ))
    _tx(db, a, D0, "buy", "10", "100", currency="USD")
    # Dia 1: precio plano en USD, dividendo 11 USD, EUR/USD 0,90 -> 1,00:
    # la caja USD (100 + 11) y la posicion ganan por FX en base EUR.
    _tx(db, a, D0 + timedelta(days=1), "dividend", "1", "11", currency="USD")
    _price(db, a, D0, 100, quote_currency="USD")
    _price(db, a, D0 + timedelta(days=1), 100, quote_currency="USD")
    for offset, rate in enumerate(["0.90", "1.00"]):
        db.add(FXRate(
            base_currency="EUR", quote_currency="USD",
            rate_date=D0 + timedelta(days=offset), rate=Decimal(rate),
        ))
    _position(db, a, "10", "1000", currency="USD")  # 10x100 USD x 1,00
    _cash(db, "EUR", "0", D0 + timedelta(days=1))
    _cash(db, "USD", "111", D0 + timedelta(days=1))
    db.commit()

    result = PortfolioReconstructionService().build(db)

    assert result.status == "ok"
    # Dia 0: posicion 900 + caja 90 = 990 (la conversion costo 10 vs FX).
    # Dia 1: posicion 1000 + caja 111 = 1111.
    assert [row["value_base"] for row in result.series] == [990.0, 1111.0]
    assert result.returns[D0 + timedelta(days=1)] == pytest.approx(121 / 990)
    assert result.accounting["dividends_base"] == 11.0  # 11 USD x 1,00
    cash = {row["currency"]: row for row in result.series[-1]["cash_by_currency"]}
    assert cash["USD"]["balance_native"] == 111.0


def test_ambiguous_cash_misc_falls_back_declared(db):
    a = _company(db)
    _tx(db, None, D0, "deposit", "1", "1000")
    _tx(db, a, D0, "buy", "10", "100")
    _tx(db, None, D0 + timedelta(days=1), "cash_misc", "1", "50")
    _price(db, a, D0, 100)
    _price(db, a, D0 + timedelta(days=1), 110)
    _position(db, a, "10", "1100")
    _cash(db, "EUR", "50", D0 + timedelta(days=1))
    db.commit()

    result = PortfolioReconstructionService().build(db)

    # Sin NAV inventado: solo posiciones, con el bloqueo declarado.
    assert result.scope == SCOPE_POSITIONS_ONLY
    assert result.accounting["mode"] == "positions_only"
    assert any(b.startswith("ambiguous_cash_action:cash_misc") for b in result.accounting["blockers"])
    assert [row["value_base"] for row in result.series] == [1000.0, 1100.0]
    assert result.series[-1]["cash_value_base"] is None


def test_no_external_flows_falls_back_declared(db):
    a = _company(db)
    _tx(db, a, D0, "buy", "10", "100")
    _price(db, a, D0, 100)
    _price(db, a, D0 + timedelta(days=1), 110)
    _position(db, a, "10", "1100")
    _cash(db, "EUR", "0", D0 + timedelta(days=1))
    db.commit()

    result = PortfolioReconstructionService().build(db)

    assert result.scope == SCOPE_POSITIONS_ONLY
    assert "no_external_flows_recorded" in result.accounting["blockers"]


def test_stale_cash_balance_falls_back_declared(db):
    a = _company(db)
    _tx(db, None, D0, "deposit", "1", "1000")
    _tx(db, a, D0, "buy", "10", "100")
    _tx(db, a, D0 + timedelta(days=1), "dividend", "1", "20")
    _price(db, a, D0, 100)
    _price(db, a, D0 + timedelta(days=1), 100)
    _position(db, a, "10", "1000")
    # Saldo anterior al dividendo: no reconcilia con el libro.
    _cash(db, "EUR", "0", D0)
    db.commit()

    result = PortfolioReconstructionService().build(db)

    assert result.scope == SCOPE_POSITIONS_ONLY
    assert "cash_balance_stale_before_last_movement" in result.accounting["blockers"]


def test_short_position_is_a_liability_in_nav(db):
    a = _company(db)
    _tx(db, None, D0, "deposit", "1", "1000")
    # Venta en corto 10x100: caja 2000, pasivo -1000, NAV 1000.
    _tx(db, a, D0, "sell", "10", "100")
    _price(db, a, D0, 100)
    _price(db, a, D0 + timedelta(days=1), 90)
    _position(db, a, "-10", "-900")
    _cash(db, "EUR", "2000", D0 + timedelta(days=1))
    db.commit()

    result = PortfolioReconstructionService().build(db)

    assert result.status == "ok"
    assert [row["value_base"] for row in result.series] == [1000.0, 1100.0]
    assert result.returns[D0 + timedelta(days=1)] == pytest.approx(0.10)


def test_twr_rebuild_writes_full_accounting_snapshots(db, tmp_path):
    from sqlalchemy import select

    from app.models.entities import CashDailySnapshot, PortfolioDailySnapshot
    from app.services.twr_rebuild_service import TwrRebuildService

    a = _company(db)
    _tx(db, None, D0, "deposit", "1", "1000")
    _tx(db, a, D0, "buy", "10", "100")
    _tx(db, a, D0 + timedelta(days=1), "dividend", "1", "20")
    _price(db, a, D0, 100)
    _price(db, a, D0 + timedelta(days=1), 110)
    _position(db, a, "10", "1100")
    _cash(db, "EUR", "20", D0 + timedelta(days=1))
    db.commit()

    result = TwrRebuildService().apply(db, backup_path=tmp_path / "backup.json")
    db.commit()

    assert result["applied"] is True
    assert result["scope"] == SCOPE_FULL_ACCOUNTING
    rows = list(db.scalars(select(PortfolioDailySnapshot).order_by(
        PortfolioDailySnapshot.snapshot_date)).all())
    assert [(r.positions_value_base, r.cash_value_base, r.total_value_base) for r in rows] == [
        (Decimal("1000.00"), Decimal("0.00"), Decimal("1000.00")),
        (Decimal("1100.00"), Decimal("20.00"), Decimal("1120.00")),
    ]
    assert rows[0].net_external_flow_base == Decimal("1000.00")
    assert all(r.metadata_["positions_only"] is False for r in rows)
    assert float(rows[1].daily_return) == pytest.approx(0.12)
    cash_rows = list(db.scalars(select(CashDailySnapshot).order_by(
        CashDailySnapshot.snapshot_date)).all())
    assert [(c.currency, c.balance_native) for c in cash_rows] == [
        ("EUR", Decimal("0.00")), ("EUR", Decimal("20.00")),
    ]


def test_nonpositive_nav_is_declared_not_published(db):
    a = _company(db)
    _tx(db, None, D0, "deposit", "1", "100")
    _tx(db, a, D0, "buy", "10", "100")  # caja -900, NAV 100
    _price(db, a, D0, 100)
    _price(db, a, D0 + timedelta(days=1), 50)  # NAV -400
    _price(db, a, D0 + timedelta(days=2), 100)
    _position(db, a, "10", "1000")
    _cash(db, "EUR", "-900", D0 + timedelta(days=2))
    db.commit()

    result = PortfolioReconstructionService().build(db)

    assert result.status == "nonpositive_nav"
    assert not result.usable
    assert result.twr is None
