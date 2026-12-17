"""Rutas /taxes: validación de ejercicio, errores mapeados a HTTP y que la vista
previa y el GET no escriban datos. Esquema propio en memoria.

Run from data-engine/:
    pytest tests/test_taxes_routes.py -v
"""

from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Numeric, create_engine, extract
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import taxes
from app.core.database import Base, get_db
from app.models import Company, Portfolio, TaxReport, Tenant, Transaction
from app.services import tax_harvest_service, tax_report_service


@pytest.fixture()
def env():
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as s:
        t = Tenant(external_id="tax-routes", name="t", metadata_={})
        s.add(t)
        s.commit()
        tenant_id = t.id

    def _db():
        with factory() as session:
            session.info["tenant_id"] = tenant_id
            yield session

    app = FastAPI()
    app.include_router(taxes.router, prefix="/taxes")
    app.dependency_overrides[get_db] = _db
    yield TestClient(app, raise_server_exceptions=False), factory


@pytest.mark.parametrize("year", [1999, 2201])
@pytest.mark.parametrize("method,path", [
    ("get", "/taxes/report/{y}"),
    ("post", "/taxes/report/{y}/regenerate"),
    ("get", "/taxes/modelo720/{y}/thresholds"),
    ("get", "/taxes/modelo720/{y}/file"),
])
def test_year_out_of_range_is_400_everywhere(env, method, path, year):
    client, _ = env
    r = getattr(client, method)(path.format(y=year))
    assert r.status_code == 400
    assert "2000" in r.json()["detail"]


def test_preview_rejects_tme_outside_0_100_and_extra_decimals(env):
    client, _ = env
    for bad in (-1, 100.01, "19.123"):
        r = client.post("/taxes/report/2024/preview", json={"tme_percent": bad})
        assert r.status_code == 422, bad
    assert client.post("/taxes/report/2024/preview", json={}).status_code == 422
    assert client.post("/taxes/report/1990/preview", json={"tme_percent": 19}).status_code == 400


def test_preview_converts_percent_to_ratio_and_maps_value_error(env, monkeypatch):
    client, _ = env
    seen = {}

    class Fake:
        def get_report(self, db, year, tme=None):
            seen["tme"], seen["year"] = tme, year
            return {"ok": True}

    monkeypatch.setattr(taxes, "TaxReportService", Fake)
    r = client.post("/taxes/report/2024/preview", json={"tme_percent": "19.00"})
    assert r.status_code == 200 and seen == {"tme": Decimal("0.19"), "year": 2024}

    class Boom:
        def get_report(self, *a, **k):
            raise ValueError("sin datos")

    monkeypatch.setattr(taxes, "TaxReportService", Boom)
    r = client.post("/taxes/report/2024/preview", json={"tme_percent": 5})
    assert r.status_code == 400 and r.json()["detail"] == "sin datos"
    r = client.get("/taxes/report/2024")
    assert r.status_code == 400 and r.json()["detail"] == "sin datos"

    class BoomRegen:
        def regenerate_report(self, *a, **k):
            raise ValueError("no regenerable")

    monkeypatch.setattr(taxes, "TaxReportService", BoomRegen)
    r = client.post("/taxes/report/2024/regenerate")
    assert r.status_code == 400 and r.json()["detail"] == "no regenerable"


def test_get_report_and_preview_do_not_persist(env):
    client, factory = env
    assert client.get("/taxes/report/2024").status_code in (200, 400)
    assert client.post("/taxes/report/2024/preview", json={"tme_percent": 19}).status_code in (200, 400)
    with factory() as s:
        assert s.query(TaxReport).count() == 0


