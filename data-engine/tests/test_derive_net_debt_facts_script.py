"""scripts/derive_net_debt_facts.py: deuda neta derivada, idempotencia y bordes."""

from __future__ import annotations

import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, FinancialFact, Tenant
from app.models.entities import Base

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "derive_net_debt_facts.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("derive_net_debt_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def explicit_scope_only():
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)


def _company(db, ticker="TEST", industry="Software"):
    company = Company(
        ticker=ticker,
        name=f"{ticker} Inc",
        exchange="NYSE",
        currency="USD",
        sector="Technology",
        industry=industry,
        company_type="stock",
        valuation_model="dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _fact(db, company, metric, value, period="2026-09-30:Q3", filed=date(2026, 10, 30)):
    db.add(
        FinancialFact(
            company_id=company.id,
            tenant_id=2,
            metric=metric,
            value=Decimal(str(value)),
            unit="USD",
            period=period,
            fiscal_quarter="Q3",
            source_type="SEC",
            is_reported=True,
            is_adjusted=False,
            confidence=Decimal("0.9"),
            filed=filed,
        )
    )


@pytest.fixture
def world(script, explicit_scope_only):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        setup.add(Tenant(id=2, external_id="t2", name="t2"))
        company = _company(setup)
        _fact(setup, company, "total_debt", 500)
        _fact(setup, company, "cash_and_equivalents", 100)
        setup.commit()
        company_id = company.id
    yield script, engine, company_id
    engine.dispose()


def test_derives_net_debt(world):
    script, engine, company_id = world
    with Session(engine) as db:
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        result = script.derive_company(db, company, 2)
        db.commit()
    assert result["status"] == "derived"
    assert result["net_debt"] == pytest.approx(400.0)
    with Session(engine) as db:
        row = db.scalar(select(FinancialFact).where(FinancialFact.metric == "net_debt"))
    assert row is not None and float(row.value) == pytest.approx(400.0)
    assert row.is_reported is False
    assert row.source_type.startswith("DERIVED:net_debt")


def test_idempotent_and_skips_bank(world):
    script, engine, company_id = world
    with Session(engine) as db:
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        script.derive_company(db, company, 2)
        db.commit()
        script.derive_company(db, company, 2)
        db.commit()
        rows = db.scalars(select(FinancialFact).where(FinancialFact.metric == "net_debt")).all()
    assert len(rows) == 1
    with Session(engine) as db:
        db.info["tenant_id"] = 2
        bank = _company(db, ticker="BANK", industry="Banking")
        _fact(db, bank, "total_debt", 100)
        _fact(db, bank, "cash_and_equivalents", 10)
        db.commit()
        result = script.derive_company(db, bank, 2)
    assert result["status"] == "skipped"
    assert "banco" in result["reason"]


def test_mixed_period_is_skipped(world):
    script, engine, company_id = world
    with Session(engine) as db:
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        for row in db.scalars(select(FinancialFact).where(FinancialFact.metric == "cash_and_equivalents")).all():
            row.period = "2025-12-31:FY"
            row.fiscal_quarter = "FY"
        db.commit()
        result = script.derive_company(db, company, 2)
    assert result["status"] == "skipped"
    assert "periodos distintos" in result["reason"]
