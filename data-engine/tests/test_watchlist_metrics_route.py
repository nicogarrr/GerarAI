"""GET /api/watchlist/metrics/{symbol} con response_model.

Forma medida contra la ruta: las cinco ramas de salida devuelven el mismo
envelope de 4 claves (market_cap, per, currency, sources); los huecos sin
base van a null, nunca se fabrica el numero. Servicio real, sin mock.
"""
from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, Tenant
from tests.auth_helpers import auth_settings, signed_request

SECRET = "watchlist-metrics-secret-"


def _client(monkeypatch) -> tuple[TestClient, str, str]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"watchlist-metrics-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_ext, name="Watchlist metrics test"))
    db.commit()
    db.close()
    return TestClient(main.app), tenant_ext, "watchlist-metrics-user"


def test_metrics_unknown_symbol(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    res = signed_request(client, SECRET, tenant, user, "GET", "/api/watchlist/metrics/NOPE")

    assert res.status_code == 200, res.text
    payload = res.json()
    assert set(payload) == {"market_cap", "per", "currency", "sources", "per_eps", "per_price", "per_price_date", "per_kind", "market_cap_currency", "market_cap_source", "market_cap_as_of", "market_cap_derived"}
    assert payload["market_cap"] is None
    assert payload["per"] is None
    assert payload["currency"] is None
    assert payload["sources"] == []


def test_metrics_company_without_data(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    db = SessionLocal()
    # Ticker propio del archivo: la BD de tests es compartida por sesion y otro
    # archivo de watchlist ya siembra ACME (choque UNIQUE en companies.ticker).
    db.add(Company(ticker="ACMX", name="Acme Metrics", exchange="NYSE", currency="USD",
                   company_type="operating", valuation_model="unassigned"))
    db.commit()
    db.close()

    res = signed_request(client, SECRET, tenant, user, "GET", "/api/watchlist/metrics/ACMX")

    assert res.status_code == 200, res.text
    payload = res.json()
    assert set(payload) == {"market_cap", "per", "currency", "sources", "per_eps", "per_price", "per_price_date", "per_kind", "market_cap_currency", "market_cap_source", "market_cap_as_of", "market_cap_derived"}
    # Sin hechos financieros ni precios: huecos a null, divisa de la ficha.
    assert payload["market_cap"] is None
    assert payload["per"] is None
    assert payload["currency"] == "USD"
    assert payload["sources"] == []


def _seed_eps(ticker: str, rows: list[tuple[str, int, float]], tenant_ext: str) -> None:
    from datetime import date, timedelta
    from decimal import Decimal

    from sqlalchemy import select

    from app.models import FinancialFact, MarketPrice

    db = SessionLocal()
    tenant_id = db.scalar(select(Tenant.id).where(Tenant.external_id == tenant_ext))
    company = Company(ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
                      company_type="operating", valuation_model="unassigned")
    db.add(company)
    db.commit()
    db.add(MarketPrice(company_id=company.id, date=date.today() - timedelta(days=1), open=11.88, high=11.88,
                       low=11.88, close=Decimal("11.88"), volume=1000, quote_currency="USD", source="test"))
    for period, fy, value in rows:
        db.add(FinancialFact(company_id=company.id, metric="eps_diluted", value=Decimal(str(value)),
                             unit="USD/share", period=period, fiscal_year=fy, fiscal_quarter="FY",
                             source_type="SEC", is_reported=True, tenant_id=tenant_id))
    db.commit()
    db.close()


def test_per_del_ultimo_ejercicio_aunque_sea_de_perdidas(monkeypatch) -> None:
    # AbCellera (BD local): BPA 0,50 en 2022 y pérdidas en 2023-2025. Antes: PER 23,8 con el BPA de 2022.
    from datetime import date

    client, tenant, user = _client(monkeypatch)
    y = date.today().year - 1
    _seed_eps("ABCX", tenant_ext=tenant, rows=[(f"{y - 3}-12-31:FY", y - 3, 0.50), (f"{y - 2}-12-31:FY", y - 2, -0.51),
                       (f"{y - 1}-12-31:FY", y - 1, -0.55), (f"{y}-12-31:FY", y, -0.49)])

    payload = signed_request(client, SECRET, tenant, user, "GET", "/api/watchlist/metrics/ABCX").json()

    assert payload["per"] is None
    assert any(s.startswith(f"PER: N/D: eps_diluted FY{y} = -0.49") for s in payload["sources"]), payload


def test_per_con_el_ultimo_ejercicio_con_beneficio(monkeypatch) -> None:
    from datetime import date

    client, tenant, user = _client(monkeypatch)
    y = date.today().year - 1
    _seed_eps("PERX", tenant_ext=tenant, rows=[(f"{y - 1}-12-31:FY", y - 1, -1.0), (f"{y}-12-31:FY", y, 0.50)])

    payload = signed_request(client, SECRET, tenant, user, "GET", "/api/watchlist/metrics/PERX").json()

    assert abs(payload["per"] - 23.76) < 1e-9
    # A18: denominador/numerador declarados para recomputar con precio vivo.
    assert payload["per_eps"] == 0.50 and payload["per_kind"] == "fy"
    assert payload["per_price"] == 11.88 and payload["per_price_date"]


def test_per_canonico_ttm_manda_sobre_el_fy(monkeypatch) -> None:
    # A15-4: con BPA TTM vigente el PER es cierre / BPA TTM canónico (el de
    # la ficha), no cierre / BPA FY. 4 trimestres de 0,25 = TTM 1,00;
    # cierre 11,88 -> PER 11,88 (con el FY de 0,50 saldría 23,76).
    from datetime import date, timedelta
    from decimal import Decimal

    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models import Company, FinancialFact, MarketPrice, Tenant

    client, tenant, user = _client(monkeypatch)
    db = SessionLocal()
    tenant_id = db.scalar(select(Tenant.id).where(Tenant.external_id == tenant))
    company = Company(ticker="TTMX", name="Ttm Co", exchange="NASDAQ", currency="USD",
                      company_type="operating", valuation_model="unassigned")
    db.add(company)
    db.commit()
    today = date.today()
    db.add(MarketPrice(company_id=company.id, date=today - timedelta(days=1), open=11.88, high=11.88,
                       low=11.88, close=Decimal("11.88"), volume=1000, quote_currency="USD", source="test"))
    for i, label in enumerate(["Q1", "Q2", "Q3", "Q4"]):
        end = today - timedelta(days=30 + 91 * (3 - i))
        db.add(FinancialFact(company_id=company.id, metric="eps_diluted", value=Decimal("0.25"),
                             unit="USD/share", period=f"{end.isoformat()}:{label}",
                             fiscal_year=end.year, fiscal_quarter=label,
                             source_type="SEC", is_reported=True, tenant_id=tenant_id))
    fy_end = today - timedelta(days=400)
    db.add(FinancialFact(company_id=company.id, metric="eps_diluted", value=Decimal("0.50"),
                         unit="USD/share", period=f"{fy_end.isoformat()}:FY",
                         fiscal_year=fy_end.year, fiscal_quarter="FY",
                         source_type="SEC", is_reported=True, tenant_id=tenant_id))
    db.commit()
    db.close()

    payload = signed_request(client, SECRET, tenant, user, "GET", "/api/watchlist/metrics/TTMX").json()

    assert abs(payload["per"] - 11.88) < 1e-9, payload
    assert payload["per_eps"] == 1.0 and payload["per_kind"] == "ttm", payload
    assert any("eps_diluted TTM" in s and "OFICIAL" in s for s in payload["sources"]), payload


def test_per_eps_no_se_expone_si_el_cierre_se_convirtio_por_fx(monkeypatch) -> None:
    # SHEL.L: cotiza en GBp, cuentas/EPS en USD. El PER del cierre se
    # convierte por FX y es correcto, pero exponer per_eps haria que la
    # lista dividiera el precio vivo en peniques entre un EPS en dolares.
    from datetime import date, timedelta
    from decimal import Decimal

    from sqlalchemy import select

    from app.models import Company, FXRate, FinancialFact, MarketPrice

    client, tenant, user = _client(monkeypatch)
    db = SessionLocal()
    tenant_id = db.scalar(select(Tenant.id).where(Tenant.external_id == tenant))
    company = Company(ticker="SHLX", name="Shell-like", exchange="LSE", currency="USD",
                      company_type="operating", valuation_model="unassigned")
    db.add(company)
    db.commit()
    today = date.today()
    # 2500 GBp = 25 GBP; GBP->USD 1,25 => cierre 31,25 USD; EPS FY 2,50.
    db.add(MarketPrice(company_id=company.id, date=today - timedelta(days=1), open=2500, high=2500,
                       low=2500, close=Decimal("2500"), volume=1000, quote_currency="GBp", source="test"))
    db.add(FXRate(tenant_id=tenant_id, base_currency="USD", quote_currency="GBP",
                  rate=Decimal("1.25"), rate_date=today - timedelta(days=1), source="test"))
    y = today.year - 1
    db.add(FinancialFact(company_id=company.id, metric="eps_diluted", value=Decimal("2.50"),
                         unit="USD/share", period=f"{y}-12-31:FY", fiscal_year=y, fiscal_quarter="FY",
                         source_type="SEC", is_reported=True, tenant_id=tenant_id))
    db.commit()
    db.close()

    payload = signed_request(client, SECRET, tenant, user, "GET", "/api/watchlist/metrics/SHLX").json()

    assert abs(payload["per"] - 12.5) < 1e-9, payload
    assert payload["per_eps"] is None, payload
    assert payload["per_kind"] == "fy", payload


def _seed_adr(ticker: str, factor_tags: list[str], tenant_ext: str) -> None:
    from datetime import date, timedelta
    from decimal import Decimal

    from sqlalchemy import select

    from app.models import FinancialFact, MarketPrice

    db = SessionLocal()
    tenant_id = db.scalar(select(Tenant.id).where(Tenant.external_id == tenant_ext))
    company = Company(ticker=ticker, name=ticker, exchange="NYSE", currency="USD",
                      company_type="operating", valuation_model="unassigned",
                      factor_tags=factor_tags)
    db.add(company)
    db.commit()
    # Cierre por ADR 250; BPA FY por ordinaria 2,50.
    db.add(MarketPrice(company_id=company.id, date=date.today() - timedelta(days=1), open=250, high=250,
                       low=250, close=Decimal("250"), volume=1000, quote_currency="USD", source="test"))
    y = date.today().year - 1
    db.add(FinancialFact(company_id=company.id, metric="eps_diluted", value=Decimal("2.50"),
                         unit="USD/share", period=f"{y}-12-31:FY", fiscal_year=y, fiscal_quarter="FY",
                         source_type="SEC", is_reported=True, tenant_id=tenant_id))
    db.commit()
    db.close()


def test_per_adr_divide_por_el_ratio_como_el_screener(monkeypatch) -> None:
    # A19: 1 ADR = 5 ordinarias (TSM-like). PER = 250 / (2,50 x 5) = 20x,
    # el mismo que screener/Cerebro; antes la watchlist enseñaba 100x.
    # per_eps va por ADR (12,50) para el recomputo con precio vivo.
    client, tenant, user = _client(monkeypatch)
    _seed_adr("ADRX", ["adr:5"], tenant)

    payload = signed_request(client, SECRET, tenant, user, "GET", "/api/watchlist/metrics/ADRX").json()

    assert abs(payload["per"] - 20.0) < 1e-9, payload
    assert payload["per_eps"] == 12.50 and payload["per_price"] == 250, payload
    assert any("1 ADR = 5 ordinarias" in s for s in payload["sources"]), payload


def test_per_adr_sin_ratio_es_nd_con_motivo(monkeypatch) -> None:
    # Marcado ADR sin ratio: N/D con motivo, nunca el PER inflado (100x).
    client, tenant, user = _client(monkeypatch)
    _seed_adr("ADRY", ["adr"], tenant)

    payload = signed_request(client, SECRET, tenant, user, "GET", "/api/watchlist/metrics/ADRY").json()

    assert payload["per"] is None, payload
    assert any(s.startswith("PER: N/D: ADR sin ratio") for s in payload["sources"]), payload


def test_market_cap_declara_divisa_y_fecha_propias(monkeypatch) -> None:
    # A19: hecho de cap en USD (backfill Finnhub) de emisora EUR: la ruta
    # declara divisa/fecha/fuente del hecho para que la lista no lo rotule
    # en euros ni lo enseñe sin fecha como si fuera vigente.
    from datetime import date, timedelta
    from decimal import Decimal

    from sqlalchemy import select

    from app.models import FinancialFact

    client, tenant, user = _client(monkeypatch)
    db = SessionLocal()
    tenant_id = db.scalar(select(Tenant.id).where(Tenant.external_id == tenant))
    company = Company(ticker="CAPX", name="Cap Co", exchange="BME", currency="EUR",
                      company_type="operating", valuation_model="unassigned")
    db.add(company)
    db.commit()
    as_of = date.today() - timedelta(days=3)
    db.add(FinancialFact(company_id=company.id, metric="market_cap",
                         value=Decimal("39000000000"), unit="USD",
                         period=as_of.isoformat(), source_type="Finnhub",
                         is_reported=True, tenant_id=tenant_id))
    db.commit()
    db.close()

    payload = signed_request(client, SECRET, tenant, user, "GET", "/api/watchlist/metrics/CAPX").json()

    assert payload["market_cap"] == 39_000_000_000, payload
    assert payload["market_cap_currency"] == "USD", payload
    assert payload["market_cap_as_of"] == as_of.isoformat(), payload
    assert payload["market_cap_source"] == "Finnhub", payload
    assert payload["market_cap_derived"] is False, payload
    assert payload["currency"] == "EUR", payload
