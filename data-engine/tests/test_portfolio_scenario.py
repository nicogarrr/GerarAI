"""Escenarios what-if (divisa/concentración/tipos): atribución que cuadra.

Contratos: las contribuciones suman el impacto total al céntimo, lo no
estimable es SIN_DATOS con motivo (nunca cero inventado), la cobertura se
declara sobre el valor conocido y el caso base no se toca.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Portfolio, Position, Transaction
from app.schemas.api import PortfolioWhatIfScenarioOut
from app.services.portfolio_scenario import ScenarioError, ScenarioPosition, build_scenario
from app.services.portfolio_whatif_service import PortfolioWhatIfService, WhatIfError

POSITIONS = [
    ScenarioPosition("USD1", "USD", Decimal("1000.005")),
    ScenarioPosition("USD2", "USD", Decimal("333.33")),
    ScenarioPosition("EUR1", "EUR", Decimal("2000")),
    ScenarioPosition("SINFX", "GBP", None),
]


def test_divisa_atribuye_solo_a_la_divisa_chocada_y_cuadra_al_centimo():
    out = build_scenario(
        POSITIONS, kind="currency", base_currency="EUR",
        currency="USD", shock_pct=Decimal("-10"),
    )
    by_ticker = {c["ticker"]: c for c in out["contributions"]}
    assert by_ticker["USD1"]["impact_base"] == pytest.approx(-100.00)
    assert by_ticker["USD2"]["impact_base"] == pytest.approx(-33.33)
    # Otra divisa: cero por supuesto declarado, estimable.
    assert by_ticker["EUR1"]["impact_base"] == 0.0
    assert by_ticker["EUR1"]["estimable"] is True
    # Sin valor en divisa base: SIN_DATOS, no cero.
    assert by_ticker["SINFX"]["impact_base"] is None
    assert by_ticker["SINFX"]["label"] == "SIN_DATOS"
    assert by_ticker["SINFX"]["reason"] == "sin_valor_en_divisa_base"
    # Con SINFX fuera no hay impacto TOTAL: sumarlo como cero en el titular
    # contradice «sin datos no cuentan como cero». El subtotal estimable
    # cuadra al céntimo en reconciliation; el total es None (SIN_DATOS).
    total = sum(c["impact_base"] for c in out["contributions"] if c["estimable"])
    assert out["total_impact_base"] is None
    assert out["total_impact_pct"] is None
    assert total == pytest.approx(out["reconciliation"]["sum_contributions_base"], abs=0.001)
    assert out["reconciliation"]["total_impact_base"] is None
    assert out["reconciliation"]["difference_base"] is None
    assert out["coverage"]["sin_datos"] == ["SINFX"]
    assert out["coverage"]["complete"] is False
    assert out["coverage"]["pct_of_known_value"] == pytest.approx(1.0)
    assert out["assumptions"] and "USD" in out["assumptions"][0]
    # Lo que más explica el impacto va primero; lo sin datos, al final.
    assert out["contributions"][0]["ticker"] == "USD1"
    assert out["contributions"][-1]["ticker"] == "SINFX"


def test_concentracion_solo_cae_la_mayor_posicion():
    out = build_scenario(
        POSITIONS, kind="concentration", base_currency="EUR", shock_pct=Decimal("-30"),
    )
    assert out["subject_ticker"] == "EUR1"
    by_ticker = {c["ticker"]: c for c in out["contributions"]}
    assert by_ticker["EUR1"]["impact_base"] == pytest.approx(-600.0)
    assert by_ticker["USD1"]["impact_base"] == 0.0
    # SINFX sin valorar podría ser la mayor: ni sujeto probado ni total.
    assert out["total_impact_base"] is None
    assert out["total_impact_pct"] is None
    assert out["reconciliation"]["sum_contributions_base"] == pytest.approx(-600.0)
    assert any("no está probado" in a for a in out["assumptions"])


def test_concentracion_mismo_ticker_dos_carteras_solo_cae_una_fila():
    positions = [
        ScenarioPosition("AAA", "USD", Decimal("3000")),
        ScenarioPosition("AAA", "USD", Decimal("1000")),
        ScenarioPosition("BBB", "EUR", Decimal("2000")),
    ]
    out = build_scenario(
        positions, kind="concentration", base_currency="EUR", shock_pct=Decimal("-30"),
    )
    impacts = sorted(c["impact_base"] for c in out["contributions"] if c["ticker"] == "AAA")
    assert impacts == [-900.0, 0.0]
    assert out["total_impact_base"] == pytest.approx(-900.0)


def test_concentracion_mayor_exposicion_corta_gana_si_cae_su_precio():
    positions = [
        ScenarioPosition("CORTO", "USD", Decimal("-5000")),
        ScenarioPosition("LARGO", "EUR", Decimal("3000")),
    ]
    out = build_scenario(
        positions, kind="concentration", base_currency="EUR", shock_pct=Decimal("-30"),
    )
    assert out["subject_ticker"] == "CORTO"
    assert out["total_impact_base"] == pytest.approx(1500.0)


def test_tipos_no_inventa_sensibilidad_todo_sin_datos():
    out = build_scenario(
        POSITIONS, kind="rates", base_currency="EUR", shock_pp=Decimal("1"),
    )
    assert out["total_impact_base"] is None
    assert out["scenario_total_estimable_base"] is None
    assert out["coverage"]["estimable_positions"] == 0
    assert out["coverage"]["pct_of_known_value"] == 0.0
    assert set(out["coverage"]["sin_datos"]) == {"USD1", "USD2", "EUR1", "SINFX"}
    reasons = {c["ticker"]: c["reason"] for c in out["contributions"]}
    assert reasons["USD1"] == "sin_sensibilidad_a_tipos_por_posicion"
    assert all(c["impact_base"] is None for c in out["contributions"])


def test_supuestos_invalidos_son_error_no_cifra():
    with pytest.raises(ScenarioError):
        build_scenario(POSITIONS, kind="currency", base_currency="EUR",
                       currency="EUR", shock_pct=Decimal("-10"))
    with pytest.raises(ScenarioError):
        build_scenario(POSITIONS, kind="concentration", base_currency="EUR",
                       shock_pct=Decimal("10"))
    with pytest.raises(ScenarioError):
        build_scenario(POSITIONS, kind="rates", base_currency="EUR", shock_pp=Decimal("0"))


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def test_servicio_no_persiste_y_valida_contra_schema(db):
    portfolio = Portfolio(name="Main", base_currency="EUR", is_default=True)
    db.add(portfolio)
    db.commit()
    for ticker, currency, value in (("AAA", "USD", "1000"), ("BBB", "EUR", "3000")):
        company = Company(
            ticker=ticker, name=ticker, exchange="NASDAQ", currency=currency,
            sector="Tech", industry="Tech", company_type="holding",
            valuation_model="unassigned", domicile_country="US",
            special_sources=[], special_risks=[], factor_tags=[],
        )
        db.add(company)
        db.commit()
        db.add(Position(
            portfolio_id=portfolio.id, company_id=company.id,
            quantity=Decimal("10"), average_cost=Decimal("90"),
            market_price=Decimal("100"), market_value=Decimal(value),
            market_value_base=Decimal(value), currency=currency, as_of=date.today(),
        ))
        db.commit()
    out = PortfolioWhatIfService().simulate_scenario(
        db, kind="currency", currency="USD", shock_pct=Decimal("-10"),
    )
    PortfolioWhatIfScenarioOut.model_validate(out)
    assert out["not_persisted"] is True
    assert out["total_impact_base"] == pytest.approx(-100.0)
    assert db.query(Transaction).count() == 0
    assert not db.new and not db.dirty
    with pytest.raises(WhatIfError):
        PortfolioWhatIfService().simulate_scenario(
            db, kind="currency", currency="EUR", shock_pct=Decimal("-10"),
        )


def test_efectivo_entra_en_divisa_y_total_pero_no_es_la_mayor_posicion():
    positions = [
        ScenarioPosition("AAA", "USD", Decimal("1000")),
        ScenarioPosition("Efectivo USD", "USD", Decimal("9000"), is_cash=True),
        ScenarioPosition("Efectivo EUR", "EUR", Decimal("500"), is_cash=True),
    ]
    out = build_scenario(
        positions, kind="currency", base_currency="EUR",
        currency="USD", shock_pct=Decimal("-10"),
    )
    by_ticker = {c["ticker"]: c for c in out["contributions"]}
    # La caja USD se deprecia igual que la posicion USD; el cuadre suma.
    assert by_ticker["Efectivo USD"]["impact_base"] == pytest.approx(-900.0)
    assert by_ticker["Efectivo USD"]["is_cash"] is True
    assert out["total_impact_base"] == pytest.approx(-1000.0)
    assert out["base_total_known_base"] == pytest.approx(10500.0)
    assert out["coverage"]["complete"] is True
    # Concentracion: cae la mayor POSICION, no la caja aunque pese mas.
    out = build_scenario(
        positions, kind="concentration", base_currency="EUR", shock_pct=Decimal("-30"),
    )
    assert out["subject_ticker"] == "AAA"
    assert out["total_impact_base"] == pytest.approx(-300.0)
    # Tipos: el nominal de la caja no se revaloriza (cero estimable); la
    # posicion sigue SIN_DATOS, no se inventa duracion. El titular NO es
    # 0,00: eso diria «sin impacto» de una cartera no estimable.
    out = build_scenario(
        positions, kind="rates", base_currency="EUR", shock_pp=Decimal("1"),
    )
    by_ticker = {c["ticker"]: c for c in out["contributions"]}
    assert by_ticker["Efectivo USD"]["impact_base"] == 0.0
    assert by_ticker["AAA"]["impact_base"] is None
    assert out["total_impact_base"] is None
    assert out["reconciliation"]["sum_contributions_base"] == pytest.approx(0.0)


def test_servicio_incluye_caja_convertida_y_sin_fx_es_sin_datos(db):
    from app.models.entities import CashBalance, FXRate

    portfolio = Portfolio(name="Main", base_currency="EUR", is_default=True)
    db.add(portfolio)
    db.add_all([
        CashBalance(currency="USD", balance=Decimal("1000"), as_of=date.today()),
        CashBalance(currency="CHF", balance=Decimal("500"), as_of=date.today()),
        FXRate(base_currency="EUR", quote_currency="USD",
               rate=Decimal("0.9"), rate_date=date.today(), source="test"),
    ])
    db.commit()
    out = PortfolioWhatIfService().simulate_scenario(
        db, kind="currency", currency="USD", shock_pct=Decimal("-10"),
    )
    PortfolioWhatIfScenarioOut.model_validate(out)
    by_ticker = {c["ticker"]: c for c in out["contributions"]}
    assert by_ticker["Efectivo USD"]["value_base"] == pytest.approx(900.0)
    assert by_ticker["Efectivo USD"]["impact_base"] == pytest.approx(-90.0)
    # Sin FX guardado para CHF: SIN_DATOS, cobertura no completa.
    assert by_ticker["Efectivo CHF"]["impact_base"] is None
    assert by_ticker["Efectivo CHF"]["label"] == "SIN_DATOS"
    assert out["coverage"]["complete"] is False
