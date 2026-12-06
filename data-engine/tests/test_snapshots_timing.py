"""Server-Timing y log por lote de GET /api/companies/snapshots (solo observabilidad)."""

import logging

import pytest
from fastapi import Response
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import companies as routes
from app.models.entities import Base, Company


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, ticker: str) -> None:
    db.add(Company(
        ticker=ticker, name=f"{ticker} Co", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    ))
    db.commit()


def test_batch_sets_server_timing_and_logs(db, caplog):
    _company(db, "AAA")
    response = Response()
    with caplog.at_level(logging.INFO, logger=routes.logger.name):
        out = routes.company_snapshots_batch(tickers="AAA,ZZZ", db=db, response=response)
    header = response.headers["Server-Timing"]
    assert header.startswith("resolve;dur=") and ", build;dur=" in header
    assert "snapshots batch: tickers=2 " in caplog.text
    assert list(out.snapshots) == ["AAA"] and out.missing == ["ZZZ"]


def test_batch_without_response_object_still_works(db):
    _company(db, "AAA")
    assert list(routes.company_snapshots_batch(tickers="AAA", db=db).snapshots) == ["AAA"]


def test_timing_helper_formats_exact_header():
    response = Response()
    routes._record_snapshots_timing(response, 3, 0.0125, 1.5)
    assert response.headers["Server-Timing"] == "resolve;dur=12.5, build;dur=1500.0"


def test_timing_helper_never_raises(caplog):
    class Broken:
        @property
        def headers(self):
            raise RuntimeError("boom")

    routes._record_snapshots_timing(Broken(), 1, 0.0, 0.0)  # type: ignore[arg-type]
    routes._record_snapshots_timing(None, 1, 0.0, 0.0)
