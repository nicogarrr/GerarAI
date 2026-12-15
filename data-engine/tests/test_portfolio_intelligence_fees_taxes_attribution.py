"""Attribution: dividendos, comisiones e impuestos del ledger (P1).

- fees = comisiones buy/sell (campo fees) + filas cash ``fee`` en la ventana
  del retorno de precio, como componente negativo sobre el coste nativo.
- taxes = retenciones ``withholding`` (con signo: devolucion resta), idem.
- Sin ledger registrado el componente es N/D (None), nunca un 0,0 % medido;
  con ledger y sin importe en ventana, el 0 si es medido.
- Filas cash no canonicas o en otra divisa dejan el componente desconocido
  y la incompletitud se propaga al total y al residuo (multiple).
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Company,
    FinancialFact,
    MarketPrice,
    Portfolio,
    Position,
    Transaction,
)
from app.services.portfolio_intelligence_service import PortfolioIntelligenceService

CUTOFF = date(2026, 1, 1)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _setup(db, ticker="FEE", currency="USD"):
    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency=currency,
        sector="S", industry="I", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    position = Position(
        company_id=company.id, quantity=Decimal("10"),
        average_cost=Decimal("10"), cost_basis_native=Decimal("100"),
        market_value=Decimal("200"), market_price=Decimal("20"),
        currency=currency, base_currency="EUR",
        fx_rate=None, as_of=date(2026, 6, 1),
    )
    db.add(position)
    prices = []
    for day, adj in [(date(2026, 1, 2), 100), (date(2026, 6, 1), 110)]:
        price = MarketPrice(
            company_id=company.id, date=day, open=adj, high=adj, low=adj,
            close=adj, adj_close=Decimal(str(adj)), source="test",
        )
        db.add(price)
        prices.append(price)
    db.commit()
    return company, position, prices


def _tx(db, company, day, action, *, quantity="0", price="0", fees="0", currency="USD"):
    db.add(Transaction(
        company_id=company.id, trade_date=day, action=action,
        quantity=Decimal(quantity), price=Decimal(price), fees=Decimal(fees),
        currency=currency, raw_payload={},
    ))
    db.commit()


def _attribution(db, company, position, prices):
    return PortfolioIntelligenceService()._attribution(
        db, [(position, company)], {company.id: 1.0}, {company.id: prices}, CUTOFF
    )


def test_fees_and_taxes_are_negative_components_in_window(db):
    company, position, prices = _setup(db)
    _tx(db, company, date(2026, 2, 1), "buy", quantity="10", price="10", fees="1")
    _tx(db, company, date(2026, 3, 1), "fee", price="0.50")
    _tx(db, company, date(2026, 3, 15), "dividend", price="10")
    _tx(db, company, date(2026, 3, 15), "withholding", price="2")
    # Fuera de la ventana del retorno de precio: no entra en el componente.
    _tx(db, company, date(2025, 6, 1), "withholding", price="5")
    _tx(db, company, date(2025, 6, 1), "fee", price="5")

    out = _attribution(db, company, position, prices)
    row = out["positions"][0]
    assert row["fees_known"] is True
    assert row["taxes_known"] is True
    assert row["components"]["dividends"] == pytest.approx(0.10)
    assert row["components"]["fees"] == pytest.approx(-0.015)
    assert row["components"]["taxes"] == pytest.approx(-0.02)
    assert out["portfolio_components"]["fees"] == pytest.approx(-0.015)
    assert out["portfolio_components"]["taxes"] == pytest.approx(-0.02)


def test_no_ledger_is_nd_not_zero(db):
    company, position, prices = _setup(db, ticker="NOLEDGER")
    out = _attribution(db, company, position, prices)
    row = out["positions"][0]
    assert row["fees_known"] is False
    assert row["taxes_known"] is False
    assert row["components"]["fees"] is None
    assert row["components"]["taxes"] is None
    assert row["components"]["multiple"] is None
    assert "fees" in out["incomplete_components"]
    assert "taxes" in out["incomplete_components"]


def test_ledger_without_amount_in_window_is_measured_zero(db):
    company, position, prices = _setup(db, ticker="ZERO")
    # Compra anterior a la ventana (su comision no es del periodo) y
    # dividendo en ventana sin retencion registrada en ese ledger.
    _tx(db, company, date(2025, 6, 1), "buy", quantity="10", price="10", fees="3")
    _tx(db, company, date(2026, 3, 15), "dividend", price="10")

    row = _attribution(db, company, position, prices)["positions"][0]
    assert row["components"]["fees"] == pytest.approx(0.0)
    assert row["components"]["taxes"] == pytest.approx(0.0)


def test_ambiguous_cash_rows_leave_components_unknown(db):
    company, position, prices = _setup(db, ticker="AMB")
    _tx(db, company, date(2026, 2, 1), "buy", quantity="10", price="10", fees="1")
    _tx(db, company, date(2026, 3, 1), "fee", quantity="100", price="0.01")
    _tx(db, company, date(2026, 3, 15), "dividend", price="10")
    _tx(db, company, date(2026, 3, 15), "withholding", quantity="100", price="0.02")

    out = _attribution(db, company, position, prices)
    row = out["positions"][0]
    assert row["components"]["fees"] is None
    assert row["components"]["taxes"] is None
    assert out["portfolio_components"]["fees"] is None
    assert out["portfolio_components"]["taxes"] is None


def test_foreign_currency_fees_are_not_mixed_into_native_cost(db):
    company, position, prices = _setup(db, ticker="FXFEE", currency="USD")
    _tx(db, company, date(2026, 2, 1), "buy", quantity="10", price="10", fees="1", currency="EUR")

    row = _attribution(db, company, position, prices)["positions"][0]
    assert row["fees_known"] is False
    assert row["components"]["fees"] is None


def test_components_close_the_identity_when_all_measured(db):
    company, position, prices = _setup(db, ticker="CLOSE", currency="EUR")
    prices[0].date = date(2025, 1, 2)
    prices[0].adj_close = Decimal("100")
    prices[1].adj_close = Decimal("120")
    for year, metric, value in [
        (2025, "eps_diluted", "1.0"), (2026, "eps_diluted", "1.1"),
        (2025, "shares_diluted", "100"), (2026, "shares_diluted", "100"),
    ]:
        db.add(FinancialFact(
            tenant_id=db.info.get("tenant_id"), company_id=company.id,
            metric=metric, value=Decimal(value), unit="EUR",
            period=f"FY{year}", fiscal_year=year, fiscal_quarter="FY",
            source_type="test",
        ))
    db.commit()
    _tx(db, company, date(2026, 2, 1), "buy", quantity="10", price="10", fees="1.50", currency="EUR")
    _tx(db, company, date(2026, 3, 15), "dividend", price="10", currency="EUR")
    _tx(db, company, date(2026, 3, 15), "withholding", price="2", currency="EUR")

    row = _attribution(db, company, position, prices)["positions"][0]
    components = row["components"]
    assert row["total_return"] == pytest.approx(0.20)
    assert components["fees"] == pytest.approx(-0.015)
    assert components["taxes"] == pytest.approx(-0.02)
    assert components["multiple"] is not None
    decomposed = (
        components["fundamental_growth"] + components["multiple"]
        + components["dividends"] + components["fees"] + components["taxes"]
        + components["buybacks"] + components["dilution"] + components["fx"]
    )
    assert decomposed == pytest.approx(row["total_return"])


@pytest.mark.parametrize("basis, currency, expected", [
    ("300", "USD", 0.025),
    (None, "USD", None),
    ("300", "EUR", None),
])
def test_attribution_uses_company_ledger_once_across_accounts(db, basis, currency, expected):
    company, position, prices = _setup(db)
    second = Position(company_id=company.id, currency=currency,
                      cost_basis_native=Decimal(basis) if basis else None)
    _tx(db, company, date(2026, 3, 15), "dividend", price="10")
    _tx(db, company, date(2026, 2, 1), "buy", quantity="10", price="10", fees="10")
    out = PortfolioIntelligenceService()._attribution(
        db, [(position, company), (second, company)], {company.id: 1.0}, {company.id: prices}, CUTOFF
    )
    row, = out["positions"]
    assert row["weight"] == 1.0
    assert row["components"]["dividends"] == expected
    assert row["components"]["fees"] == (-expected if expected else None)


def test_attribution_compares_cash_and_cost_in_the_same_unit(db):
    company, position, prices = _setup(db, currency="GBp")
    position.cost_basis_native = Decimal("10000")  # £100
    second = Position(company_id=company.id, currency="GBP", cost_basis_native=Decimal("100"))
    day = date(2026, 3, 15)
    _tx(db, company, day, "dividend", price="1000", currency="GBp")
    _tx(db, company, day, "dividend", price="10", currency="GBP")
    _tx(db, company, day, "withholding", price="200", currency="GBp")
    _tx(db, company, day, "fee", price="1", currency="GBP")
    out = PortfolioIntelligenceService()._attribution(
        db, [(position, company), (second, company)], {company.id: 1.0}, {company.id: prices}, CUTOFF
    )
    components = out["positions"][0]["components"]
    assert components["dividends"] == pytest.approx(20 / 200)
    assert components["fees"] == pytest.approx(-1 / 200)
    assert components["taxes"] == pytest.approx(-2 / 200)


def test_attribution_does_not_treat_foreign_dividends_as_native(db):
    company, position, prices = _setup(db)
    _tx(db, company, date(2026, 3, 15), "dividend", price="100", currency="EUR")
    out = _attribution(db, company, position, prices)
    assert out["positions"][0]["components"]["dividends"] is None
