"""Contrato de linaje de datos: procedencia, licencia, nivel de precio y
bloqueo de exportación sin derechos.

Fuentes de contrato: una de precios (Yahoo Finance), SEC EDGAR y fuentes
macro oficiales (BCE, Eurostat, Banco de España, Tesoro de EE. UU.).
Sin red: todo el catálogo es estático y fundado en las notas del repo.
"""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import export as export_route
from app.core.database import Base, get_db
from app.core.local_date import local_today
from app.models import Company, MarketPrice, Portfolio, Position, Tenant
from app.services.data_lineage import (
    apply_export_guard,
    freshness,
    observation_lineage,
    price_level,
    terms_for_source,
)
from app.services.portfolio_fx_service import PortfolioFXService
from app.services.portfolio_quality_service import portfolio_quality

TODAY = date(2026, 12, 14)


def test_price_source_contract_yahoo_is_personal_use_and_not_exportable():
    lineage = observation_lineage(
        "yahoo_finance_intraday",
        observed_at=date(2026, 12, 11),
        fetched_at=date(2026, 12, 11),
        today=TODAY,
    )
    assert lineage["provider"] == "Yahoo Finance"
    assert lineage["dataset"] == "quotes_intraday"
    assert lineage["license_class"] == "personal_use_only"
    assert lineage["observed_at"] == "2026-12-11"
    # La fuente no declara fecha de publicación: no se copia la de observación.
    assert lineage["published_at"] is None
    assert lineage["fetched_at"] == "2026-12-11"
    assert lineage["freshness"] == {"status": "fresh", "age_days": 3, "stale_after_days": 4}
    assert lineage["attribution"] == "Yahoo Finance"
    assert lineage["commercial_use_allowed"] is False
    assert lineage["redistribution_allowed"] is False
    assert lineage["export_allowed"] is False


def test_sec_contract_is_public_official_and_exportable():
    lineage = observation_lineage(
        "sec_edgar",
        dataset="filings_xbrl",
        observed_at=date(2026, 11, 1),
        published_at=date(2026, 11, 2),
        fetched_at=date(2026, 11, 3),
        today=TODAY,
    )
    assert lineage["provider"] == "SEC EDGAR"
    assert lineage["license_class"] == "public_official"
    assert lineage["published_at"] == "2026-11-02"
    assert lineage["commercial_use_allowed"] is True
    assert lineage["redistribution_allowed"] is True
    assert lineage["export_allowed"] is True
    assert lineage["attribution"] == "SEC EDGAR"


def test_official_macro_contracts_are_exportable_with_attribution():
    for source, provider in (
        ("ecb", "Banco Central Europeo"),
        ("eurostat", "Eurostat"),
        ("bde", "Banco de España"),
        ("treasury", "US Department of the Treasury"),
    ):
        terms = terms_for_source(source)
        assert terms.provider == provider, source
        assert terms.license_class in ("public_official", "open_attribution"), source
        assert terms.export_allowed is True, source
        assert terms.attribution, source
    # El euríbor vía BdE es de un administrador tercero: sin derechos
    # acreditados, no se exporta aunque el resto del BdE sea CC BY.
    euribor = terms_for_source("bde_euribor")
    assert euribor.export_allowed is False
    assert euribor.commercial_use_allowed is None


def test_unknown_and_unverified_plan_sources_fail_closed():
    for source in ("proveedor_inventado", "", None, "fmp", "twelvedata"):
        terms = terms_for_source(source)
        assert terms.export_allowed is False, source
        # No consta no es un sí: nunca True sin nota verificada en el repo.
        assert terms.commercial_use_allowed is not True, source
        assert terms.redistribution_allowed is not True, source
    assert terms_for_source("manual").license_class == "user_own"
    assert terms_for_source("ibkr_flex").export_allowed is True


def test_freshness_marks_stale_after_price_ceiling_and_missing_without_date():
    assert freshness(date(2026, 12, 10), today=TODAY)["status"] == "fresh"
    assert freshness(date(2026, 12, 9), today=TODAY)["status"] == "stale"
    assert freshness(None, today=TODAY) == {
        "status": "missing",
        "age_days": None,
        "stale_after_days": 4,
    }


