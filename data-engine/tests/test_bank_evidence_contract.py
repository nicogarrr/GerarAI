"""Cobertura anual de bancos: contrato común de la ficha y el informe."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import companies
from app.core.database import get_db
from app.models import Company, FinancialFact, Tenant, ThesisVersion
from app.models.entities import Base
from app.services.thesis_completeness import (
    completeness_lines,
    evaluate_thesis_completeness,
)

CORE = {
    "cet1_ratio": "0.13",
    "nonperforming_loan_ratio": "0.02",
    "return_on_tangible_equity": "0.12",
    "net_interest_margin": "0.04",
    "efficiency_ratio": "0.55",
    "tangible_book_value": "800",
}


@pytest.fixture
def bank():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    app = FastAPI()
    app.include_router(companies.router, prefix="/api/companies")
    with Session(engine) as db, TestClient(app) as client:
        db.add(Tenant(id=1, external_id="tenant-bank"))
        db.info["tenant_id"] = 1
        company = Company(
            ticker="ZZBANK",
            name="Synthetic Bank",
            exchange="BME",
            currency="EUR",
            company_type="bank",
            valuation_model="bank",
            industry="Banks - Diversified",
        )
        db.add(company)
        db.flush()
        thesis = ThesisVersion(
            company_id=company.id,
            version=1,
            status="draft",
            rating="hold",
            thesis_markdown="",
            executive_summary="",
        )
        db.add(thesis)
        db.flush()
        app.dependency_overrides[get_db] = lambda: db

        def add(metric, number, **overrides):
            fields = dict(
                tenant_id=1,
                company_id=company.id,
                metric=metric,
                value=Decimal(number),
                unit="decimal" if metric in CORE and metric != "tangible_book_value" else "EUR",
                period="FY2023",
                fiscal_year=2023,
                fiscal_quarter="FY",
                source_type="ESEF",
                is_reported=True,
            )
            db.add(FinancialFact(**(fields | overrides)))

        def read(*, at=None):
            if at is not None:
                thesis.created_at = at
            db.commit()
            response = client.get("/api/companies/ZZBANK/red-flags")
            assert response.status_code == 200
            payload = response.json()
            flags = payload["flags"]
            assert len({flag["key"] for flag in flags}) == len(flags)
            report = evaluate_thesis_completeness(db, company, thesis)
            block = next(b for b in report.blocks if b.key == "bank_sector_metrics")
            assert block.applicable
            return payload["sector_model"], {flag["key"]: flag for flag in flags}, report

        yield add, read
    engine.dispose()


@pytest.mark.parametrize(
    "override",
    [
        {"fiscal_quarter": "Q1", "period": "Q12023"},
        {"fiscal_quarter": None, "period": "2023-09-30:Q3"},
        {"fiscal_quarter": None, "period": "Q42023"},
        {"fiscal_year": None},
        {"period": "2023-02-29:FY"},
        {"period": "9999-12-31:FY"},
        {"period": "TTM2023"},
        {"period": "2023H1"},
        {"source_type": "  "},
        {"fiscal_year": 9999, "period": "FY9999"},
        {"filed": datetime.now(UTC).date() + timedelta(days=2)},
        {"source_type": "manual"},
        {"source_type": " Seed "},
        {"source_type": "test"},
        {"is_reported": False},
        {"value": Decimal("Infinity")},
    ],
)
def test_unusable_cet1_cannot_complete_the_bank_report(bank, override):
    add, read = bank
    for metric, value in CORE.items():
        add(metric, value, **(override if metric == "cet1_ratio" else {}))
    model, flags, report = read()
    assert model["complete"] is False
    assert model["missing_core_metrics"] == ["ratio CET1"]
    assert flags["cet1_ratio"]["status"] == "sin_datos"
    assert report.to_metadata()["blocks"]["bank_sector_metrics"] == "missing"
    assert "CET1" in "\n".join(completeness_lines(report))
    assert "CET1" in "\n".join(completeness_lines(report, en=True))


def test_latest_usable_annual_fact_survives_future_restatement(bank):
    add, read = bank
    today = datetime.now(UTC).date()
    for metric, value in CORE.items():
        add(metric, value, filed=today)
    add("cet1_ratio", "0.03", filed=today + timedelta(days=2))
    add("cet1_ratio", "0.04", fiscal_year=2024, fiscal_quarter="Q2", period="Q22024")
    model, flags, report = read()
    assert model["complete"] is True
    assert flags["cet1_ratio"]["value"] == pytest.approx(0.13)
    assert flags["cet1_ratio"]["status"] == "ok"
    assert report.to_metadata()["blocks"]["bank_sector_metrics"] == "present"


@pytest.mark.parametrize("revenue", ["1000", "0"])
def test_proxies_never_hide_missing_reported_core_metrics(bank, revenue):
    add, read = bank
    for metric, value in CORE.items():
        if metric not in {"return_on_tangible_equity", "efficiency_ratio"}:
            add(metric, value)
    add("net_income", "100")
    add("total_equity", "800")
    add("sga_expense", "500")
    add("revenue", revenue)
    model, flags, report = read()
    assert model["missing_core_metrics"] == ["ROTE", "ratio de eficiencia"]
    assert not model["complete"]
    assert "ROE" in flags["return_on_tangible_equity"]["label"]
    assert flags["return_on_tangible_equity"]["value"] == pytest.approx(0.125)
    assert flags["efficiency_ratio"]["status"] == ("ok" if revenue == "1000" else "sin_datos")
    assert report.to_metadata()["blocks"]["bank_sector_metrics"] == "missing"
    assert "efficiency ratio" in "\n".join(completeness_lines(report, en=True))


@pytest.mark.parametrize(
    ("metric", "value", "unit", "expected", "status"),
    [
        ("nonperforming_loan_ratio", "0.8", "%", 0.008, "ok"),
        ("net_interest_margin", "1.5", "pct", 0.015, "ok"),
        ("cet1_ratio", "1", "percent", 0.01, "alerta"),
        ("efficiency_ratio", "1.6", "decimal", 1.6, "alerta"),
        ("nonperforming_loan_ratio", "3.2", "EUR", 0.032, "ok"),
        ("cet1_ratio", "0.13", "decimal", 0.13, "ok"),
    ],
)
def test_declared_units_take_precedence_over_legacy_scale_guess(bank, metric, value, unit, expected, status):
    add, read = bank
    add(metric, value, unit=unit)
    _, flags, _ = read()
    assert flags[metric]["value"] == pytest.approx(expected)
    assert flags[metric]["status"] == status


@pytest.mark.parametrize("filed", [None, datetime(2025, 1, 1, tzinfo=UTC).date()])
def test_more_recent_cet1_does_not_close_a_historical_memo(bank, filed):
    add, read = bank
    at = datetime(2024, 12, 31, 12, tzinfo=UTC)
    for metric, value in CORE.items():
        add(metric, value, filed=filed if metric == "cet1_ratio" else at.date())
    model, flags, report = read(at=at)
    # La ficha actual sí muestra la cifra. La foto anterior a su publicación
    # (o a su ingesta si no hay fecha de publicación) debe seguir incompleta.
    assert model["complete"] is True
    assert flags["cet1_ratio"]["value"] == pytest.approx(0.13)
    assert report.to_metadata()["blocks"]["bank_sector_metrics"] == "missing"
    assert "missing: CET1 ratio" in "\n".join(completeness_lines(report, en=True))


def test_legacy_undated_annual_facts_still_work_when_known_at_the_cutoff(bank):
    add, read = bank
    at = datetime(2024, 12, 31, 12, tzinfo=UTC)
    for metric, value in CORE.items():
        add(metric, value, fiscal_quarter=None, period="2023-12-31:FY", created_at=at)
    model, _, report = read(at=at)
    assert model["complete"] is True
    assert report.to_metadata()["blocks"]["bank_sector_metrics"] == "present"
