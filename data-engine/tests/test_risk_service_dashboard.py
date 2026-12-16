"""RiskService.dashboard contract tests.

The portfolio risk snapshot must convert everything to base currency
point-in-time, exclude - never guess - rows without an FX rate, and say
so through status, provenance and the missing_fx ledger.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, CashBalance, Company, Portfolio, Position
from app.services.risk_service import RiskService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, ticker: str) -> Company:
    company = Company(
        ticker=ticker, name=f"{ticker} Co", exchange="XETRA", currency="EUR",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def test_base_currency_position_and_cash_valued_without_fx(db):
    company = _company(db, "SAN")
    db.add(
        Position(
            company_id=company.id, quantity=Decimal("10"), market_price=Decimal("100"),
            currency="EUR", market_value_native=Decimal("1000"), market_value_base=None,
            as_of=date(2026, 9, 20),
        )
    )
    db.add(CashBalance(currency="EUR", balance=Decimal("500"), as_of=date(2026, 9, 21)))
    db.commit()

    result = RiskService().dashboard(db)
    assert result["status"] == "ok"
    assert result["base_currency"] == "EUR"
    assert result["missing_fx"] == []
    assert result["cash_native"] == {"EUR": 500.0}
    assert result["total_value"] == pytest.approx(1500.0)
    assert result["data_as_of"] == "2026-09-20"
    assert result["provenance"]["coverage"] == "ok"
    assert result["trace"]["excluded_for_missing_fx"] == 0


def test_position_without_base_value_excluded_and_reported(db):
    company = _company(db, "AAPL")
    db.add(
        Position(
            company_id=company.id, quantity=Decimal("5"), market_price=Decimal("200"),
            currency="USD", market_value=Decimal("1000"), market_value_base=None,
            as_of=date(2026, 9, 20),
        )
    )
    db.commit()

    result = RiskService().dashboard(db)
    assert result["status"] == "incomplete_fx"
    assert result["missing_fx"] == [
        {
            "kind": "position",
            "ticker": "AAPL",
            "quote_currency": "USD",
            "base_currency": "EUR",
            "as_of": "2026-09-20",
        }
    ]
    assert result["total_value"] == 0.0  # excluded, never guessed
    assert result["provenance"]["coverage"] == "partial"
    assert result["trace"]["excluded_for_missing_fx"] == 1
    assert result["trace"]["method"] == "portfolio_risk_snapshot_fx_v2"
    assert "on or before as_of" in result["trace"]["fx_policy"]
    assert "MAX_FX_AGE_DAYS" in result["trace"]["fx_policy"]


def test_cash_without_fx_rate_excluded_and_reported(db):
    db.add(CashBalance(currency="USD", balance=Decimal("800"), as_of=date(2026, 9, 20)))
    db.add(CashBalance(currency="EUR", balance=Decimal("200"), as_of=date(2026, 9, 20)))
    db.commit()

    result = RiskService().dashboard(db)
    assert result["status"] == "incomplete_fx"
    cash_missing = [m for m in result["missing_fx"] if m["kind"] == "cash"]
    assert cash_missing == [
        {
            "kind": "cash",
            "quote_currency": "USD",
            "base_currency": "EUR",
            "as_of": "2026-09-20",
        }
    ]
    # USD cash kept out of the base total; EUR cash counted at par.
    assert result["cash_native"] == {"USD": 800.0, "EUR": 200.0}
    assert result["total_value"] == pytest.approx(200.0)


def test_margin_breakdown_separates_positive_cash_and_debt(db):
    from app.models.entities import FXRate
    company = _company(db, "TEST")
    day = date(2026, 9, 20)
    db.add(Position(company_id=company.id, quantity=Decimal("10"),
                    market_value_base=Decimal("18000"), currency="EUR", as_of=day))
    db.add(CashBalance(currency="EUR", balance=Decimal("8000"), as_of=day))
    db.add(CashBalance(currency="USD", balance=Decimal("-20000"), as_of=day))
    db.add(FXRate(base_currency="EUR", quote_currency="USD", rate=Decimal("0.9"),
                  rate_date=day, source="synthetic"))
    db.commit()
    result = RiskService().dashboard(db)
    assert result["cash_assets_base"] == 8000
    assert result["margin_debt_base"] == 18000
    assert result["margin"]["debt"] == 18000
    assert result["debt_pct_net"] == pytest.approx(18000 / 8000)
    assert result["scenarios"][0]["debt_pct_net_after"] == pytest.approx(18000 / 4400)
    assert result["cash"] == {"EUR": -10000}
    assert result["equity_value"] == 18000
    assert result["total_value"] == 8000
    assert result["total_value"] == (result["equity_value"]
        + result["cash_assets_base"] - result["margin_debt_base"])


def test_margin_breakdown_does_not_guess_unconvertible_debt(db):
    db.add(CashBalance(currency="USD", balance=Decimal("-20000"), as_of=date(2026, 9, 20)))
    db.commit()
    result = RiskService().dashboard(db)
    assert result["cash_assets_base"] == result["margin_debt_base"] == 0
    assert result["status"] == "incomplete_fx"
    assert result["missing_fx"][0]["kind"] == "cash"


def test_dashboard_reports_fx_rate_and_date_used_per_scope(db):
    from app.models.entities import FXRate

    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    company = _company(db, "AAPL")
    db.add(
        Position(
            company_id=company.id, quantity=Decimal("5"), market_price=Decimal("200"),
            currency="USD", market_value=Decimal("1000"), market_value_native=Decimal("1000"),
            market_value_base=Decimal("888.7"), fx_rate=Decimal("0.8887"),
            as_of=date(2026, 10, 16),
        )
    )
    db.add(CashBalance(currency="USD", balance=Decimal("3200"), as_of=date(2026, 9, 25)))
    db.add(FXRate(base_currency="EUR", quote_currency="USD", rate=Decimal("0.8769"),
                  rate_date=date(2026, 9, 25), source="test"))
    db.commit()

    # El tipo del saldo sí está acreditado. El valor adjunto a la posición
    # no es una cotización verificable y la del saldo ya caducó para el 16/10.
    cash_fx = {"scope": "cash", "currency": "USD", "rate": 0.8769, "as_of": "2026-09-25", "source": "test"}
    partial = RiskService().dashboard(db)
    assert partial["fx_rates"] == [cash_fx]
    assert partial["status"] == "incomplete_fx"
    assert partial["provenance"]["coverage"] == "partial"
    assert partial["missing_fx"] == [{
        "kind": "position_fx_stale", "ticker": "AAPL", "quote_currency": "USD",
        "base_currency": "EUR", "as_of": "2026-10-16",
    }]

    # Una fuente verificable del día anterior debe conservar SU fecha, no
    # la del saldo ni la de la posición. La tasa futura no es elegible.
    db.add(FXRate(base_currency="EUR", quote_currency="USD", rate=Decimal("0.8887"),
                  rate_date=date(2026, 10, 15), source="fixture-position"))
    db.add(FXRate(base_currency="EUR", quote_currency="USD", rate=Decimal("0.95"),
                  rate_date=date(2026, 10, 17), source="future"))
    db.commit()
    result = RiskService().dashboard(db)
    assert result["status"] == "ok"
    assert result["missing_fx"] == []
    assert result["fx_rates"] == [
        cash_fx,
        {"scope": "positions", "currency": "USD", "rate": 0.8887, "as_of": "2026-10-15",
         "source": "fixture-position"},
    ]
    assert result["cash_as_of"] == "2026-09-25"
    assert result["data_as_of"] == "2026-10-16"
    assert result["valuation_dates_differ"] is True


def test_dashboard_stamps_the_valuation_instant(db):
    """computed_at viaja con las cifras: dos totales con el mismo sello son la
    misma valoracion y con distinto sello son dos valoraciones fechadas."""
    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    db.commit()

    # El sello se trunca a segundos (timespec="seconds").
    before = datetime.now(UTC).replace(microsecond=0)
    result = RiskService().dashboard(db)
    after = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=1)

    stamped = datetime.fromisoformat(result["computed_at"])
    assert stamped.tzinfo is not None
    assert before <= stamped.astimezone(UTC) <= after


def test_summary_totals_close_to_the_cent_they_display(db):
    """A11 (vivo 11-dic): 9.281,46 + 200,85 - 3.870,81 mostraba un neto de
    5.611,49. El neto publicado es la suma de los componentes publicados,
    cada uno redondeado a céntimos: la aritmética de la pantalla cierra."""
    from decimal import Decimal as D

    day = date(2026, 9, 20)
    company = _company(db, "CENT")
    db.add(Position(company_id=company.id, quantity=Decimal("1"),
                    market_value_base=Decimal("100.004"), currency="EUR", as_of=day))
    db.add(CashBalance(currency="EUR", balance=Decimal("0.004"), as_of=day))
    db.add(CashBalance(currency="EUR", balance=Decimal("-0.005"), as_of=day))
    db.commit()

    result = RiskService().dashboard(db)
    # Sin el redondeo el total sin redondear era 100,003 (se pintaba 100,00)
    # mientras los componentes pintaban 100,00 + 0,00 - 0,01 = 99,99.
    assert result["equity_value"] == pytest.approx(100.0)
    assert result["cash_assets_base"] == pytest.approx(0.0)
    assert result["margin_debt_base"] == pytest.approx(0.01)
    assert result["cash"] == {"EUR": pytest.approx(-0.01)}
    assert result["total_value"] == pytest.approx(99.99)
    # Invariante de pantalla: el neto es exactamente la suma de lo mostrado.
    assert D(str(result["total_value"])) == (
        D(str(result["equity_value"]))
        + D(str(result["cash_assets_base"]))
        - D(str(result["margin_debt_base"]))
    )

    assert result["debt_pct_net"] == pytest.approx(0.01 / 99.99)
    assert result["margin"]["debt"] == pytest.approx(0.01)
    assert result["gross_exposure_pct_net"] == pytest.approx(100 / 99.99)
    shock = result["scenarios"][0]
    assert shock["delta_value"] == pytest.approx(-20)
    assert shock["net_after"] == pytest.approx(79.99)
    assert shock["net_change_pct"] == pytest.approx(-20 / 99.99)
    assert shock["debt_pct_net_after"] == pytest.approx(0.01 / 79.99)
    assert result["wipeout_shock_pct"] == pytest.approx(-99.99 / 100)


def test_breakdown_components_rounded_like_total(db):
    # A21 (Inicio = Cartera): el update final pisaba cash_assets_base y
    # margin_debt_base redondeados con los floats crudos; posiciones +
    # caja − deuda del desglose no cuadraba con el total por céntimos.
    day = date(2026, 9, 20)
    db.add(CashBalance(currency="EUR", balance=Decimal("200.125"), as_of=day))
    db.add(CashBalance(currency="EUR", balance=Decimal("-100.125"), as_of=day))
    db.commit()
    result = RiskService().dashboard(db)
    # Componentes a céntimos exactos (antes 200.125/100.125 crudos).
    assert result["cash_assets_base"] == round(result["cash_assets_base"], 2) != 200.125
    assert result["margin_debt_base"] == round(result["margin_debt_base"], 2) != 100.125
    assert result["equity_value"] + result["cash_assets_base"] - result["margin_debt_base"] == pytest.approx(result["total_value"], abs=0.001)


def test_zero_native_value_is_real_not_resurrected_and_lowercase_base_counts(db):
    # Cero nativo = posicion sin valor hoy; con `or` resucitaba el
    # market_value viejo y el total Inicio/Cartera inventaba 999 EUR.
    # Y «eur» en minusculas es la divisa base, no una fila sin FX.
    company = _company(db, "ZERO")
    db.add(Position(
        company_id=company.id, quantity=Decimal("10"), market_price=Decimal("0"),
        currency="eur", market_value=Decimal("999"),
        market_value_native=Decimal("0"), market_value_base=None,
        as_of=date(2026, 9, 20),
    ))
    db.add(CashBalance(currency="EUR", balance=Decimal("500"), as_of=date(2026, 9, 21)))
    db.commit()

    result = RiskService().dashboard(db)
    assert result["status"] == "ok"
    assert result["missing_fx"] == []
    assert result["equity_value"] == pytest.approx(0.0)
    assert result["total_value"] == pytest.approx(500.0)


@pytest.mark.parametrize(
    "equity,cash,debt,expected_total,expected_after,expected_delta",
    [("0.101", "0.20", "0.30", 0.0, -0.02, -0.02),
     ("0.05", "0.07", "0.11", 0.01, 0.0, -0.01),
     ("0.04", "0.08", "0.11", 0.01, 0.0, -0.01)],
)
def test_no_risk_ratio_on_published_zero_net(
    db, equity, cash, debt, expected_total, expected_after, expected_delta,
):
    company = _company(db, "EXACT")
    day = date(2026, 9, 20)
    db.add(Position(company_id=company.id, quantity=Decimal("1"),
                    market_value_base=Decimal(equity), currency="EUR", as_of=day))
    db.add(CashBalance(currency="EUR", balance=Decimal(cash), as_of=day))
    db.add(CashBalance(currency="EUR", balance=-Decimal(debt), as_of=day))
    db.commit()

    result = RiskService().dashboard(db)
    assert result["total_value"] == expected_total
    if expected_total == 0:
        assert result["debt_pct_net"] is None
        assert result["margin"]["debt_pct_net"] is None
        assert result["gross_exposure_pct_net"] is None
        assert result["positions"][0]["weight_net"] is None
        assert result["wipeout_shock_pct"] is None
        assert result["scenarios"][0]["net_change_pct"] is None
    else:
        assert result["debt_pct_net"] == pytest.approx(11)
    downside = result["scenarios"][0]
    assert downside["net_after"] == expected_after
    assert downside["delta_value"] == expected_delta
    if expected_total > 0:
        assert downside["net_change_pct"] == pytest.approx(expected_delta / expected_total)
    assert downside["debt_pct_net_after"] is None
    assert downside["gross_exposure_pct_net_after"] is None