def test_price_levels_distinguish_market_trade_carried_and_missing():
    base = dict(
        market_price=100.0,
        valuation_hold=False,
        position_source="ibkr_flex",
        position_as_of=TODAY,
        quote_date=TODAY,
        today=TODAY,
    )
    assert price_level(**base) == ("market", "none")
    assert price_level(**{**base, "quote_date": TODAY - timedelta(days=9)})[0] == "carried_forward"
    # Fecha de valoración por delante de la cotización: precio arrastrado.
    assert price_level(**{**base, "quote_date": TODAY - timedelta(days=1)})[0] == "carried_forward"
    assert price_level(
        **{**base, "position_source": "postgres_ledger", "quote_date": None}
    ) == ("trade_average", "refresh_quote")
    assert price_level(**{**base, "market_price": 0.0, "quote_date": None})[0] == "missing"
    assert price_level(**{**base, "valuation_hold": True}) == (
        "missing",
        "verify_valuation_hold",
    )
    # Extracto reciente sin cotización guardada: precio vigente declarado;
    # extracto antiguo: arrastrado, no cotización de hoy.
    assert price_level(**{**base, "quote_date": None})[0] == "market"
    assert price_level(
        **{**base, "quote_date": None, "position_as_of": TODAY - timedelta(days=30)}
    )[0] == "carried_forward"


def test_export_guard_blocks_personal_fields_only_when_enforced():
    row = {"ticker": "MSFT", "quantity": 10.0, "market_price": 150.0, "average_cost": 100.0}
    sources = {"market_price": "yahoo_finance", "quantity": "ibkr_flex", "average_cost": "ibkr_flex"}
    declared, blocked = apply_export_guard(row, sources, enforce=False)
    assert declared == row  # sin flag la fila pasa intacta...
    assert blocked == [
        {
            "field": "market_price",
            "provider": "Yahoo Finance",
            "license_class": "personal_use_only",
            "reason": "personal_use_only",
        }
    ]  # ...pero el bloqueo se declara igual
    guarded, _ = apply_export_guard(row, sources, enforce=True)
    assert guarded["market_price"] is None
    assert guarded["quantity"] == 10.0 and guarded["average_cost"] == 100.0
    assert row["market_price"] == 150.0  # la fila original no se muta


def _seed_quality(db: Session) -> None:
    tenant = Tenant(external_id="lineage-one", name="Lineage")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    portfolio = Portfolio(name="Main", base_currency="EUR", is_default=True)
    db.add(portfolio)
    db.flush()
    today = local_today()
    specs = [
        # ticker, fuente posición, as_of, precio, cotización (fuente, fecha)
        ("MKT", "ibkr_flex", today, 100, ("yahoo_finance", today)),
        ("OLD", "ibkr_flex", today, 100, ("yahoo_finance", today - timedelta(days=9))),
        ("TRD", "postgres_ledger", today, 100, None),
        ("NON", "manual", today, 0, None),
    ]
    for ticker, source, as_of, price, quote in specs:
        company = Company(
            ticker=ticker, name=ticker, exchange="X", currency="EUR", sector="S",
            industry="I", company_type="holding", valuation_model="unassigned",
        )
        db.add(company)
        db.flush()
        db.add(Position(
            portfolio_id=portfolio.id, company_id=company.id, quantity=10,
            average_cost=50, cost_basis_base=500, market_price=price,
            currency="EUR", as_of=as_of, source=source,
        ))
        if quote is not None:
            quote_source, quote_day = quote
            db.add(MarketPrice(
                company_id=company.id, date=quote_day, close=Decimal("100"),
                source=quote_source,
            ))
    db.commit()


