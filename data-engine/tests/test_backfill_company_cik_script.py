"""scripts/backfill_company_cik.py: índice SEC inyectado, sin red.

Se prueba la selección con identidad (ticker exacto/normalizado + nombre
compatible), el descarte de homónimos, el dry-run y la escritura.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company
from app.models.entities import Base
from app.services.sec_ticker import CikIndex

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "backfill_company_cik.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("backfill_company_cik_under_test", SCRIPT)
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
        for ticker, name, cik in (
            ("AAPL", "Apple Inc", None),
            ("BRK.B", "Berkshire Hathaway Inc", None),
            ("BAD", "Bad Company", None),
            ("DONE", "Done Corp", "0000000001"),
        ):
            setup.add(
                Company(
                    ticker=ticker,
                    name=name,
                    exchange="NASDAQ",
                    currency="USD",
                    sector="T",
                    industry="T",
                    company_type="stock",
                    valuation_model="dcf",
                    special_sources=[],
                    special_risks=[],
                    factor_tags=[],
                    cik=cik,
                )
            )
        setup.commit()
    yield script, engine
    engine.dispose()


def _index() -> CikIndex:
    return CikIndex(
        [
            ("AAPL", "320193", "Apple Inc"),
            ("BRK-B", "1067983", "Berkshire Hathaway Inc"),
            ("BAD", "1", "Unrelated Holdings Corp"),
        ]
    )


def test_selects_exact_and_normalized_ticker_with_name_match(world):
    script, engine = world
    with Session(engine) as db:
        candidates, skipped = script.select_candidates(db, _index())
    by_ticker = {item["ticker"]: item for item in candidates}
    assert by_ticker["AAPL"]["cik"] == "0000320193"
    assert by_ticker["BRK.B"]["cik"] == "0001067983"
    assert "BAD" not in by_ticker
    assert [item["ticker"] for item in skipped] == ["BAD"]
    assert "DONE" not in by_ticker


def test_dry_run_does_not_write_and_confirm_fills(world):
    script, engine = world
    with Session(engine) as db:
        script.select_candidates(db, _index())
        assert db.get(Company, 1).cik is None
    with Session(engine) as db:
        candidates, _ = script.select_candidates(db, _index())
        assert script.apply_candidates(db, candidates) == 2
    with Session(engine) as db:
        by_ticker = {company.ticker: company.cik for company in db.query(Company).all()}
    assert by_ticker["AAPL"] == "0000320193"
    assert by_ticker["BRK.B"] == "0001067983"
    assert by_ticker["BAD"] is None
    assert by_ticker["DONE"] == "0000000001"
