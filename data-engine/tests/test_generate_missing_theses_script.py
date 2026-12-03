"""scripts/generate_missing_theses.py: selección por capitalización y aprobación.

La generación real (ThesisService.generate) y la puerta de publicación ya
tienen sus tests. Aquí se prueba lo que decide el script: a quién selecciona,
en qué orden, y cuándo aprueba lo generado.
"""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, FinancialFact, Tenant, ThesisVersion
from app.models.entities import Base

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "generate_missing_theses.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("generate_missing_theses_under_test", SCRIPT)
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
        tenant = Tenant(external_id="t1", name="t1")
        setup.add(tenant)
        setup.flush()
        companies = {}
        for ticker in ("BIG", "MID", "SMALL", "DONE", "FINAL", "NOCAP"):
            company = Company(
                ticker=ticker,
                name=ticker,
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
            if ticker == "NOCAP":
                continue
            setup.add(
                FinancialFact(
                    company_id=company.id,
                    metric="market_cap",
                    value={"BIG": 900e9, "MID": 200e9, "SMALL": 10e9, "DONE": 800e9, "FINAL": 700e9}[ticker],
                    unit="USD",
                    period="2026-09-30",
                    source_type="SEC",
                    is_reported=True,
                    is_adjusted=False,
                    confidence=0.9,
                    filed=date(2026, 10, 1),
                )
            )
        setup.add_all(
            [
                ThesisVersion(
                    company_id=companies["DONE"],
                    tenant_id=tenant.id,
                    version=1,
                    status="published",
                    thesis_markdown="# t",
                    executive_summary="s",
                ),
                ThesisVersion(
                    company_id=companies["FINAL"],
                    tenant_id=tenant.id,
                    version=1,
                    status="final",
                    thesis_markdown="# t",
                    executive_summary="s",
                ),
            ]
        )
        setup.commit()
        tenant_id = tenant.id
    yield script, engine, tenant_id
    engine.dispose()


def test_select_targets_orders_by_market_cap_and_excludes_decided(world):
    script, engine, tenant_id = world
    with Session(engine) as db:
        db.info["tenant_id"] = tenant_id
        targets = script.select_targets(db, tenant_id, top=10)
    assert [t["ticker"] for t in targets] == ["BIG", "MID", "SMALL"]
    assert targets[0]["market_cap_b"] == 900.0


def test_select_targets_ticker_filter_and_min_market_cap(world):
    script, engine, tenant_id = world
    with Session(engine) as db:
        db.info["tenant_id"] = tenant_id
        by_ticker = script.select_targets(db, tenant_id, top=10, tickers={"MID", "SMALL"})
        by_cap = script.select_targets(db, tenant_id, top=10, min_market_cap_b=100)
    assert [t["ticker"] for t in by_ticker] == ["MID", "SMALL"]
    assert [t["ticker"] for t in by_cap] == ["BIG", "MID"]


def test_select_targets_explicit_ticker_without_market_cap(world):
    """Una bloqueada sin market_cap se puede regenerar si se pide por ticker."""
    script, engine, tenant_id = world
    with Session(engine) as db:
        db.info["tenant_id"] = tenant_id
        general = script.select_targets(db, tenant_id, top=10)
        explicit = script.select_targets(db, tenant_id, top=10, tickers={"NOCAP"})
    assert "NOCAP" not in [t["ticker"] for t in general]
    assert [t["ticker"] for t in explicit] == ["NOCAP"]
    assert explicit[0]["market_cap_b"] is None


def test_generate_targets_approves_only_final_within_margin(script, monkeypatch):
    calls: list[tuple[int, str, str]] = []
    theses = {
        "OK": SimpleNamespace(
            id=1, version=1, status="final", rating="attractive", margin_of_safety=0.2
        ),
        "FAR": SimpleNamespace(
            id=2, version=1, status="final", rating="expensive", margin_of_safety=-3.5
        ),
        "DRAFT": SimpleNamespace(
            id=3, version=1, status="insufficient_data", rating="insufficient_data", margin_of_safety=None
        ),
    }

    class FakeService:
        def generate(self, db, ticker, *, force_new_version=False):
            return theses[ticker]

    monkeypatch.setattr(script, "ThesisService", lambda: FakeService())

    def fake_apply(db, thesis_id, decision, *, via):
        calls.append((thesis_id, decision, via))

    monkeypatch.setattr(script, "apply_approval_decision", fake_apply)
    db = SimpleNamespace(rollback=lambda: None)
    result = script.generate_targets(
        db,
        [{"ticker": "OK"}, {"ticker": "FAR"}, {"ticker": "DRAFT"}],
        approve=True,
        max_abs_margin=1.0,
    )
    assert result["approved"] == ["OK"]
    assert calls == [(1, script.DECISION_APPROVE, "coverage-cli")]
    assert [row["ticker"] for row in result["generated"]] == ["OK", "FAR", "DRAFT"]
    assert result["failed"] == []


def test_generate_targets_records_failure_and_keeps_going(script, monkeypatch):
    class FakeService:
        def generate(self, db, ticker, *, force_new_version=False):
            if ticker == "BAD":
                raise RuntimeError("boom")
            return SimpleNamespace(
                id=9, version=1, status="draft", rating="neutral", margin_of_safety=None
            )

    monkeypatch.setattr(script, "ThesisService", lambda: FakeService())
    db = SimpleNamespace(rollback=lambda: None)
    result = script.generate_targets(db, [{"ticker": "BAD"}, {"ticker": "GOOD"}], approve=False)
    assert [row["ticker"] for row in result["generated"]] == ["GOOD"]
    assert result["failed"] == [{"ticker": "BAD", "error": "RuntimeError: boom"}]


def test_generate_targets_forwards_force_new_version(script, monkeypatch):
    calls: list[tuple[str, bool]] = []

    class FakeService:
        def generate(self, db, ticker, *, force_new_version=False):
            calls.append((ticker, force_new_version))
            return SimpleNamespace(
                id=7, version=2, status="insufficient_data",
                rating="insufficient_data", margin_of_safety=None,
            )

    monkeypatch.setattr(script, "ThesisService", lambda: FakeService())
    db = SimpleNamespace(rollback=lambda: None)
    script.generate_targets(
        db, [{"ticker": "APA"}], approve=False, force_new_version=True
    )
    assert calls == [("APA", True)]
