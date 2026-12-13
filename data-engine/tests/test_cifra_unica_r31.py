"""Cifra unica r31: las superficies del plan y la valoracion cacheada.

r19/r20 barrieron Inicio/Cartera/Inteligencia/Matriz/Cerebro. Quedaban tres
superficies del motor que leian el valor de posicion por su cuenta:

- ``cached_portfolio_valuation``: ``upper()`` leia GBp como GBP (peniques
  como libras, x100 con base GBP), rotulaba un ``market_value_base`` en
  otra divisa como la base pedida y valoraba una posicion suspendida a su
  ultimo precio.
- ``drift_analysis`` (pesos y sugerencias de rebalanceo): solo valia
  ``market_value_base`` tal cual; una posicion GBp con base GBP (conversion
  exacta /100) quedaba «sin FX» bloqueando sugerencias, un valor del
  ledger en otra divisa se sumaba como base y un corto se saltaba en
  silencio inflando total y pesos frente a Inicio.
- Tope de concentracion del reparto mensual: ``upper()`` fundia una base
  en peniques con una en libras (peso x100) y una posicion GBp sin valor
  del ledger dejaba el tope sin aplicar.

Todas pasan ahora por la misma regla canonica (``position_base_value`` /
``normalize_currency``). Investigacion, no asesoramiento.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, Portfolio, Position
from app.models.entities import Base, CashBalance
from app.services.cached_portfolio_valuation import _position_value_base
from app.services.investment_plan_service import InvestmentPlanService
from app.services.plan_contribution_split import build_contribution_split


def _pos(**overrides):
    fields = {
        "currency": "EUR",
        "base_currency": "EUR",
        "market_value_base": None,
        "valuation_hold_reason": None,
    }
    fields.update(overrides)
    return SimpleNamespace(**fields)


def test_cached_gbp_pence_are_not_pounds():
    # 4.255 peniques con base GBP son 42,55 GBP, no 4.255 GBP (x100).
    pos = _pos(currency="GBp", base_currency="GBP")
    assert _position_value_base(pos, Decimal("4255"), "GBP") == Decimal("42.55")
    # Y al reves: base en peniques, nativo en libras.
    pos = _pos(currency="GBP", base_currency="GBp")
    assert _position_value_base(pos, Decimal("42.55"), "GBp") == Decimal("4255.00")


def test_cached_lowercase_base_and_foreign_ledger_value():
    assert _position_value_base(_pos(currency="eur"), Decimal("30"), "EUR") == Decimal("30")
    # market_value_base en USD no se rotula como EUR.
    pos = _pos(currency="USD", base_currency="USD", market_value_base=Decimal("9.25"))
    assert _position_value_base(pos, Decimal("10"), "EUR") is None
    # El mismo importe guardado en EUR si vale para base EUR.
    pos = _pos(currency="USD", base_currency="EUR", market_value_base=Decimal("9.25"))
    assert _position_value_base(pos, Decimal("10"), "EUR") == Decimal("9.25")


def test_cached_suspended_position_is_unknown_not_last_price():
    pos = _pos(valuation_hold_reason="split_sin_precio")
    assert _position_value_base(pos, Decimal("30"), "EUR") is None


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(ticker, sector="Tech"):
    return Company(
        ticker=ticker, name=ticker, exchange="LSE", currency="GBp",
        sector=sector, industry=sector, company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )


def _plan(db, currency="EUR"):
    InvestmentPlanService().upsert_plan(
        db,
        monthly_contribution=Decimal("300"),
        monthly_contribution_currency=currency,
        start_date=date(2026, 1, 1),
        horizon_years=30,
        target_allocations=[
            {"kind": "sector", "label": "Tech", "target_pct": 50, "band_pct": 5},
            {"kind": "asset_class", "label": "Cash", "target_pct": 50, "band_pct": 5},
        ],
    )


def test_drift_gbp_position_with_gbp_base_is_not_missing_fx(db):
    db.add(Portfolio(name="Main", base_currency="GBP", is_default=True))
    _plan(db, currency="GBP")
    company = _company("CGEO.L")
    db.add(company)
    db.flush()
    # 100 acciones a 4.255 peniques = 425.500 peniques = 4.255 GBP exactos,
    # sin valor del ledger: no falta ningun tipo de cambio.
    db.add(Position(
        company_id=company.id, quantity=Decimal("100"),
        market_price=Decimal("4255"), currency="GBp", base_currency="GBP",
        market_value_native=Decimal("425500"), market_value_base=None,
        as_of=date(2026, 9, 20),
    ))
    db.add(CashBalance(currency="GBP", balance=Decimal("4255"), as_of=date(2026, 9, 20)))
    db.commit()

    drift = InvestmentPlanService().drift_analysis(db)
    assert drift["missing_fx"] == []
    assert drift["status"] == "ok"
    assert drift["portfolio_value_base"] == 8510.0
    assert drift["current_weights"]["Tech"] == 50.0


def test_drift_short_position_counts_in_total_and_weights(db):
    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    _plan(db)
    long_co, short_co = _company("LONG"), _company("SHORT")
    db.add_all([long_co, short_co])
    db.flush()
    db.add(Position(
        company_id=long_co.id, quantity=Decimal("10"), market_price=Decimal("100"),
        currency="EUR", base_currency="EUR", market_value_base=Decimal("1000"),
        as_of=date(2026, 9, 20),
    ))
    db.add(Position(
        company_id=short_co.id, quantity=Decimal("-2"), market_price=Decimal("100"),
        currency="EUR", base_currency="EUR", market_value_base=Decimal("-200"),
        as_of=date(2026, 9, 20),
    ))
    db.add(CashBalance(currency="EUR", balance=Decimal("200"), as_of=date(2026, 9, 20)))
    db.commit()

    drift = InvestmentPlanService().drift_analysis(db)
    # 1.000 - 200 + 200 de caja = 1.000, como Inicio; antes el corto se
    # saltaba y el total salia 1.200 con todos los pesos inflados.
    assert drift["portfolio_value_base"] == 1000.0
    assert drift["current_weights"]["Tech"] == 80.0


def test_drift_ledger_value_in_other_currency_is_not_base(db):
    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    _plan(db)
    company = _company("USCO")
    db.add(company)
    db.flush()
    # market_value_base guardado en USD: sumarlo como EUR inventaba euros.
    db.add(Position(
        company_id=company.id, quantity=Decimal("10"), market_price=Decimal("100"),
        currency="USD", base_currency="USD", market_value_base=Decimal("900"),
        as_of=date(2026, 9, 20),
    ))
    db.add(CashBalance(currency="EUR", balance=Decimal("100"), as_of=date(2026, 9, 20)))
    db.commit()

    drift = InvestmentPlanService().drift_analysis(db)
    assert drift["status"] == "incomplete_fx"
    assert [m["ticker"] for m in drift["missing_fx"] if m["kind"] == "position"] == ["USCO"]
    assert drift["portfolio_value_base"] == 100.0


def _split_companies(db):
    companies = [_company(t) for t in ("POOL", "UBER", "MSFT")]
    db.add_all(companies)
    db.flush()
    _plan(db)
    return companies


def test_split_cap_applies_to_gbp_position_without_ledger_value(db):
    pool, uber, msft = _split_companies(db)
    # POOL: 80.000 peniques = 800 GBP (80 % de 1.000) sin valor del ledger.
    db.add(Position(
        company_id=pool.id, quantity=Decimal("1"), currency="GBp",
        base_currency="GBP", market_value_native=Decimal("80000"),
        market_value_base=None,
    ))
    for company in (uber, msft):
        db.add(Position(
            company_id=company.id, quantity=Decimal("1"), currency="GBP",
            base_currency="GBP", market_value_base=Decimal("100"),
        ))
    db.commit()

    rows = {row["ticker"]: row for row in build_contribution_split(db)["allocations"]}
    assert rows["POOL"]["market_share_pct"] == 80.0
    assert rows["POOL"]["concentration_capped"] is True
    assert rows["POOL"]["amount"] == 0.0


def test_split_cap_pence_base_is_not_pounds(db):
    pool, uber, msft = _split_companies(db)
    # Base guardada en peniques: 80.000 peniques son 800 GBP, no 80.000 GBP
    # (el peso salia 99,8 % en vez de 80 % al fundir GBp con GBP).
    db.add(Position(
        company_id=pool.id, quantity=Decimal("1"), currency="GBp",
        base_currency="GBp", market_value_native=Decimal("80000"),
        market_value_base=Decimal("80000"),
    ))
    for company in (uber, msft):
        db.add(Position(
            company_id=company.id, quantity=Decimal("1"), currency="GBP",
            base_currency="GBP", market_value_base=Decimal("100"),
        ))
    db.commit()

    rows = {row["ticker"]: row for row in build_contribution_split(db)["allocations"]}
    assert rows["POOL"]["market_share_pct"] == 80.0
    assert rows["POOL"]["concentration_capped"] is True
