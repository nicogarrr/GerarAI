"""Busqueda del master por ISIN, por palabras en cualquier orden y erratas
tras palabra generica (equipo 3 busqueda, 2026-12-12).

Casos medidos antes del arreglo: «santander banco», «santader» y el ISIN
de Santander no devolvian nada en ninguna fuente local (el LIKE de frase
entera no casa, la clave de errata era solo la primera palabra —generica—
y la columna isin existia pero /search no la miraba).
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.companies import search_companies
from app.models.entities import Base, Company


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, ticker: str, name: str, isin: str | None = None) -> Company:
    company = Company(
        ticker=ticker, name=name, exchange="BME", currency="EUR",
        sector="Bancos", industry="Bancos", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[], isin=isin,
    )
    db.add(company)
    db.commit()
    return company


def _tickers(db: Session, q: str) -> list[str]:
    return [r.ticker for r in search_companies(q=q, db=db).results]


def test_isin_exact_finds_company_and_returns_isin(db: Session):
    _company(db, "SAN", "BANCO SANTANDER, S.A.", isin="ES0113900J37")
    out = search_companies(q="ES0113900J37", db=db)
    assert [r.ticker for r in out.results] == ["SAN"]
    assert out.results[0].isin == "ES0113900J37"


def test_isin_as_copied_from_statement(db: Session):
    """Minusculas y con espacios/guiones, como se copia de un extracto."""
    _company(db, "SAN", "BANCO SANTANDER, S.A.", isin="ES0113900J37")
    assert _tickers(db, "es0113900j37") == ["SAN"]
    assert _tickers(db, "ES01 1390 0J37") == ["SAN"]
    assert _tickers(db, "ES011390-0J37") == ["SAN"]


def test_isin_prefix_from_eight_chars(db: Session):
    _company(db, "SAN", "BANCO SANTANDER, S.A.", isin="ES0113900J37")
    _company(db, "BBVA", "BANCO BILBAO VIZCAYA ARGENTARIA, S.A.", isin="ES0113211835")
    assert _tickers(db, "ES011390") == ["SAN"]


def test_short_alnum_is_not_treated_as_isin(db: Session):
    """Un ticker corto con digitos no debe barrer por prefijo de ISIN."""
    _company(db, "SAN", "BANCO SANTANDER, S.A.", isin="ES0113900J37")
    assert _tickers(db, "ES0113") == []


def test_words_in_any_order(db: Session):
    _company(db, "SAN", "BANCO SANTANDER, S.A.")
    _company(db, "SAB", "BANCO DE SABADELL, S.A.")
    assert _tickers(db, "santander banco") == ["SAN"]
    assert _tickers(db, "sabadell banco") == ["SAB"]
    assert _tickers(db, "banco santander") == ["SAN"]


def test_token_match_requires_every_word(db: Session):
    # Sin errata que rescatar: ninguna palabra casa con el nombre.
    _company(db, "SAN", "BANCO SANTANDER, S.A.")
    assert _tickers(db, "inexistente otra") == []


def test_typo_after_generic_first_word(db: Session):
    """«santader»: la primera palabra (banco) es generica; la errata va en
    la segunda y antes ninguna clave la cubria."""
    _company(db, "SAN", "BANCO SANTANDER, S.A.")
    _company(db, "ANE", "CORPORACION ACCIONA ENERGIAS RENOVABLES, S.A.")
    assert _tickers(db, "santader") == ["SAN"]
    assert _tickers(db, "enerjias") == ["ANE"]


def test_literal_still_beats_token_only(db: Session):
    _company(db, "SAN", "BANCO SANTANDER, S.A.")
    _company(db, "SANB", "SANTANDER BANCO DE INVERSION")
    # «banco santander» es literal en SAN y solo por palabras en SANB.
    assert _tickers(db, "banco santander")[0] == "SAN"
