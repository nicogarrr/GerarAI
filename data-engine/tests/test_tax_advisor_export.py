"""Tests for the Spanish tax advisor CSV pack (read-only IRPF + Modelo 720)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes.taxes import router as taxes_router
from app.core.database import get_db
from app.models.entities import Base, Company, FXRate, Portfolio, Transaction
from app.services.tax_advisor_export import build_advisor_csv, build_advisor_pack
from main import app


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _seed_2025_portfolio(db: Session) -> None:
    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    company = Company(
        ticker="AAPL",
        name="=SUM(A1:A2)",
        exchange="NASDAQ",
        currency="USD",
        sector="Technology",
        industry="Consumer Electronics",
        company_type="mature",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
        domicile_country="US",
    )
    db.add(company)
    db.flush()
    for day, rate in (
        (date(2025, 1, 10), "1.05"),
        (date(2025, 6, 15), "1.10"),
        (date(2025, 9, 10), "1.10"),
    ):
        db.add(FXRate(base_currency="EUR", quote_currency="USD", rate=Decimal(rate), rate_date=day, source="test"))
    db.add_all([
        Transaction(
            company_id=company.id,
            trade_date=date(2025, 1, 10),
            action="buy",
            quantity=Decimal("10"),
            price=Decimal("100"),
            fees=Decimal("0"),
            currency="USD",
        ),
        Transaction(
            company_id=company.id,
            trade_date=date(2025, 6, 15),
            action="sell",
            quantity=Decimal("5"),
            price=Decimal("140"),
            fees=Decimal("0"),
            currency="USD",
        ),
        Transaction(
            company_id=company.id,
            trade_date=date(2025, 9, 10),
            action="dividend",
            quantity=Decimal("1"),
            price=Decimal("110"),
            fees=Decimal("0"),
            currency="USD",
        ),
        Transaction(
            company_id=company.id,
            trade_date=date(2025, 9, 10),
            action="withholding",
            quantity=Decimal("1"),
            price=Decimal("16.5"),
            fees=Decimal("0"),
            currency="USD",
        ),
    ])
    db.commit()


def test_build_advisor_pack_2025_includes_verified_casillas_fifo_dividends_and_720(db):
    _seed_2025_portfolio(db)
    pack = build_advisor_pack(db, 2025)
    assert pack["available"] is True
    assert pack["fiscal_year"] == 2025
    assert pack["filename"] == "pack-asesor-2025.csv"
    assert pack["casillas_verified"] is True
    assert "orden-hac-277-2026-renta-2025" in (pack["casillas_basis"] or "")
    csv_text = pack["content"]
    assert csv_text.startswith("\ufeffSECCION;")
    assert "CASILLAS_MODELO_100;0328_transmision_global;770.0;" in csv_text
    assert "CASILLAS_MODELO_100;0029_dividendos_integros;121.0;" in csv_text
    assert "VENTAS_FIFO;AAPL;USD;1;700.0;500.0;200.0;" in csv_text
    assert "DIVIDENDOS;AAPL;USD;110.0;121.0;16.5;18.15;" in csv_text
    assert "DOBLE_IMPOSICION_ART_80;US;" in csv_text
    assert "MODELO_720;valores;" in csv_text


def test_build_advisor_csv_unverified_year_2026_never_invents_casillas(db):
    _seed_2025_portfolio(db)
    pack = build_advisor_pack(db, 2026)
    assert pack["casillas_verified"] is False
    assert pack["casillas_basis"] is None
    csv_text = pack["content"]
    assert "CASILLAS_MODELO_100;NO_DISPONIBLE;" in csv_text
    assert "0328_transmision_global" not in csv_text


def test_build_advisor_csv_neutralizes_formulas_and_keeps_negative_numbers():
    csv_text = build_advisor_csv(
        {
            "summary": {
                "base_currency": "EUR",
                "total_dividends_base": -12.5,
                "total_realized_gain_base": None,
                "method": "fifo",
            },
            "filing": {"available": True, "casillas": {"available": False, "unavailable_reason": "@bad"}},
            "realized": [{"ticker": "=CMD|'/C calc'!A0", "currency": "EUR", "gain_base": -45.25}],
            "dividends": [{"ticker": "+EVIL", "currency": "EUR", "dividends_native": 10}],
        },
        None,
        2026,
    )
    assert "'=CMD" in csv_text
    assert "'+EVIL" in csv_text
    assert "'@bad" in csv_text
    assert ";-12.5\n" in csv_text
    assert "gp_base_eur=-45.25;" in csv_text
    assert ";N/D" in csv_text


def test_tax_advisor_pack_route_returns_read_only_csv_pack(db):
    _seed_2025_portfolio(db)

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    try:
        prefix_routes = {route.path for route in taxes_router.routes}
        assert "/report/{fiscal_year}/advisor-pack" in prefix_routes
        client = TestClient(app)
        resp = client.get("/api/taxes/report/2025/advisor-pack")
        assert resp.status_code == 200
        body = resp.json()
        assert body["filename"] == "pack-asesor-2025.csv"
        assert body["casillas_verified"] is True
        assert "CASILLAS_MODELO_100;0328_transmision_global;" in body["content"]
    finally:
        app.dependency_overrides.clear()