def test_declarant_roundtrip_and_error_mapping(env, monkeypatch):
    client, _ = env
    assert client.put("/taxes/declarant", json={"nif": "12345678Z", "bogus": 1}).status_code == 422
    r = client.put("/taxes/declarant", json={"nif": "12345678Z", "apellidos_nombre": "Perez Ana"})
    assert r.status_code == 200
    got = client.get("/taxes/declarant").json()
    assert got["nif"] == "12345678Z"

    def deny(*a, **k):
        raise PermissionError("sin acceso")

    monkeypatch.setattr(taxes.tax_declarant_service, "read", deny)
    monkeypatch.setattr(taxes.tax_declarant_service, "write", deny)
    assert client.get("/taxes/declarant").status_code == 403
    assert client.put("/taxes/declarant", json={"nif": "x"}).status_code == 403

    def bad(*a, **k):
        raise ValueError("NIF inválido")

    monkeypatch.setattr(taxes.tax_declarant_service, "write", bad)
    r = client.put("/taxes/declarant", json={"nif": "x"})
    assert r.status_code == 400 and r.json()["detail"] == "NIF inválido"


def test_holdings_and_modelo720_endpoints_respond(env):
    client, _ = env
    assert client.get("/taxes/holdings").json() == []
    r = client.get("/taxes/modelo720/2024/file")
    assert r.status_code == 200 and r.json().get("available") is False
    assert client.get("/taxes/modelo720/2024/thresholds").status_code == 200


def test_harvest_year_out_of_range_is_400(env):
    client, _ = env
    assert client.get("/taxes/harvest/1999").status_code == 400
    assert client.get("/taxes/harvest/2201").status_code == 400


def test_harvest_passes_force_and_maps_value_error(env, monkeypatch):
    client, _ = env
    seen = {}

    class Fake:
        def scan(self, db, *, fiscal_year, force=False, today=None):
            seen.update(fiscal_year=fiscal_year, force=force)
            return {"available": True, "fiscal_year": fiscal_year}

    monkeypatch.setattr(taxes, "TaxHarvestService", Fake)
    r = client.get("/taxes/harvest/2026")
    assert r.status_code == 200 and seen == {"fiscal_year": 2026, "force": False}
    r = client.get("/taxes/harvest/2026?force=true")
    assert r.status_code == 200 and seen == {"fiscal_year": 2026, "force": True}

    class Boom:
        def scan(self, *a, **k):
            raise ValueError("no es el ejercicio en curso")

    monkeypatch.setattr(taxes, "TaxHarvestService", Boom)
    r = client.get("/taxes/harvest/2026")
    assert r.status_code == 400 and r.json()["detail"] == "no es el ejercicio en curso"


def test_harvest_get_does_not_persist(env):
    client, factory = env
    assert client.get("/taxes/harvest/2026").status_code in (200, 400)
    with factory() as s:
        assert s.query(TaxReport).count() == 0


def test_harvest_with_postgres_numeric_year_keeps_prior_losses_on_retry(env, monkeypatch):
    client, factory = env
    monkeypatch.setattr(tax_harvest_service, "local_today", lambda: date(2026, 12, 16))
    # PostgreSQL EXTRACT devuelve NUMERIC (Decimal en psycopg). Reproducir
    # ese tipo en SQLite sin simular el informe, la consulta ni el escaneo.
    monkeypatch.setattr(
        tax_report_service, "extract", lambda field, col: extract(field, col).cast(Numeric(4, 0)),
    )
    with factory() as db:
        db.info["tenant_id"] = db.query(Tenant).one().id
        portfolio = Portfolio(name="P", base_currency="EUR", is_default=True)
        company = Company(ticker="SCAN", name="Scan", exchange="XETRA", currency="EUR",
                          company_type="holding", valuation_model="unassigned")
        db.add_all([portfolio, company])
        db.flush()
        for year, buy, sell in [(2025, 150, 120), (2026, 130, 200)]:
            for month, action, price in [(1, "buy", buy), (6, "sell", sell)]:
                db.add(Transaction(
                    company_id=company.id, portfolio_id=portfolio.id, trade_date=date(year, month, 5),
                    action=action, quantity=Decimal(1), price=Decimal(price), fees=Decimal(0), currency="EUR",
                ))
        db.commit()

    for suffix in ("", "", "?force=true"):
        response = client.get(f"/taxes/harvest/2026{suffix}")
        assert response.status_code == 200, response.text
        realized = response.json()["realized"]
        assert realized["net_gyp_base"] == 70
        assert realized["prior_losses_applied_base"] == 30
        assert realized["compensable_gains_base"] == 40
    with factory() as db:
        assert db.query(TaxReport).count() == 0
