"""scripts/backfill_company_exchange.py: mapeo de bolsa y nombre compatible."""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company
from app.models.entities import Base, InstrumentReference

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "backfill_company_exchange.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("backfill_company_exchange_under_test", SCRIPT)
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
        rows = [
            ("AAT", "American Assets Trust Inc", "UNKNOWN", "American Assets Trust, Inc.", "NYQ"),
            ("BAD", "Bad Corp", "UNKNOWN", "Unrelated Holdings Ltd", "NYQ"),
            ("NOCODE", "No Code Inc", "UNKNOWN", "No Code Inc", "ZZZ"),
            ("DONE", "Done Corp", "NEW YORK STOCK EXCHANGE, INC.", "Done Corp", "NYQ"),
            ("OTC", "Over The Counter Inc", "", "Over The Counter Inc", "PNK"),
        ]
        for ticker, name, exchange, ref_name, ref_exchange in rows:
            company = Company(
                ticker=ticker,
                name=name,
                exchange=exchange,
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
            setup.add(
                InstrumentReference(
                    ticker_normalized=ticker,
                    name=ref_name,
                    exchange=ref_exchange,
                    isin="US0000000001" if ref_exchange in {"NYQ", "PNK"} else None,
                    as_of=date(2026, 11, 30),
                    source="financedatabase",
                )
            )
        setup.commit()
    yield script, engine
    engine.dispose()


def test_maps_only_known_codes_with_compatible_name(world):
    script, engine = world
    with Session(engine) as db:
        candidates, skipped = script.select_candidates(db)
    assert [item["ticker"] for item in candidates] == ["AAT", "OTC"]
    reasons = {item["ticker"]: item["reason"] for item in skipped}
    assert "razón social" in reasons["BAD"]
    assert "sin mapeo" in reasons["NOCODE"]


def test_dry_run_does_not_write_and_confirm_fills(world):
    script, engine = world
    with Session(engine) as db:
        script.select_candidates(db)
        assert db.query(Company).filter(Company.ticker == "AAT").one().exchange == "UNKNOWN"
    with Session(engine) as db:
        candidates, _ = script.select_candidates(db)
        assert script.apply_candidates(db, candidates) == 2
    with Session(engine) as db:
        by_ticker = {company.ticker: company.exchange for company in db.query(Company).all()}
    assert by_ticker["AAT"] == "NEW YORK STOCK EXCHANGE, INC."
    assert by_ticker["OTC"] == "OTC PINK"
    assert by_ticker["BAD"] == "UNKNOWN"
    assert by_ticker["DONE"] == "NEW YORK STOCK EXCHANGE, INC."
