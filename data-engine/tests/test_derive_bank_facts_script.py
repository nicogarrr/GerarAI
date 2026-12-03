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
    assert "tb(eq-gw-intang)/tb_prev(eq-gw-intang)" in facts["book_value_growth"].source_type
    rote = facts["return_on_tangible_equity"]
    assert float(rote.value) == pytest.approx(200 / 800, abs=1e-6)
    # Q3 sin trimestres anteriores del mismo año: no se puede verificar YTD,
    # se anualiza x4 declarandolo.
    assert "ni_x4_sin_verificar_ytd" in rote.source_type
    assert "roe" not in facts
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


def _income(db, company_id, value, period, quarter, filed):
    db.add(
        FinancialFact(
            company_id=company_id,
            tenant_id=2,
            metric="net_income",
            value=Decimal(str(value)),
            unit="USD",
            period=period,
            fiscal_quarter=quarter,
            source_type="SEC",
            is_reported=True,
            is_adjusted=False,
            confidence=Decimal("0.9"),
            filed=filed,
        )
    )
    db.commit()


def _rote_row(engine, company_id, like="DERIVED_BANK%"):
    with Session(engine) as db:
        return db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company_id,
                FinancialFact.metric == "return_on_tangible_equity",
                FinancialFact.source_type.like(like),
            )
        ).all()


def test_reported_fact_blocks_any_derived_row(world):
    """Mata el mutante «quitar el chequeo reported_exists»: con hecho reportado
    del mismo periodo no se escribe NINGUNA fila derivada de esa metrica."""
    script, engine, company_id = world
    with Session(engine) as db:
        db.add(
            FinancialFact(
                company_id=company_id,
                tenant_id=2,
                metric="return_on_tangible_equity",
                value=Decimal("0.25"),
                unit="fraction",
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
        result = script.derive_company(db, company, 2)
        db.commit()
    assert result["derived"]["return_on_tangible_equity"] == "reported_exists"
    assert _rote_row(engine, company_id) == []


def test_non_positive_tangible_is_skipped(world):
    """Mata el mutante «quitar tangible<=0»: goodwill por encima del patrimonio."""
    script, engine, company_id = world
    with Session(engine) as db:
        for row in db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company_id,
                FinancialFact.metric == "goodwill",
                FinancialFact.period == "2026-09-30:Q3",
            )
        ).all():
            # tangible = 1000 - 950 - 50 = 0 exactamente: mata tambien el
            # mutante «< 0» que deja pasar el cero.
            row.value = Decimal("950")
        db.commit()
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        result = script.derive_company(db, company, 2)
        db.commit()
    assert result["status"] == "skipped"
    assert "tangible book no positivo" in result["reason"]
    assert _rote_row(engine, company_id) == []


def test_goodwill_from_other_period_is_skipped(world):
    """Mata el mutante «quitar el chequeo de periodo del goodwill»."""
    script, engine, company_id = world
    with Session(engine) as db:
        for row in db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company_id,
                FinancialFact.metric == "goodwill",
                FinancialFact.period == "2026-09-30:Q3",
            )
        ).all():
            row.period = "2026-06-30:Q2"
            row.fiscal_quarter = "Q2"
        db.commit()
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        result = script.derive_company(db, company, 2)
        db.commit()
    assert result["status"] == "skipped"
    assert result["reason"] == "goodwill de otro periodo"


def test_derived_facts_are_tenant_scoped(world):
    """Mata el mutante «quitar tenant_id del upsert»: dos tenants derivan filas
    separadas y un reportado del tenant 3 no bloquea al tenant 2."""
    script, engine, company_id = world
    with Session(engine) as db:
        db.add(Tenant(id=3, external_id="t3", name="t3"))
        db.add(
            FinancialFact(
                company_id=company_id,
                tenant_id=3,
                metric="return_on_tangible_equity",
                value=Decimal("0.31"),
                unit="fraction",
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
        company = db.get(Company, company_id)
        out2 = script.derive_company(db, company, 2)
        out3 = script.derive_company(db, company, 3)
        db.commit()
    assert out2["derived"]["return_on_tangible_equity"] in {"inserted", "updated"}
    assert out3["derived"]["return_on_tangible_equity"] == "reported_exists"
    rows = _rote_row(engine, company_id)
    assert {row.tenant_id for row in rows} == {2}


def test_mixed_bases_skip_growth_and_rote_uses_current_tangible(world):
    """Auditor 1: intangibles solo en el año actual -> growth fuera y la media
    del ROTE no arrastra el tangible del año anterior."""
    script, engine, company_id = world
    with Session(engine) as db:
        for row in db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company_id,
                FinancialFact.metric == "intangible_assets",
                FinancialFact.period == "2025-09-30:Q3",
            )
        ).all():
            row.metric = "other"
        db.commit()
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        result = script.derive_company(db, company, 2)
        db.commit()
    assert "bases mezcladas" in result["skipped_book_value_growth"]
    assert "book_value_growth" not in result["derived"]
    (rote,) = _rote_row(engine, company_id)
    assert float(rote.value) == pytest.approx(200 / 850, abs=1e-6)
    assert rote.source_type.endswith("/tb")


def test_ytd_income_is_deaccumulated_before_annualizing(world):
    """Q1=10, Q2=21, Q3=33 acumulan (firma YTD): el trimestre suelto es 12."""
    script, engine, company_id = world
    with Session(engine) as db:
        _income(db, company_id, 10, "2026-03-31:Q1", "Q1", date(2026, 4, 30))
        _income(db, company_id, 21, "2026-06-30:Q2", "Q2", date(2026, 7, 30))
        for row in db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company_id,
                FinancialFact.metric == "net_income",
                FinancialFact.period == "2026-09-30:Q3",
            )
        ).all():
            row.value = Decimal("33")
        db.commit()
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        result = script.derive_company(db, company, 2)
        db.commit()
    (rote,) = _rote_row(engine, company_id)
    assert float(rote.value) == pytest.approx(48 / 800, abs=1e-6)
    assert "ni_q=(ytd3-ytd2)x4" in rote.source_type


def test_standalone_quarters_annualize_x4(world):
    """Q1=50, Q2=20, Q3=50 no acumulan: trimestres sueltos, x4 declarado."""
    script, engine, company_id = world
    with Session(engine) as db:
        _income(db, company_id, 50, "2026-03-31:Q1", "Q1", date(2026, 4, 30))
        _income(db, company_id, 20, "2026-06-30:Q2", "Q2", date(2026, 7, 30))
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        result = script.derive_company(db, company, 2)
        db.commit()
    (rote,) = _rote_row(engine, company_id)
    assert float(rote.value) == pytest.approx(200 / 800, abs=1e-6)
    assert ":rote=ni_x4/avg_tb" in rote.source_type


def test_annual_and_q1_income_formulas(script):
    """Anual -> ni; Q1 -> ni_x4; Q2 sin año parseable -> x4 sin verificar."""
    from types import SimpleNamespace

    annual = SimpleNamespace(fiscal_quarter=None, value=Decimal("80"), period="2025", fiscal_year=2025)
    assert script._annualized_income(None, 1, annual) == (80.0, "ni")
    q1 = SimpleNamespace(fiscal_quarter="Q1", value=Decimal("10"), period="2026-03-31:Q1", fiscal_year=None)
    assert script._annualized_income(None, 1, q1) == (40.0, "ni_x4")
    q2 = SimpleNamespace(fiscal_quarter="Q2", value=Decimal("20"), period="unknown", fiscal_year=None)
    assert script._annualized_income(None, 1, q2) == (80.0, "ni_x4_sin_verificar_ytd")
