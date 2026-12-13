"""Cifra unica r20: las superficies que r19 no barrio.

r17/r19 unificaron Inicio/Cartera, Inteligencia, Matriz y el analisis del
Cerebro, pero quedaban cuatro lecturas con la cifra distinta:

* Inicio/Cartera (``RiskService.dashboard``): GBp con base GBP pasaba el
  ``upper()`` como si fuera la misma divisa y el nativo en peniques entraba
  como libras (x100), mientras Inteligencia/Matriz/Cerebro dividian /100.
* Contexto del Cerebro (``user_context._portfolio_block``): sin valor en
  base sumaba el nativo en otra divisa rotulado en base (USD como EUR).
* Peso en cartera de materialidad (motor de revision de tesis): igualdad
  estricta de divisa (GBp/«eur» fuera) y cero nativo resucitado por un
  ``market_value`` viejo en cartera de una sola divisa.
* Venta total fiscal del Cerebro: base «eur» quedaba fuera y una posicion
  en EUR con base USD no valia su nativo en euros.

La regla vive en ``position_base_value`` (ahora con base pedida); estos
tests la fijan y comprueban dos superficies de punta a punta.
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Portfolio, Position
from app.services.materiality_service import POSITIONS_SNAPSHOT_KEY, MaterialityService
from app.services.position_value import position_base_value
from app.services.risk_service import RiskService


def _pos(**kw):
    base = dict(
        currency="EUR", base_currency="EUR", market_value=Decimal("999"),
        market_value_native=None, market_value_base=None,
        valuation_hold_reason=None, company_id=1,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_base_pedida_no_rotula_otra_divisa_como_euros():
    # market_value_base esta en USD: no son euros. La posicion cotiza en
    # EUR, asi que vale su nativo en euros.
    pos = _pos(currency="EUR", base_currency="USD",
               market_value_native=Decimal("50"), market_value_base=Decimal("55"))
    assert position_base_value(pos, base_currency="EUR") == Decimal("50")
    # Cotiza en USD y su base es USD: en euros es desconocido, no 55.
    pos_usd = _pos(currency="USD", base_currency="USD",
                   market_value_native=Decimal("50"), market_value_base=Decimal("55"))
    assert position_base_value(pos_usd, base_currency="EUR") is None


def test_base_pedida_respeta_caso_y_subunidad():
    pos = _pos(currency="USD", base_currency="eur", market_value_base=Decimal("46"))
    assert position_base_value(pos, base_currency="EUR") == Decimal("46")
    gbp = _pos(currency="GBp", base_currency="GBP",
               market_value_native=Decimal("1000"))
    assert position_base_value(gbp, base_currency="GBP") == Decimal("10")
    assert position_base_value(gbp) == Decimal("10")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def test_inicio_gbp_no_entra_como_libras_x100(db):
    db.add(Portfolio(name="Main", base_currency="GBP", is_default=True))
    company = Company(
        ticker="CGEO.L", name="CGEO", exchange="LSE", currency="GBp",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    db.add(Position(
        company_id=company.id, quantity=Decimal("10"),
        market_price=Decimal("425.5"), currency="GBp", base_currency="GBP",
        market_value=Decimal("4255"), market_value_native=Decimal("4255"),
        market_value_base=None, as_of=date(2026, 9, 20),
    ))
    db.commit()

    result = RiskService().dashboard(db)
    assert result["missing_fx"] == []
    assert result["equity_value"] == pytest.approx(42.55)
    assert result["total_value"] == pytest.approx(42.55)


def _weight(positions, company_id=1):
    fake_db = SimpleNamespace(info={POSITIONS_SNAPSHOT_KEY: positions})
    return MaterialityService().portfolio_weight(
        fake_db, SimpleNamespace(id=company_id)
    )


def test_peso_materialidad_gbp_y_eur_cuentan():
    gbp = _pos(currency="GBp", base_currency="GBP",
               market_value_native=Decimal("10000"), company_id=1)
    eur = _pos(currency="eur", base_currency="EUR",
               market_value_native=Decimal("100"), company_id=2)
    # 100 GBP frente a 100 EUR en base: mitad y mitad. Antes la igualdad
    # estricta dejaba ambas fuera y el peso era 0.
    assert _weight([gbp, eur]) == pytest.approx(0.5)


def test_peso_materialidad_cero_nativo_no_resucita():
    zero = _pos(currency="EUR", market_value=Decimal("999"),
                market_value_native=Decimal("0"), company_id=1)
    other = _pos(currency="EUR", market_value=Decimal("100"),
                 market_value_native=Decimal("100"), company_id=2)
    assert _weight([zero, other]) == pytest.approx(0.0)


def test_peso_materialidad_suspendida_fuera():
    held = _pos(currency="EUR", market_value_native=Decimal("100"),
                valuation_hold_reason="suspendida", company_id=1)
    other = _pos(currency="EUR", market_value_native=Decimal("100"),
                 company_id=2)
    assert _weight([held, other]) == pytest.approx(0.0)
