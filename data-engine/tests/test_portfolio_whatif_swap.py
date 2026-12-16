"""Tests para rotaciones multi-tramo (2-leg swap) en PortfolioWhatIfService."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Portfolio, Position
from app.schemas.api import PortfolioWhatIfOut
from app.services.portfolio_whatif_service import (
    MAX_MODIFICATIONS_PER_SIMULATION,
    PortfolioWhatIfService,
    WhatIfError,
    WhatIfModification,
    _cache,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-swap"
        yield session
    _cache.clear()


def _company(db, ticker, sector="Tech", country="US"):
    company = Company(
        ticker=ticker,
        name=ticker,
        exchange="NASDAQ",
        currency="EUR",
        sector=sector,
        industry=sector,
        company_type="operating",
        valuation_model="unassigned",
        domicile_country=country,
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _position(db, company, quantity, value_base):
    portfolio = db.query(Portfolio).first() or Portfolio(
        name="Main", base_currency="EUR", is_default=True
    )
    if portfolio.id is None:
        db.add(portfolio)
        db.commit()
    pos = Position(
        portfolio_id=portfolio.id,
        company_id=company.id,
        quantity=Decimal(str(quantity)),
        average_cost=Decimal("100"),
        market_price=Decimal("100"),
        market_value=Decimal(str(value_base)),
        market_value_base=Decimal(str(value_base)),
        currency="EUR",
        as_of=date.today(),
    )
    db.add(pos)
    db.commit()
    return pos


def test_max_modifications_is_two():
    assert MAX_MODIFICATIONS_PER_SIMULATION == 2


def test_two_leg_swap_between_existing_positions(db):
    aapl = _company(db, "AAPL", sector="Tech", country="US")
    msft = _company(db, "MSFT", sector="Software", country="US")
    _position(db, aapl, 10, 1000)
    _position(db, msft, 10, 1000)

    out = PortfolioWhatIfService().simulate(
        db,
        modifications=[
            WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("5"), price=Decimal("100")),
            WhatIfModification(ticker="MSFT", action="buy", quantity=Decimal("5"), price=Decimal("100")),
        ],
    )
    assert out["max_modifications"] == 2
    assert out["modification"] is None
    assert len(out["modifications"]) == 2
    assert out["not_persisted"] is True
    hypo = out["hypothetical"]
    assert hypo["total_value_base"] == pytest.approx(2000.0)
    assert hypo["concentration"]["weights"]["AAPL"] == pytest.approx(0.25)
    assert hypo["concentration"]["weights"]["MSFT"] == pytest.approx(0.75)
    assert hypo["concentration"]["herfindahl"] == pytest.approx(0.25**2 + 0.75**2)
    assert hypo["exposures"]["sectors"]["Software"] == pytest.approx(0.75)


def test_two_leg_swap_into_catalog_company_not_yet_held(db):
    aapl = _company(db, "AAPL", sector="Tech", country="US")
    ibe = _company(db, "IBE", sector="Utilities", country="ES")
    _position(db, aapl, 10, 1000)

    # Con precio explícito valora la nueva posición
    out = PortfolioWhatIfService().simulate(
        db,
        modifications=[
            WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("10")),
            WhatIfModification(ticker="IBE", action="buy", quantity=Decimal("20"), price=Decimal("50")),
        ],
    )
    hypo = out["hypothetical"]
    assert [p["ticker"] for p in hypo["positions"]] == ["IBE"]
    assert hypo["total_value_base"] == pytest.approx(1000.0)
    assert hypo["exposures"]["sectors"] == {"Utilities": pytest.approx(1.0)}

    # Sin precio en la compra, declara SIN_DATOS (nunca usa último cierre)
    out_sin_precio = PortfolioWhatIfService().simulate(
        db,
        modifications=[
            WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("4")),
            WhatIfModification(ticker=ibe.ticker, action="buy", quantity=Decimal("5")),
        ],
    )
    assert "IBE" in out_sin_precio["hypothetical"]["valuation_sin_datos"]
    assert out_sin_precio["hypothetical"]["positions_value_base"] == pytest.approx(600.0)
    assert out_sin_precio["hypothetical"]["total_value_base"] is None
    assert out_sin_precio["hypothetical"]["cash_value_base"] is None


def test_rejects_more_than_two_modifications_and_single_leg_schema_compatible(db):
    aapl = _company(db, "AAPL")
    _position(db, aapl, 10, 1000)

    with pytest.raises(WhatIfError, match="Máximo 2"):
        PortfolioWhatIfService().simulate(
            db,
            modifications=[
                WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("1")),
                WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("1")),
                WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("1")),
            ],
        )

    single = PortfolioWhatIfService().simulate(
        db, WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("2"))
    )
    PortfolioWhatIfOut.model_validate(single)


def test_catalog_rotation_and_cash_keep_pence_separate_from_pounds(db):
    from app.models import CashBalance
    from app.services.portfolio_fx_service import PortfolioFXService

    _position(db, _company(db, "AAA"), 2, 200)
    london = _company(db, "BBB.L")
    london.currency = "GBp"
    db.add_all([CashBalance(currency=code, balance=100, as_of=date.today()) for code in ("GBP", "GBp")])
    fx = PortfolioFXService()
    for rate, expected in (("1.17", 118.17), ("1.20", 121.2)):
        fx.upsert_rate(db, base_currency="EUR", quote_currency="GBP", rate=Decimal(rate),
                       rate_date=date.today(), source="manual")
        db.commit()
        out = PortfolioWhatIfService().simulate(db, modifications=[
            WhatIfModification(ticker="AAA", action="sell", quantity=Decimal("1")),
            WhatIfModification(ticker="BBB.L", action="buy", quantity=Decimal("1"), price=Decimal("100")),
        ])
        assert out["current"]["cash_value_base"] == pytest.approx(expected)
        assert out["hypothetical"]["cash_value_base"] == pytest.approx(expected + 100 - float(rate))
        assert out["hypothetical"]["positions_value_base"] == pytest.approx(100 + float(rate))


def test_fx_service_rejects_subunits_before_uppercase(db):
    from app.services.portfolio_fx_service import PortfolioFXService

    for base, quote in (("EUR", "GBp"), ("GBp", "EUR")):
        with pytest.raises(ValueError, match="three-letter ISO"):
            PortfolioFXService().upsert_rate(
                db, base_currency=base, quote_currency=quote,
                rate=Decimal("0.0117"), rate_date=date.today(), source="manual",
            )


def test_currency_shock_on_pence_skips_non_comparable_positions(db):
    for ticker, unit, base, hold in (
        ("PENCE", "GBX", "EUR", None), ("HELD", "GBp", "EUR", "split"), ("OTHER", "GBP", "USD", None),
    ):
        pos = _position(db, _company(db, ticker), 1, 1170)
        pos.currency, pos.base_currency, pos.valuation_hold_reason = unit, base, hold
        db.commit()
    out = PortfolioWhatIfService().simulate_scenario(
        db, kind="currency", currency="GBP", shock_pct=Decimal("-10"),
    )
    impact = {row["ticker"]: row["impact_base"] for row in out["contributions"]}
    assert impact == {"PENCE": -117.0, "HELD": None, "OTHER": None}
    assert out["base_total_known_base"] == 1170
    assert out["total_impact_base"] is None
