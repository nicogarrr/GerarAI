"""Frente A (2026-12-14): REPX duplicado y márgenes imposibles.

- Insider: la misma operación reingestada (mismo accession, y copia en
  enmienda 4/A) salía dos veces en la tabla «Todas» y los totales la
  sumaban dos veces. Filas, totales y agregado por empresa salen ahora
  de las mismas filas deduplicadas.
- Recomendaciones: potencial (V-P)/P solo dentro de la banda 0,2x-5x
  (PRM +2.606 % no se publica) y solo con divisas comparables (MSFT
  signo incoherente al comparar EUR contra USD; GBp contra GBP x100).
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Company,
    InsiderFiling,
    InsiderTransaction,
    WatchItem,
)
from app.services.insider_feed import build_feed
from app.services.insider_operations import insider_operations
from app.services.recommendation_engine import RecommendationInputs, build_recommendation

TODAY = date(2026, 12, 14)
QUALITY = {
    "holdings_after": 9000.0,
    "ownership": "D",
    "security_title": "Common stock",
    "currency": "USD",
}


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _filing(db, accession, form="4", filing_date=None):
    filing = InsiderFiling(
        accession_number=accession, form=form, is_amendment=form.endswith("/A"),
        issuer_cik="0001", issuer_ticker="REPX", issuer_name="REPX",
        filing_date=filing_date or (TODAY - timedelta(days=1)).isoformat(),
        parser_version="1.2", status="parsed",
    )
    db.add(filing)
    db.commit()
    return filing


def _tx(db, filing, fp, **overrides):
    kwargs = {
        "fingerprint": fp,
        "filing_id": filing.id,
        "accession_number": filing.accession_number,
        "form": filing.form,
        "issuer_ticker": "REPX",
        "insider": "DOE JANE",
        "insider_cik": "0002",
        "role": "Director",
        "code": "S",
        "acquired_disposed": "D",
        "shares": 1000.0,
        "price": 12.5,
        "value": 12500.0,
        "tx_date": (TODAY - timedelta(days=2)).isoformat(),
        "is_derivative": False,
        "data_quality": dict(QUALITY),
    }
    kwargs.update(overrides)
    tx = InsiderTransaction(**kwargs)
    db.add(tx)
    db.commit()
    return tx


def test_feed_repx_duplicado_cuenta_una_vez_en_filas_y_totales(db):
    filing = _filing(db, "acc-repx-1")
    _tx(db, filing, "fp-1")
    # Copia exacta reingestada en el mismo accession (otro fingerprint).
    _tx(db, filing, "fp-2")
    # Y la misma operación repetida en la enmienda 4/A.
    amendment = _filing(db, "acc-repx-2", form="4/A", filing_date=TODAY.isoformat())
    _tx(db, amendment, "fp-3")
    # Tramo distinto el mismo día: se conserva.
    _tx(db, filing, "fp-4", shares=500.0, value=6250.0,
        data_quality={**QUALITY, "holdings_after": 8500.0})

    feed = build_feed(db, days=90, side="all", today=TODAY)
    assert feed["totals"]["duplicates_removed"] == 2
    assert feed["totals"]["sell_count"] == 2
    assert feed["totals"]["sell_value"] == 18750.0
    repx = [t for t in feed["transactions"] if t["ticker"] == "REPX"]
    # Una fila agrupada por operación: 1.500 acciones en total, no 3.500.
    assert sum(t["shares"] for t in repx) == 1500.0
    assert sum(t["value"] for t in repx) == feed["totals"]["sell_value"]


def test_operations_repx_duplicado_no_duplica_totales(db):
    company = Company(
        ticker="REPX", name="REPX", exchange="NASDAQ", currency="USD",
        sector="Energy", industry="Oil", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.add(WatchItem(symbol="REPX"))
    db.commit()
    filing = _filing(db, "acc-repx-1", filing_date=date.today().isoformat())
    recent = (date.today() - timedelta(days=1)).isoformat()
    _tx(db, filing, "fp-1", tx_date=recent)
    _tx(db, filing, "fp-2", tx_date=recent)
    amendment = _filing(db, "acc-repx-2", form="4/A", filing_date=date.today().isoformat())
    _tx(db, amendment, "fp-3", tx_date=recent)

    result = insider_operations(db, days=365)
    repx = next(c for c in result["companies"] if c["ticker"] == "REPX")
    assert repx["duplicates_removed"] == 2
    assert repx["totals"]["sell"]["trades"] == 1
    assert repx["totals"]["sell"]["shares"] == 1000.0
    assert repx["totals"]["sell"]["value"] == 12500.0


def _inputs(**overrides):
    kwargs = {
        "ticker": "PRM",
        "fair_value": {
            "value": 322.0, "currency": "USD", "source": "motor",
            "rule": "motor_publicable", "stale": False, "publishable": True,
        },
        "price": 12.0,
        "price_currency": "USD",
    }
    kwargs.update(overrides)
    return RecommendationInputs(**kwargs)


def test_potencial_fuera_de_banda_no_se_publica():
    rec = build_recommendation(_inputs())
    assert rec.upside_pct is None  # no +2.606 %
    assert not any("2.606" in w or "2583" in w for w in rec.why)
    assert any("no es evaluable" in r for r in rec.risks)
    assert rec.score_components["valoracion"] == 0


def test_potencial_dentro_de_banda_es_v_menos_p_sobre_p():
    rec = build_recommendation(_inputs(
        fair_value={"value": 130.0, "currency": "USD", "source": "tesis",
                    "rule": "tesis_vigente", "stale": False, "publishable": True},
        price=100.0,
    ))
    assert rec.upside_pct == pytest.approx(0.30)


def test_divisas_distintas_no_dan_signo_incoherente():
    # Valor justo en EUR por encima del precio en USD: comparar cifras
    # crudas daba un potencial negativo incoherente (MSFT -8,5 %).
    rec = build_recommendation(_inputs(
        ticker="MSFT",
        fair_value={"value": 480.0, "currency": "EUR", "source": "tesis",
                    "rule": "tesis_vigente", "stale": False, "publishable": True},
        price=529.0,
        price_currency="USD",
    ))
    assert rec.upside_pct is None
    assert any("divisas no comparables" in r for r in rec.risks)


def test_peniques_contra_libras_no_es_x100():
    rec = build_recommendation(_inputs(
        ticker="CGEO.L",
        fair_value={"value": 15.0, "currency": "GBP", "source": "motor",
                    "rule": "motor_publicable", "stale": False, "publishable": True},
        price=1200.0,
        price_currency="GBp",
    ))
    assert rec.upside_pct == pytest.approx(0.25)
