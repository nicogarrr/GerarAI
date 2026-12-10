"""_ticker_candidates: clave del prefiltro por empresa (ticker vacio, estricto, no ASCII)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company
from app.services import news_service as ns


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _co(db, ticker, name):
    db.add(Company(
        ticker=ticker, name=name, exchange="NYSE", currency="USD", sector="Tech",
        industry="Tech", company_type="holding", valuation_model="unassigned",
        special_sources=[], special_risks=[], factor_tags=[],
    ))


def test_ticker_candidates_claves_por_tipo_de_ticker(db):
    strict = sorted(ns.STRICT_TICKERS)[0]
    _co(db, "NVDA", "Nvidia Corp")
    _co(db, "", "Sin Ticker Inc")
    _co(db, strict, "Estricta Corp")
    _co(db, "ÑANDU", "Nandu SA")
    db.commit()
    by_ticker = {c.ticker: key for c, key in ns._ticker_candidates(db)}
    # Ticker vacio: fuera (nivel 0 siempre), ni siquiera aparece.
    assert "" not in by_ticker
    # Normal: clave en minusculas para el prefiltro.
    assert by_ticker["NVDA"] == "nvda"
    # Estricto y no ASCII: evaluar siempre (clave None).
    assert by_ticker[strict] is None
    assert by_ticker["ÑANDU"] is None
    # Segunda llamada con el mismo catalogo devuelve la lista cacheada.
    first = ns._ticker_candidates(db)
    assert ns._ticker_candidates(db) is first
