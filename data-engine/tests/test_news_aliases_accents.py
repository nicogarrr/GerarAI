"""Alias con tilde en el titular: el fold (NFKD sin marcas) vincula igual.

La prensa escribe «Telefónica» o «Nicolás»; sin el fold, el alias
«telefonica» no dispararia. Regresion en fichero propio para no chocar
con las PRs de aliases en vuelo.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company
from app.services.news_related_tickers import build_index, mentioned_companies


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = "tenant-test"
    return session


def _co(db: Session, ticker: str, name: str) -> Company:
    company = Company(
        ticker=ticker, name=name, exchange="BME", currency="EUR",
        sector="Telecom", industry="Telecom", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def test_alias_con_tilde_vincula():
    with _db() as db:
        tef = _co(db, "TEF", "Telefónica, S.A.")
        by_name, by_ticker = build_index([tef])
        found = mentioned_companies("Telefónica sube un 2 %", by_name, by_ticker)
        assert {c.ticker for c in found} == {"TEF"}


def test_alias_tilde_asimetrica_en_ambos_sentidos():
    # Auditor #7392: el fold debe quitar tildes en AMBOS lados. Nombre sin
    # tilde en el indice con titular con tilde, y al reves.
    with _db() as db:
        tef = _co(db, "TEF", "Telefonica, S.A.")
        by_name, by_ticker = build_index([tef])
        assert {c.ticker for c in mentioned_companies("Telefónica sube un 2 %", by_name, by_ticker)} == {"TEF"}
    with _db() as db:
        tef = _co(db, "TEF", "Telefónica, S.A.")
        by_name, by_ticker = build_index([tef])
        assert {c.ticker for c in mentioned_companies("Telefonica sube un 2 %", by_name, by_ticker)} == {"TEF"}
