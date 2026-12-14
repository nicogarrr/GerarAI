"""Fuente unica P0: la misma posicion, la misma cifra en cada superficie.

La regla canonica (``position_base_value``) ya alimentaba Inicio/Cartera,
pero Cartera (filas y prevision), Riesgo (matriz y estres), Investigacion
(memo de tesis, recomendaciones), Fiscalidad (posiciones y Modelo 720),
export, dividendos, expertos y la lectura de asistenta leian
``market_value_base`` crudo por su cuenta. Divergencias reales:

- derivable GBp/GBP o eur/EUR sin valor del ledger: dentro del total de
  Inicio, fuera (0/N/D) en tabla, prevision, fiscalidad y memo;
- valoracion suspendida: fuera del total, pero con su ultimo valor en
  fila, fiscalidad, matriz, estres y memo;
- ledger en otra divisa sumado/rotulado como si fuera la base;
- eur+EUR declarado «monedas mezcladas» por comparar el texto tal cual;
- cero nativo y corto derivables fuera de pesos por exigir ``> 0``;
- peso de recomendaciones sin declarar denominador (RV sin caja).

Investigacion, no asesoramiento.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.portfolio import portfolio_forecast, positions
from app.models.entities import Base, Company, Portfolio, Position
from app.services.portfolio_risk_matrix_service import PortfolioRiskMatrixService
from app.services.position_value import position_base_value
from app.services.tax_report_service import build_tax_summary_rows


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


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


def _seed_mixed(db):
    """Cartera EUR: derivable eur, suspendida, cero nativo y corto."""
    portfolio = Portfolio(name="Main", base_currency="EUR", is_default=True)
    db.add(portfolio)
    db.commit()
    eur = _company(db, "EURCO", currency="eur")
    held = _company(db, "HELD")
    zero = _company(db, "ZERO")
    short = _company(db, "SHORT")
    db.add_all([
        # eur/EUR sin ledger: vale 1.000 en Inicio; la plusvalia guardada
        # (999) no cuadra con valor - coste (1.000 - 800 = 200).
        Position(
            portfolio_id=portfolio.id, company_id=eur.id, quantity=Decimal("10"),
            average_cost=Decimal("80"), market_price=Decimal("100"),
            market_value=Decimal("1000"), market_value_native=Decimal("1000"),
            currency="eur", base_currency="EUR",
            cost_basis_base=Decimal("800"), unrealized_pnl_base=Decimal("999"),
        ),
        # Suspendida con ledger: desconocida en todas, nunca 600.
        Position(
            portfolio_id=portfolio.id, company_id=held.id, quantity=Decimal("10"),
            average_cost=Decimal("50"), market_price=Decimal("60"),
            market_value=Decimal("600"), market_value_native=Decimal("600"),
            market_value_base=Decimal("600"), currency="EUR", base_currency="EUR",
            cost_basis_base=Decimal("500"), unrealized_pnl_base=Decimal("100"),
            valuation_hold_reason="split_pending",
        ),
        # Cero nativo autoritativo sobre un market_value viejo.
        Position(
            portfolio_id=portfolio.id, company_id=zero.id, quantity=Decimal("10"),
            market_value=Decimal("500"), market_value_native=Decimal("0"),
            currency="EUR", base_currency="EUR",
        ),
        # Corto derivable: -1.000, no desaparece.
        Position(
            portfolio_id=portfolio.id, company_id=short.id, quantity=Decimal("-10"),
            market_value=Decimal("-1000"), market_value_native=Decimal("-1000"),
            currency="EUR", base_currency="EUR",
        ),
    ])
    db.commit()
    return portfolio


def test_filas_cartera_y_fiscalidad_misma_cifra_canonica(db):
    _seed_mixed(db)
    rows = {item["ticker"]: item for item in positions(db=db)["items"]}
    assert rows["EURCO"]["market_value_base"] == pytest.approx(1000.0)
    assert rows["HELD"]["market_value_base"] is None
    assert rows["ZERO"]["market_value_base"] == pytest.approx(0.0)
    assert rows["SHORT"]["market_value_base"] == pytest.approx(-1000.0)

    tax = {row["ticker"]: row for row in build_tax_summary_rows(db)}
    for ticker in rows:
        assert tax[ticker]["market_value"] == rows[ticker]["market_value_base"]
    # Plusvalia que cuadra con valor - coste mostrados; suspendida N/D.
    assert tax["EURCO"]["unrealized_pnl"] == pytest.approx(200.0)
    assert tax["HELD"]["unrealized_pnl"] is None


def test_prevision_eur_minuscula_no_es_moneda_mezclada(db):
    portfolio = Portfolio(name="Main", base_currency="EUR", is_default=True)
    db.add(portfolio)
    db.commit()
    for ticker, currency in (("AAA", "eur"), ("BBB", "EUR")):
        company = _company(db, ticker, currency=currency)
        db.add(Position(
            portfolio_id=portfolio.id, company_id=company.id,
            quantity=Decimal("10"), market_value=Decimal("1000"),
            market_value_native=Decimal("1000"),
            currency=currency, base_currency="EUR",
        ))
    db.commit()
    out = portfolio_forecast(db)
    # Sin tesis publicada quedan excluidas, pero con peso canonico 50/50:
    # antes eur+EUR anulaba los agregados como «monedas mezcladas» y la
    # derivable sin ledger salia como no_base_value.
    weights = {row["ticker"]: row["weight"] for row in out["excluded"]}
    assert weights == {"AAA": pytest.approx(0.5), "BBB": pytest.approx(0.5)}
    assert out["base_currency"] == "EUR"


def test_gbp_peniques_vale_en_libras_en_todas(db):
    portfolio = Portfolio(name="Main", base_currency="GBP", is_default=True)
    db.add(portfolio)
    db.commit()
    london = _company(db, "TSCO.L", currency="GBp")
    db.add(Position(
        portfolio_id=portfolio.id, company_id=london.id, quantity=Decimal("100"),
        market_price=Decimal("4255"), market_value=Decimal("425500"),
        market_value_native=Decimal("425500"),
        currency="GBp", base_currency="GBP",
    ))
    db.commit()
    rows = {item["ticker"]: item for item in positions(db=db)["items"]}
    assert rows["TSCO.L"]["market_value_base"] == pytest.approx(4255.0)
    tax = {row["ticker"]: row for row in build_tax_summary_rows(db)}
    assert tax["TSCO.L"]["market_value"] == pytest.approx(4255.0)
    assert tax["TSCO.L"]["currency"] == "GBP"


def test_matriz_riesgo_excluye_con_causa_real(db):
    _seed_mixed(db)
    out = PortfolioRiskMatrixService().build(db)
    reasons = {row["ticker"]: row["reason"] for row in out["excluded"]}
    assert reasons["HELD"] == "valuation_hold"
    assert reasons["SHORT"] == "short_position"
    assert reasons["ZERO"] == "zero_value"
    # La derivable eur/EUR si pesa (antes no_valuation sin ledger y luego
    # fx_history_insufficient por comparar eur != EUR como texto): solo le
    # falta historico de precios en esta siembra.
    assert reasons["EURCO"] == "insufficient_history"


def test_snapshot_sin_base_en_fila_usa_la_del_padre():
    from types import SimpleNamespace

    row = SimpleNamespace(
        currency="GBp", market_value_native=Decimal("425500"),
        market_value_base=None, valuation_hold_reason=None,
    )
    # Snapshot con base GBP: derivable exacto aunque la fila no lleve base.
    assert position_base_value(
        row, "GBP", stored_base_currency="GBP"
    ) == Decimal("4255")
    # Ledger guardado en USD no se rotula EUR.
    row_usd = SimpleNamespace(
        currency="USD", market_value_native=Decimal("1000"),
        market_value_base=Decimal("900"), valuation_hold_reason=None,
    )
    assert position_base_value(
        row_usd, "EUR", stored_base_currency="USD"
    ) is None
    assert position_base_value(
        row_usd, "USD", stored_base_currency="USD"
    ) == Decimal("900")


def test_recomendacion_declara_denominador_del_peso():
    from app.services.recommendation_engine import (
        RecommendationInputs,
        build_recommendation,
    )

    result = build_recommendation(
        RecommendationInputs(ticker="EURCO", held=True, portfolio_weight_pct=12.5)
    )
    assert any(
        "peso del 12.5% sobre la renta variable, sin caja" in line
        for line in result.why
    )
