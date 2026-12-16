"""Simulador «¿qué pasaría si…?» (fase 1): una modificación, en memoria.

Contratos: no persiste nada, vender toda una posición la elimina del
cálculo, una aportación sin precio es SIN_DATOS (nunca usa el último cierre
como precio de compra) y un what-if sin cambios es la inteligencia actual.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Company,
    DividendRecord,
    Portfolio,
    Position,
    Transaction,
)
from app.schemas.api import PortfolioWhatIfOut
from app.services.portfolio_whatif_service import (
    PortfolioWhatIfService,
    WhatIfError,
    WhatIfModification,
    _cache,
    _fingerprint,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session
    _cache.clear()


def _company(db, ticker, country="ES"):
    company = Company(
        ticker=ticker, name=ticker, exchange="BME", currency="EUR",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", domicile_country=country,
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _position(db, company, quantity, value_base):
    portfolio = db.query(Portfolio).first() or Portfolio(name="Main", base_currency="EUR", is_default=True)
    if portfolio.id is None:
        db.add(portfolio)
        db.commit()
    position = Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal(str(quantity)), average_cost=Decimal("90"),
        market_price=Decimal("100"), market_value=Decimal(str(value_base)),
        market_value_base=Decimal(str(value_base)), currency="EUR", as_of=date.today(),
    )
    db.add(position)
    db.commit()
    return position


def _dividend(db, company, days_ago, amount):
    db.add(DividendRecord(
        company_id=company.id, ex_date=date.today() - timedelta(days=days_ago),
        pay_date=date.today() - timedelta(days=days_ago - 1),
        amount=Decimal(str(amount)), currency="EUR", source="yahoo",
    ))
    db.commit()


def _seed(db):
    aapl = _company(db, "AAPL")
    msft = _company(db, "MSFT")
    _position(db, aapl, 10, 1000)
    _position(db, msft, 10, 1000)
    for days_ago in (15, 105, 195, 285):
        _dividend(db, aapl, days_ago, "0.25")
    return aapl, msft


def _state(db):
    return [
        (p.company_id, str(p.quantity), str(p.market_value_base))
        for p in db.query(Position).order_by(Position.id).all()
    ], db.query(Transaction).count(), db.query(Position).count()


def test_no_persiste_nada(db):
    _seed(db)
    before = _state(db)
    out = PortfolioWhatIfService().simulate(
        db, WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("4"), price=Decimal("100"))
    )
    assert out["not_persisted"] is True
    assert _state(db) == before
    # db.new / db.dirty son IdentitySet: vacíos no son == set().
    assert not db.new
    assert not db.dirty


def test_vender_toda_la_posicion_la_elimina(db):
    _seed(db)
    out = PortfolioWhatIfService().simulate(
        db, WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("10"))
    )
    hypo = out["hypothetical"]
    assert [p["ticker"] for p in hypo["positions"]] == ["MSFT"]
    assert hypo["concentration"]["weights"] == {"MSFT": pytest.approx(1.0)}
    assert hypo["concentration"]["top_1"] == pytest.approx(1.0)
    # Vender convierte posicion en efectivo: el total no pierde los 1000.
    assert hypo["positions_value_base"] == pytest.approx(1000.0)
    assert hypo["cash_value_base"] == pytest.approx(1000.0)
    assert hypo["total_value_base"] == pytest.approx(2000.0)
    # El dividendo de la posición vendida desaparece del hipotético…
    assert hypo["dividend"]["annual_gross_base"] is None
    # …pero el actual no cambia.
    assert out["current"]["dividend"]["annual_gross_base"] == pytest.approx(10.0)


def test_aportacion_sin_precio_es_sin_datos_no_usa_el_ultimo_cierre(db):
    _seed(db)
    out = PortfolioWhatIfService().simulate(
        db, WhatIfModification(ticker="AAPL", action="contribute", quantity=Decimal("10"))
    )
    hypo = out["hypothetical"]
    aapl = next(p for p in hypo["positions"] if p["ticker"] == "AAPL")
    assert aapl["quantity"] == pytest.approx(20.0)
    # Sin precio explícito no se valora la aportación: ni el último cierre
    # (100 €) ni ningún otro precio inventado; la posición queda sin valor.
    assert aapl["value_base"] is None
    assert aapl["weight"] is None
    assert "AAPL" in hypo["valuation_sin_datos"]
    # Solo MSFT tiene valor; el subtotal de posiciones no es el total.
    assert hypo["positions_value_base"] == pytest.approx(1000.0)
    assert hypo["total_value_base"] is None
    assert hypo["cash_sin_datos"] == ["modificacion_sin_precio"]
    assert hypo["cash_value_base"] is None


def test_aportacion_con_precio_valora_solo_lo_aportado(db):
    _seed(db)
    out = PortfolioWhatIfService().simulate(
        db, WhatIfModification(ticker="AAPL", action="contribute", quantity=Decimal("10"), price=Decimal("80"))
    )
    hypo = out["hypothetical"]
    aapl = next(p for p in hypo["positions"] if p["ticker"] == "AAPL")
    assert aapl["quantity"] == pytest.approx(20.0)
    assert aapl["value_base"] == pytest.approx(1800.0)
    # Aportar con precio resta el coste de la caja (negativa = financiacion):
    # el total no crea dinero, sigue en 2000.
    assert hypo["cash_value_base"] == pytest.approx(-800.0)
    assert hypo["total_value_base"] == pytest.approx(2000.0)
    # El dividendo escala con la cantidad: 1 €/acción/año × 20.
    assert hypo["dividend"]["annual_gross_base"] == pytest.approx(20.0)


def test_venta_parcial_reescala_valoracion_y_dividendo(db):
    _seed(db)
    out = PortfolioWhatIfService().simulate(
        db, WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("5"))
    )
    hypo = out["hypothetical"]
    aapl = next(p for p in hypo["positions"] if p["ticker"] == "AAPL")
    assert aapl["value_base"] == pytest.approx(500.0)
    assert hypo["concentration"]["weights"]["AAPL"] == pytest.approx(500 / 1500)
    assert hypo["dividend"]["annual_gross_base"] == pytest.approx(5.0)
    # La posición sin dividendos conocidos sigue en SIN_DATOS, no en cero.
    assert "MSFT" in hypo["dividend"]["sin_datos"]


def test_paridad_sin_cambios_es_la_cartera_actual(db):
    _seed(db)
    out = PortfolioWhatIfService().simulate(db)
    assert out["modification"] is None
    assert out["hypothetical"] == out["current"]
    assert out["current"]["concentration"]["top_1"] == pytest.approx(0.5)
    assert out["current"]["concentration"]["herfindahl"] == pytest.approx(0.5)
    assert out["current"]["total_value_base"] == pytest.approx(2000.0)
    assert out["current"]["exposures"]["sectors"] == {"Tech": pytest.approx(1.0)}
    assert out["current"]["exposures"]["currencies"] == {"EUR": pytest.approx(1.0)}
    PortfolioWhatIfOut.model_validate(out)


@pytest.mark.parametrize(
    ("values", "weights", "top_1", "top_5", "herfindahl"),
    [
        # Largo 150 + corto -50: sobre el total firmado (100) salian
        # top_1 150 % y HHI 2,5; en la base canonica Patrimonio/Riesgo
        # (bruto de largas) la unica larga pesa el 100 %.
        ([150, -50], {"AAA": 1.0}, 1.0, 1.0, 1.0),
        ([150, 50, -50], {"AAA": 0.75, "BBB": 0.25}, 0.75, 1.0, 0.625),
    ],
)
def test_concentracion_con_cortos_usa_bruto_de_largas(db, values, weights, top_1, top_5, herfindahl):
    for ticker, value in zip(("AAA", "BBB", "CCC"), values, strict=False):
        _position(db, _company(db, ticker), value / 10, value)

    out = PortfolioWhatIfService().simulate(db)

    for snapshot in (out["current"], out["hypothetical"]):
        concentration = snapshot["concentration"]
        assert concentration["weights"] == pytest.approx(weights)
        assert concentration["top_1"] == pytest.approx(top_1)
        assert concentration["top_5"] == pytest.approx(top_5)
        assert concentration["herfindahl"] == pytest.approx(herfindahl)
        # weights reconcilia con top_1 y suma 1; el corto no entra.
        assert max(concentration["weights"].values()) == pytest.approx(concentration["top_1"])
        assert sum(concentration["weights"].values()) == pytest.approx(1.0)
        # El reparto firmado de positions no cambia: el corto sigue
        # pesando negativo sobre el total firmado.
        signed = {item["ticker"]: item["weight"] for item in snapshot["positions"]}
        assert signed == pytest.approx(
            {ticker: value / sum(values) for ticker, value in zip(("AAA", "BBB", "CCC"), values, strict=False)}
        )
    PortfolioWhatIfOut.model_validate(out)


def test_sobreventa_y_ticker_ausente_son_error(db):
    _seed(db)
    with pytest.raises(WhatIfError):
        PortfolioWhatIfService().simulate(
            db, WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("11"))
        )
    with pytest.raises(WhatIfError):
        PortfolioWhatIfService().simulate(
            db, WhatIfModification(ticker="NOPE", action="sell", quantity=Decimal("1"))
        )
    # Ni siquiera el intento fallido persiste nada.
    assert _state(db)[2] == 2


def test_cache_por_fingerprint_del_payload(db):
    _seed(db)
    mod = WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("2"), price=Decimal("100"))
    first = PortfolioWhatIfService().simulate(db, mod)
    second = PortfolioWhatIfService().simulate(db, mod)
    assert first["cached"] is False
    assert second["cached"] is True
    assert second["fingerprint"] == first["fingerprint"]
    assert second["hypothetical"] == first["hypothetical"]


def test_fingerprint_incluye_tenant_scope():
    # Borrar tenant_scope del fingerprint haria que la cache compartiera
    # resultados entre tenants (fuga cross-tenant silenciosa): este test lo fija.
    mod = WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("1"))
    rows: list = []
    assert _fingerprint([mod], rows, tenant_scope="tenant-a") != _fingerprint(
        [mod], rows, tenant_scope="tenant-b"
    )
    assert _fingerprint([mod], rows) == _fingerprint([mod], rows, tenant_scope="")


def test_simulate_pasa_tenant_scope_al_fingerprint(db, monkeypatch):
    # W3: si el call site deja de pasar tenant_scope, la cache vuelve a ser
    # cross-tenant aunque _fingerprint lo soporte. Espia el kwargs real.
    _seed(db)
    seen: dict[str, str] = {}
    real = _fingerprint

    def spy(modifications, rows, *, tenant_scope=""):
        seen["tenant_scope"] = tenant_scope
        return real(modifications, rows, tenant_scope=tenant_scope)

    monkeypatch.setattr("app.services.portfolio_whatif_service._fingerprint", spy)
    PortfolioWhatIfService().simulate(
        db, WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("1"))
    )
    assert seen["tenant_scope"] == "tenant-test"


def test_whatif_agrega_filas_duplicadas_del_mismo_ticker(db):
    """Dos filas Position del mismo ticker (sin unicidad portfolio+company)
    suman en el caso base, igual que en el resumen canónico de
    Inicio/Cartera; sin agregar, la última fila ganaba y What-If daba
    otro total para la misma foto. Es la regla canónica, sin flag."""
    aapl, _msft = _seed(db)
    _position(db, aapl, 5, 500)
    out = PortfolioWhatIfService().simulate(
        db, WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("1"))
    )
    current = {item["ticker"]: item for item in out["current"]["positions"]}
    assert current["AAPL"]["quantity"] == 15
    assert current["AAPL"]["value_base"] == 1500
    assert out["current"]["positions_value_base"] == 2500


def test_whatif_caja_con_fx_de_su_fecha_y_as_of_de_la_foto(db):
    """La caja se convierte con el FX de la fecha del saldo (como el total
    canónico), no con el de hoy, y as_of es la fecha más antigua de la
    foto (la caja), no el día del cálculo."""
    from app.models.entities import CashBalance
    from app.services.portfolio_fx_service import PortfolioFXService

    _seed(db)
    cash_date = date.today() - timedelta(days=4)
    db.add(CashBalance(
        currency="USD", balance=Decimal("1000"), settled_cash=Decimal("1000"),
        interest_rate=Decimal("0"), source="manual", as_of=cash_date,
    ))
    fx = PortfolioFXService()
    fx.upsert_rate(
        db, base_currency="EUR", quote_currency="USD",
        rate=Decimal("0.90"), rate_date=cash_date, source="test",
    )
    fx.upsert_rate(
        db, base_currency="EUR", quote_currency="USD",
        rate=Decimal("0.80"), rate_date=date.today(), source="test",
    )
    db.commit()
    out = PortfolioWhatIfService().simulate(db)
    # 1000 USD × 0,90 (FX del saldo), no × 0,80 (FX de hoy).
    assert out["current"]["cash_value_base"] == pytest.approx(900.0)
    assert out["current"]["total_value_base"] == pytest.approx(2900.0)
    assert out["as_of"] == cash_date.isoformat()


def test_suspended_position_is_not_reported_as_missing_fx(db):
    first, _ = _seed(db)
    held = db.query(Position).filter_by(company_id=first.id).one()
    held.market_value_base = None
    held.valuation_hold_reason = "split_pending"
    db.commit()
    out = PortfolioWhatIfService().simulate(db)
    for snapshot in (out["current"], out["hypothetical"]):
        assert "AAPL" in snapshot["valuation_sin_datos"]
        assert "AAPL" not in snapshot["missing_fx"]
        row = next(item for item in snapshot["positions"] if item["ticker"] == "AAPL")
        assert row["value_base"] is None and row["weight"] is None


@pytest.mark.parametrize("balance", ["60", "-60"])
def test_whatif_missing_cash_fx_never_returns_a_complete_amount(db, balance):
    from app.models.entities import CashBalance
    from app.services.portfolio_fx_service import PortfolioFXService

    _seed(db)
    cash_date = date.today() - timedelta(days=1)
    db.add_all([
        CashBalance(currency="EUR", balance=Decimal("25"), as_of=cash_date),
        CashBalance(currency="USD", balance=Decimal(balance), as_of=cash_date),
    ])
    db.commit()
    before = _state(db)
    service = PortfolioWhatIfService()
    modification = WhatIfModification(ticker="AAPL", action="sell", quantity=Decimal("1"))
    incomplete = PortfolioWhatIfOut.model_validate(service.simulate(db, modification))
    assert incomplete.current.cash_sin_datos == incomplete.hypothetical.cash_sin_datos == ["USD"]
    assert incomplete.current.cash_value_base is incomplete.hypothetical.cash_value_base is None
    assert incomplete.current.total_value_base is incomplete.hypothetical.total_value_base is None
    assert incomplete.current.positions_value_base == pytest.approx(2000)
    assert incomplete.hypothetical.positions_value_base == pytest.approx(1900)
    assert _state(db) == before

    # Solo añadir el FX de la foto permite calcular ambos totales, también si
    # la caja extranjera era deuda. El caso incompleto no puede quedar cacheado.
    PortfolioFXService().upsert_rate(
        db, base_currency="EUR", quote_currency="USD",
        rate=Decimal("0.90"), rate_date=cash_date, source="synthetic",
    )
    db.commit()
    complete = PortfolioWhatIfOut.model_validate(service.simulate(db, modification))
    cash = 25 + float(Decimal(balance) * Decimal("0.90"))
    assert not complete.cached
    assert complete.current.cash_sin_datos == complete.hypothetical.cash_sin_datos == []
    assert complete.current.cash_value_base == pytest.approx(cash)
    assert complete.hypothetical.cash_value_base == pytest.approx(cash + 100)
    assert complete.current.total_value_base == complete.hypothetical.total_value_base == pytest.approx(2000 + cash)
    assert _state(db) == before


def test_whatif_priced_addition_cannot_value_an_unknown_existing_position(db):
    first, _ = _seed(db)
    held = db.query(Position).filter_by(company_id=first.id).one()
    held.valuation_hold_reason = "split_pending"
    db.commit()
    out = PortfolioWhatIfService().simulate(
        db, WhatIfModification(ticker="AAPL", action="contribute", quantity=Decimal("1"), price=Decimal("80"))
    )
    hypo = out["hypothetical"]
    aapl = next(row for row in hypo["positions"] if row["ticker"] == "AAPL")
    assert aapl["quantity"] == 11 and aapl["value_base"] is None
    assert hypo["valuation_sin_datos"] == ["AAPL"]
    assert hypo["cash_value_base"] == pytest.approx(-80)
    assert hypo["positions_value_base"] == pytest.approx(1000)
    assert hypo["total_value_base"] is None


def test_whatif_http_serializes_incomplete_cash_as_null(db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.portfolio import router
    from app.core.database import get_db
    from app.models.entities import CashBalance

    _seed(db)
    cash_date = date.today() - timedelta(days=1)
    db.add_all([
        CashBalance(currency="EUR", balance=Decimal("25"), as_of=cash_date),
        CashBalance(currency="USD", balance=Decimal("-60"), as_of=cash_date),
    ])
    db.commit()
    before = _state(db)
    app = FastAPI()
    app.include_router(router, prefix="/api/portfolio")
    app.dependency_overrides[get_db] = lambda: db

    with TestClient(app) as client:
        response = client.post(
            "/api/portfolio/what-if", json={"ticker": "AAPL", "action": "sell", "quantity": "1"},
        )
    assert response.status_code == 200
    payload = response.json()
    assert payload["not_persisted"] is True
    assert payload["current"]["total_value_base"] is None
    assert payload["current"]["cash_value_base"] is None
    assert payload["current"]["cash_sin_datos"] == ["USD"]
    assert payload["hypothetical"]["positions_value_base"] == 1900
    assert _state(db) == before