def test_portfolio_quality_reports_price_lineage_and_affected_positions():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        _seed_quality(db)
        result = portfolio_quality(db)
    lineage = result["lineage"]
    assert lineage["price_levels"] == {
        "market": 1, "trade_average": 1, "carried_forward": 1, "missing": 1,
    }
    assert lineage["affected_total"] == 3
    affected = {row["ticker"]: row for row in lineage["affected"]}
    assert affected["OLD"]["level"] == "carried_forward"
    assert affected["OLD"]["provider"] == "Yahoo Finance"
    assert affected["OLD"]["license_class"] == "personal_use_only"
    assert affected["OLD"]["freshness"]["status"] == "stale"
    assert affected["OLD"]["action"] == "refresh_quote"
    assert affected["TRD"]["level"] == "trade_average"
    assert affected["TRD"]["export_allowed"] is True  # operaciones propias
    assert affected["NON"]["level"] == "missing"
    assert "stale_or_missing_prices" in result["reasons"]
    sources = {row["source"]: row for row in lineage["sources"]}
    assert sources["yahoo_finance"]["positions"] == 2
    assert sources["yahoo_finance"]["export_allowed"] is False
    assert lineage["export_blocked_fields"] == [
        {
            "field": "market_price",
            "provider": "Yahoo Finance",
            "license_class": "personal_use_only",
            "reason": "personal_use_only",
        }
    ]
    assert not db.new and not db.dirty and not db.deleted


def _export_json(monkeypatch, *, enforced: bool):
    monkeypatch.setattr(export_route.TaxReportService, "compute_report", lambda *a: {})
    monkeypatch.setattr(
        export_route, "get_settings",
        lambda: SimpleNamespace(data_lineage_v2=enforced),
    )
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as seed:
        seed.info["tenant_id"] = 1
        portfolio = PortfolioFXService().ensure_portfolio(seed)
        company = Company(
            ticker="MSFT", name="Microsoft", exchange="NASDAQ", currency="USD",
            company_type="operating", valuation_model="dcf",
        )
        seed.add(company)
        seed.flush()
        seed.add(Position(
            company_id=company.id, portfolio_id=portfolio.id, quantity=Decimal("10"),
            average_cost=Decimal("100"), market_price=Decimal("150"),
            market_value=Decimal("1500"), unrealized_pnl=Decimal("500"),
            currency="USD", base_currency="EUR", market_value_native=Decimal("1500"),
            cost_basis_native=Decimal("1000"), market_value_base=Decimal("1350"),
            cost_basis_base=Decimal("800"), unrealized_pnl_base=Decimal("550"),
            fx_rate=Decimal("0.9"), source="manual", as_of=local_today(),
        ))
        seed.add(MarketPrice(
            company_id=company.id, date=local_today(), close=Decimal("150"),
            source="yahoo_finance",
        ))
        seed.commit()
    app = FastAPI()
    app.include_router(export_route.router, prefix="/api/export")

    def isolated_db():
        with Session(engine) as db:
            db.info["tenant_id"] = 1
            yield db

    app.dependency_overrides[get_db] = isolated_db
    response = TestClient(app).get("/api/export/2026?format=json")
    engine.dispose()
    assert response.status_code == 200
    return response.json()


def test_export_declares_lineage_and_blocks_only_with_flag(monkeypatch):
    declared = _export_json(monkeypatch, enforced=False)
    position = declared["positions"][0]
    assert position["price_source"] == "yahoo_finance"
    assert position["price_provider"] == "Yahoo Finance"
    assert position["price_license_class"] == "personal_use_only"
    assert position["market_price"] == 150.0  # flag apagado: contenido intacto
    assert declared["data_lineage"]["export_guard_enforced"] is False
    assert {item["field"] for item in declared["data_lineage"]["blocked_fields"]} == {
        "market_price", "market_value_native", "market_value_base",
        "unrealized_pnl_native", "unrealized_pnl_base",
    }
    assert declared["data_lineage"]["attributions"] == ["Yahoo Finance"]

    guarded = _export_json(monkeypatch, enforced=True)
    position = guarded["positions"][0]
    assert guarded["data_lineage"]["export_guard_enforced"] is True
    assert position["market_price"] is None
    assert position["market_value_native"] is None
    assert position["market_value_base"] is None
    assert position["unrealized_pnl_native"] is None
    # Cantidad y coste son datos del usuario: se exportan siempre.
    assert position["quantity"] == 10.0
    assert position["average_cost"] == 100.0
    assert position["cost_basis_base"] == 800.0
