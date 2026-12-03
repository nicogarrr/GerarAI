"""scripts/backfill_company_isin.py: regla de país y dry-run.

La fuente ya está ingerida (instrument_references). Aquí se prueba que solo
se copia un ISIN cuando su prefijo coincide con el país de la bolsa, que los
ADR/ordinarias discordantes se descartan y que el dry-run no escribe.
"""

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

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "backfill_company_isin.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("backfill_company_isin_under_test", SCRIPT)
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
            ("AAT", "NEW YORK STOCK EXCHANGE, INC.", None, "US0240131047"),
            ("BBVA", "NEW YORK STOCK EXCHANGE, INC.", None, "ES0113211835"),
            ("BME", "BME", None, "ES0113211835"),
            ("UNK", "UNKNOWN", None, "US0000000001"),
            ("DONE", "NEW YORK STOCK EXCHANGE, INC.", "US0000000002", "US0000000002"),
            ("NREF", "NASDAQ NMS - GLOBAL MARKET", None, None),
            # Checksum inválido (AAT con el dígito de control cambiado):
            # país correcto, pero el ISIN no pasa Luhn.
            ("BADL", "NASDAQ NMS - GLOBAL MARKET", None, "US0240131048"),
        ]
        for ticker, exchange, isin, ref_isin in rows:
            company = Company(
                ticker=ticker,
                name=f"{ticker} Inc",
                exchange=exchange,
                currency="USD" if exchange.startswith(("NEW YORK", "NASDAQ")) else "EUR",
                sector="T",
                industry="T",
                company_type="stock",
                valuation_model="dcf",
                special_sources=[],
                special_risks=[],
                factor_tags=[],
                isin=isin,
            )
            setup.add(company)
            setup.add(
                InstrumentReference(
                    ticker_normalized=ticker,
                    isin=ref_isin,
                    name=f"{ticker} reference",
                    exchange="NYQ",
                    as_of=date(2026, 11, 30),
                    source="financedatabase",
                )
            )
        setup.commit()
    yield script, engine
    engine.dispose()


def test_listing_country_and_isin_country(script):
    assert script.listing_country("NASDAQ NMS - GLOBAL MARKET") == "US"
    assert script.listing_country("  bme ") == "ES"
    assert script.listing_country("UNKNOWN") is None
    assert script.isin_country("us0240131047") == "US"
    assert script.isin_country("US024013104") is None
    assert script.isin_country("1S0240131047") is None


def test_selects_only_country_matching_isin_and_skips_adr(world):
    script, engine = world
    with Session(engine) as db:
        candidates, skipped = script.select_candidates(db)
    assert [item["ticker"] for item in candidates] == ["AAT", "BME"]
    reasons = {item["ticker"]: item["reason"] for item in skipped}
    assert "posible ADR/ordinaria" in reasons["BBVA"]
    assert "bolsa sin país" in reasons["UNK"]
    assert "referencia sin ISIN" in reasons["NREF"]
    assert "dígito de control inválido" in reasons["BADL"]
    assert "DONE" not in reasons


def test_dry_run_does_not_write_and_confirm_fills_only_candidates(world):
    script, engine = world
    with Session(engine) as db:
        script.select_candidates(db)
        # dry-run: no se llama a apply_candidates; el estado sigue vacío.
        assert db.get(Company, 1).isin is None
    with Session(engine) as db:
        candidates, _ = script.select_candidates(db)
        changed = script.apply_candidates(db, candidates)
    assert changed == 2
    with Session(engine) as db:
        by_ticker = {c.ticker: c.isin for c in db.query(Company).all()}
    assert by_ticker["AAT"] == "US0240131047"
    assert by_ticker["BME"] == "ES0113211835"
    assert by_ticker["BBVA"] is None
    assert by_ticker["UNK"] is None
    assert by_ticker["NREF"] is None
    assert by_ticker["BADL"] is None
    assert by_ticker["DONE"] == "US0000000002"
