"""Divisas mezcladas en un mismo ticker: nunca una suma nativa inventada.

Un mismo ticker puede cotizar en dos divisas (doble listado) o cambiar de
divisa. Sumar importes nativos EUR+USD y etiquetarlos con la divisa de la
primera fila publica una cifra sin significado; y una venta cuyo lote se
compró en otra divisa mezcla divisas dentro del propio coste. La base EUR
de dividendos (convertida fila a fila) sigue válida; el resultado de la
venta mezclada queda N/D con revisión manual.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, FXRate, Portfolio, Transaction
from app.services.tax_report_service import TaxReportService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _setup(db, ticker="MIX"):
    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    c = Company(ticker=ticker, name=ticker, exchange="X", currency="USD",
                sector="S", industry="I", company_type="holding",
                valuation_model="unassigned", special_sources=[],
                special_risks=[], factor_tags=[])
    db.add(c); db.commit()
    # 1 USD = 0,5 EUR en todo el ejercicio (tipo BCE simplificado de prueba)
    for day in (date(2026, 1, 1), date(2026, 4, 1), date(2026, 6, 1)):
        db.add(FXRate(base_currency="EUR", quote_currency="USD",
                      rate=Decimal("0.5"), rate_date=day, source="test"))
    db.commit()
    return c


def _tx(db, c, day, action, qty, price, currency):
    db.add(Transaction(company_id=c.id, trade_date=day, action=action,
                       quantity=Decimal(str(qty)), price=Decimal(str(price)),
                       fees=Decimal("0"), currency=currency))
    db.commit()


def test_dividendos_en_dos_divisas_nativo_nd_base_valida(db):
    c = _setup(db)
    _tx(db, c, date(2026, 4, 1), "dividend", 1, 100, "EUR")
    _tx(db, c, date(2026, 4, 1), "dividend", 1, 100, "USD")
    report = TaxReportService().compute_report(db, 2026)
    row = next(d for d in report["dividends"] if d["ticker"] == "MIX")
    assert row["mixed_currencies"] is True
    assert row["currencies"] == ["EUR", "USD"]
    assert row["currency"] is None
    assert row["dividends_native"] is None  # no 200 «EUR»
    assert row["dividends_base"] == 150.0   # 100 EUR + 100 USD x 0,5


def test_venta_con_lote_en_otra_divisa_nd_y_revision(db):
    c = _setup(db)
    _tx(db, c, date(2026, 1, 10), "buy", 10, 100, "USD")
    _tx(db, c, date(2026, 6, 1), "sell", 10, 120, "EUR")
    report = TaxReportService().compute_report(db, 2026)
    row = next(r for r in report["realized"] if r["ticker"] == "MIX")
    assert row["mixed_currency"] is True
    assert row["gain_base"] is None
    assert row["gain_native"] is None
    assert row["sales"][0]["manual_review"] is True
    assert report["summary"]["mixed_currency"] == ["MIX"]
    assert report["summary"]["manual_review"] is True
    assert report["summary"]["total_realized_gain_base"] is None


def test_misma_divisa_sigue_calculando(db):
    c = _setup(db)
    _tx(db, c, date(2026, 1, 10), "buy", 10, 100, "USD")
    _tx(db, c, date(2026, 6, 1), "sell", 10, 120, "USD")
    report = TaxReportService().compute_report(db, 2026)
    row = next(r for r in report["realized"] if r["ticker"] == "MIX")
    assert row["mixed_currency"] is False
    assert row["gain_native"] == 200.0
    assert row["gain_base"] == 100.0
