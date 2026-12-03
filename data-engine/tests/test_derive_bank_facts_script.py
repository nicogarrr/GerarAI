"""scripts/derive_bank_facts.py: derivados de banco, idempotencia y no pisar datos.

Se prueba con SQLite y hechos sintéticos: tangible book = patrimonio − goodwill
− intangibles, crecimiento contra el mismo trimestre del año anterior y ROE
anualizado si el beneficio es trimestral.
"""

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

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "derive_bank_facts.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("derive_bank_facts_under_test", SCRIPT)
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
        company = Company(
            ticker="BANK",
            name="Bank Test",
            exchange="NYSE",
            currency="USD",
            sector="Financials",
            industry="Banking",
            company_type="research_candidate",
            valuation_model="unassigned",
            special_sources=[],
            special_risks=[],
            factor_tags=[],
        )
        setup.add(company)
        setup.flush()
        rows = [
            ("total_equity", 1000, "2026-09-30:Q3", None, "Q3", date(2026, 10, 30)),
            ("goodwill", 100, "2026-09-30:Q3", None, "Q3", date(2026, 10, 30)),
            ("intangible_assets", 50, "2026-09-30:Q3", None, "Q3", date(2026, 10, 30)),
            ("shares_diluted", 100, "2026-09-30:Q3", None, "Q3", date(2026, 10, 30)),
            ("net_income", 50, "2026-09-30:Q3", None, "Q3", date(2026, 10, 30)),
            ("total_equity", 900, "2025-09-30:Q3", None, "Q3", date(2025, 10, 30)),
            ("goodwill", 100, "2025-09-30:Q3", None, "Q3", date(2025, 10, 30)),
            ("intangible_assets", 50, "2025-09-30:Q3", None, "Q3", date(2025, 10, 30)),
        ]
        for metric, value, period, fy, fq, filed in rows:
            setup.add(
                FinancialFact(
                    company_id=company.id,
                    tenant_id=2,
                    metric=metric,
                    value=Decimal(str(value)),
                    unit="USD" if metric != "shares_diluted" else "shares",
                    period=period,
                    fiscal_year=fy,
                    fiscal_quarter=fq,
                    source_type="SEC",
                    is_reported=True,
                    is_adjusted=False,
                    confidence=Decimal("0.9"),
                    filed=filed,
                )
            )
        setup.commit()
        company_id = company.id
    yield script, engine, company_id
    engine.dispose()


def test_derives_tangible_growth_and_annualized_roe(world):
    script, engine, company_id = world
    with Session(engine) as db:
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        result = script.derive_company(db, company, 2)
        db.commit()
    assert result["status"] == "derived"
    with Session(engine) as db:
        facts = {
            row.metric: row
            for row in db.scalars(
                select(FinancialFact).where(
                    FinancialFact.company_id == company_id,
                    FinancialFact.source_type.like("DERIVED_BANK%"),
                )
            ).all()
        }
    assert float(facts["tangible_book_value"].value) == pytest.approx(850.0)
    assert float(facts["book_value_growth"].value) == pytest.approx(850 / 750 - 1, abs=1e-6)
    assert float(facts["roe"].value) == pytest.approx(200 / 800, abs=1e-6)
    assert all(fact.is_reported is False for fact in facts.values())
    assert "eq-gw-intang" in facts["tangible_book_value"].source_type


def test_is_idempotent_and_does_not_overwrite_reported(world):
    script, engine, company_id = world
    with Session(engine) as db:
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        script.derive_company(db, company, 2)
        db.commit()
    with Session(engine) as db:
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        script.derive_company(db, company, 2)
        db.commit()
        derived = db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company_id,
                FinancialFact.source_type.like("DERIVED_BANK%"),
            )
        ).all()
    assert len(derived) == 3

    # Un hecho reportado del mismo periodo manda: no se crea el derivado.
    with Session(engine) as db:
        db.add(
            FinancialFact(
                company_id=company_id,
                tenant_id=2,
                metric="tangible_book_value",
                value=Decimal("999"),
                unit="USD",
                period="2026-09-30:Q3",
                fiscal_quarter="Q3",
                source_type="SEC",
                is_reported=True,
                is_adjusted=False,
                confidence=Decimal("0.9"),
                filed=date(2026, 10, 30),
            )
        )
        db.commit()
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        before = db.scalar(
            select(FinancialFact).where(
                FinancialFact.company_id == company_id,
                FinancialFact.metric == "tangible_book_value",
                FinancialFact.is_reported.is_(True),
            )
        )
        script.derive_company(db, company, 2)
        db.commit()
        after = db.scalar(
            select(FinancialFact).where(
                FinancialFact.company_id == company_id,
                FinancialFact.metric == "tangible_book_value",
                FinancialFact.is_reported.is_(True),
            )
        )
    assert before is not None and after is not None
    assert float(after.value) == pytest.approx(999.0)


def test_missing_goodwill_is_declared(world):
    script, engine, company_id = world
    with Session(engine) as db:
        db.info["tenant_id"] = 2
        for row in db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company_id,
                FinancialFact.metric == "goodwill",
            )
        ).all():
            row.metric = "other"
        db.commit()
        company = db.get(Company, company_id)
        result = script.derive_company(db, company, 2)
    assert result["status"] == "skipped"
    assert "goodwill" in result["reason"]
