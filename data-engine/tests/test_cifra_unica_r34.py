"""Cifra unica r34: what-if, tesis viva, recomendaciones y simulador fiscal.

Auditoria sobre produccion main-531f0847. Cuatro superficies seguian
leyendo el valor de posicion por su cuenta en vez de la regla canonica
(``position_base_value`` / ``normalize_currency``) que ya usan
Inicio/Cartera:

- What-if ``simulate``: el caso base sumaba ``market_value_base`` crudo
  (importes en otra divisa como si fueran la base, suspendidas a su
  ultimo valor, GBp sin ledger fuera), mientras el escenario del mismo
  servicio ya usaba la regla canonica: dos totales para la misma cartera.
- Tesis viva (``position_snapshot``): comparaba codigos tal cual; una
  posicion GBp con base GBP o ``eur`` con base EUR quedaba «sin valorar»
  aqui mientras Cartera la valoraba, y con una sola divisa nativa el
  importe se rotulaba en nativa, no en la base.
- Recomendaciones: leia ``get_positions_summary``, que no trae la lista
  de posiciones (held/peso nunca se poblaban), y el numerador era el
  valor nativo contra un total en divisa base.
- Simulador fiscal del Cerebro: ``upper()`` fundia GBp con GBP y el
  precio de venta en peniques se convertia al tipo de la libra (x100).

Investigacion, no asesoramiento.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Portfolio, Position
from app.services.portfolio_whatif_service import PortfolioWhatIfService, _cache
from app.services.thesis_watch import position_snapshot


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session
    _cache.clear()


def _company(db, ticker, currency="EUR"):
    company = Company(
        ticker=ticker, name=ticker, exchange="BME", currency=currency,
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", domicile_country="ES",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def test_tesis_viva_gbp_pence_y_eur_minuscula_valoran_como_cartera(db):
    london = _company(db, "TSCO.L", currency="GBp")
    euro = _company(db, "ACME", currency="eur")
    # 4.255 peniques con base GBP son 42,55 GBP aunque no haya valor del
    # ledger; antes quedaba «sin valorar» por comparar GBp != GBP.
    db.add(Position(
        company_id=london.id, quantity=Decimal("1"),
        market_value=Decimal("4255"), market_value_native=Decimal("4255"),
        currency="GBp", base_currency="GBP",
    ))
    db.add(Position(
        company_id=euro.id, quantity=Decimal("1"),
        market_value=Decimal("42.55"), currency="eur", base_currency="EUR",
    ))
    db.commit()
    snap = position_snapshot(db, london.id)
    assert snap["value"] == pytest.approx(42.55)
    assert snap["currency"] == "GBP"
    # Bases distintas (GBP y EUR): peso N/D, nunca suma de monedas.
    assert snap["weight"] is None
    snap_euro = position_snapshot(db, euro.id)
    assert snap_euro["value"] == pytest.approx(42.55)
    assert snap_euro["currency"] == "EUR"


def test_whatif_caso_base_canonico_como_el_escenario(db):
    portfolio = Portfolio(name="Main", base_currency="GBP", is_default=True)
    db.add(portfolio)
    db.commit()
    london = _company(db, "TSCO.L", currency="GBp")
    euro = _company(db, "ACME", currency="EUR")
    # GBp sin market_value_base: conversion exacta 4.255p = 42,55 GBP.
    db.add(Position(
        portfolio_id=portfolio.id, company_id=london.id, quantity=Decimal("1"),
        market_value=Decimal("4255"), market_value_native=Decimal("4255"),
        currency="GBp", base_currency="GBP",
    ))
    # Ledger en EUR: no se suma como si fueran libras.
    db.add(Position(
        portfolio_id=portfolio.id, company_id=euro.id, quantity=Decimal("1"),
        market_value=Decimal("1000"), market_value_base=Decimal("1000"),
        currency="EUR", base_currency="EUR",
    ))
    db.commit()
    out = PortfolioWhatIfService().simulate(db)
    current = out["current"]
    assert current["positions_value_base"] == pytest.approx(42.55)
    values = {p["ticker"]: p["value_base"] for p in current["positions"]}
    assert values["TSCO.L"] == pytest.approx(42.55)
    assert values["ACME"] is None


def test_recomendaciones_peso_en_divisa_base(db):
    from app.services.recommendation_engine import build_inputs

    company = _company(db, "TSCO.L", currency="GBp")
    shared = {
        "fair_values": {},
        "portfolio_summary": {
            # value es el nativo en peniques; value_base, las libras del
            # total. El peso es 42,55 / 85,10 = 50 %, no 4.255 / 85,10.
            "positions": [{"symbol": "TSCO.L", "value": 4255.0, "value_base": 42.55}],
            "total_value": 85.10,
        },
        "pending_actions": [],
        "dividend_records": {},
        "dca_levels": {},
        "insider_counts": {},
        "with_alerts": set(),
    }
    inp = build_inputs(db, company, shared=shared)
    assert inp.held is True
    assert inp.portfolio_weight_pct == pytest.approx(50.0)
