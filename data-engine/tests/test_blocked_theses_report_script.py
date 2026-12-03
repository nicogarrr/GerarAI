"""scripts/blocked_theses_report.py: clasificación de blockers y última versión.

Se prueba con SQLite y dobles simples. El objetivo es que la causa y la acción
no se inventen: salen del `valuation_basis` o se declaran como desconocidas.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, Tenant, ThesisVersion
from app.models.entities import Base

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "blocked_theses_report.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("blocked_theses_report_under_test", SCRIPT)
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
        setup.add(Tenant(id=3, external_id="t3", name="t3"))
        companies = {}
        for ticker in ("BANK", "FCF", "AUDIT", "DONE", "CONS", "UNK"):
            company = Company(
                ticker=ticker,
                name=f"{ticker} Inc",
                exchange="NASDAQ",
                currency="USD",
                sector="T",
                industry="T",
                company_type="stock",
                valuation_model="dcf",
                special_sources=[],
                special_risks=[],
                factor_tags=[],
            )
            setup.add(company)
            setup.flush()
            companies[ticker] = company.id
        setup.commit()
        ids = dict(companies)
    yield script, engine, ids
    engine.dispose()


def _add(engine, ids, ticker, version, status, rating, basis, tenant_id=2):
    with Session(engine) as db:
        db.add(
            ThesisVersion(
                tenant_id=tenant_id,
                company_id=ids[ticker],
                version=version,
                status=status,
                rating=rating,
                thesis_markdown="# t",
                executive_summary="s",
                valuation_basis=basis,
            )
        )
        db.commit()


def test_classifies_bank_missing_input_and_uses_latest_version(world):
    script, engine, ids = world
    _add(
        engine,
        ids,
        "BANK",
        1,
        "draft",
        "blocked",
        {"valuation_status": "partial", "valuation_publishable": False},
    )
    _add(
        engine,
        ids,
        "BANK",
        2,
        "draft",
        "blocked",
        {
            "valuation_status": "insufficient_data",
            "valuation_publishable": False,
            "insufficient_signature": {
                "missing_inputs": ["tangible_book_value"],
                "reason": "bank needs tangible book",
            },
        },
    )
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    item = next(row for row in report["items"] if row["ticker"] == "BANK")
    assert item["version"] == 2
    assert "falta tangible_book_value" in item["causes"]
    assert any("derivar book/tangible book" in action for action in item["actions"])


def test_classifies_fcf_audit_consensus_and_unknown(world):
    script, engine, ids = world
    _add(
        engine,
        ids,
        "FCF",
        1,
        "insufficient_data",
        "insufficient_data",
        {"insufficient_signature": {"missing_inputs": ["normalized_fcf_or_fcf_margin"]}},
    )
    _add(engine, ids, "AUDIT", 1, "draft_failed_audit", "blocked", {})
    _add(engine, ids, "DONE", 1, "published", "attractive", {})
    _add(
        engine,
        ids,
        "CONS",
        1,
        "draft",
        "blocked",
        {"consensus_check": {"status": "revisar", "gap_pct": -0.436, "outside_target_range": True}},
    )
    _add(engine, ids, "UNK", 1, "draft", "neutral", {})
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    by_ticker = {row["ticker"]: row for row in report["items"]}
    assert set(by_ticker) == {"FCF", "AUDIT", "CONS", "UNK"}
    assert any("normalized_fcf_or_fcf_margin" in cause for cause in by_ticker["FCF"]["causes"])
    assert any("auditoría" in cause for cause in by_ticker["AUDIT"]["causes"])
    assert any("consenso fuera de rango" in cause for cause in by_ticker["CONS"]["causes"])
    assert by_ticker["UNK"]["causes"] == ["sin valoración persistida (generación incompleta)"]
    assert report["total"] == 4
    assert report["by_status"]["draft"] == 2


def test_ticker_and_limit_filters(world):
    script, engine, ids = world
    for ticker in ("BANK", "FCF", "AUDIT"):
        _add(engine, ids, ticker, 1, "draft", "blocked", {})
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2, tickers={"BANK", "FCF"})
        limited = script.build_report(db, tenant_id=2, limit=1)
    assert [row["ticker"] for row in report["items"]] == ["BANK", "FCF"]
    assert len(limited["items"]) == 1


def test_regenerated_and_published_company_is_not_reported_as_blocked(world):
    script, engine, ids = world
    _add(engine, ids, "BANK", 1, "draft", "blocked", {"valuation_status": "partial"})
    _add(engine, ids, "BANK", 2, "published", "attractive", {})
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    assert [row["ticker"] for row in report["items"]] == []
    assert report["total"] == 0


def test_latest_version_wins_in_both_directions(world):
    script, engine, ids = world
    _add(engine, ids, "FCF", 1, "published", "attractive", {})
    _add(engine, ids, "FCF", 2, "draft", "blocked", {})
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    assert [(row["ticker"], row["version"], row["status"]) for row in report["items"]] == [
        ("FCF", 2, "draft")
    ]


def test_status_filter_applies_after_picking_latest(world):
    script, engine, ids = world
    _add(engine, ids, "UNK", 1, "draft", "neutral", {})
    _add(engine, ids, "UNK", 2, "insufficient_data", "insufficient_data", {})
    with Session(engine) as db:
        only_draft = script.build_report(db, tenant_id=2, statuses=("draft",))
        only_insufficient = script.build_report(db, tenant_id=2, statuses=("insufficient_data",))
    assert only_draft["items"] == []
    assert [row["version"] for row in only_insufficient["items"]] == [2]


def test_other_tenant_versions_never_leak_into_report(world):
    script, engine, ids = world
    _add(engine, ids, "BANK", 1, "draft", "blocked", {}, tenant_id=2)
    # El tenant 3 tiene una v2 publicada de la misma empresa: no debe tapar la v1 del tenant 2.
    _add(engine, ids, "BANK", 2, "published", "attractive", {}, tenant_id=3)
    _add(engine, ids, "FCF", 5, "draft", "blocked", {}, tenant_id=3)
    with Session(engine) as db:
        report2 = script.build_report(db, tenant_id=2)
        report3 = script.build_report(db, tenant_id=3)
    assert [(row["ticker"], row["version"]) for row in report2["items"]] == [("BANK", 1)]
    assert [(row["ticker"], row["version"]) for row in report3["items"]] == [("FCF", 5)]
